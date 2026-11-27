"""时段重叠校验与租约服务：#3208 租约模型与工位占用关系。

任务编码：S2-SPACE-003。平台验收标准逐字见各测试文件头。

规则（任务描述逐字）：
- 用 PostgreSQL 排他约束（EXCLUDE USING gist）保证同一工位在同一
  时段只属于一份有效租约。有效租约 = status 不是 terminated 的租约
  （见 src/models.py 的 VALID_LEASE_STATUSES）。
- 时段为闭区间 [start_date, end_date]：两段重叠当且仅当
  a_start <= b_end 且 b_start <= a_end。首尾相接（前一份到期日次日
  起租）不重叠（AC2）。

两道防线：
1. 应用层（本文件，SQLite 与 PostgreSQL 通用）：``before_flush``
   监听器在 LeaseWorkstation 入库前查库校验，直接 ORM 插入也会被
   拦住，报错 OverlapError；``assign_workstation`` 是推荐的入库
   入口，先校验再插入。
2. 数据库层（迁移文件，PostgreSQL 专属）：EXCLUDE USING gist
   排他约束，WHERE (is_effective AND deleted_at IS NULL)。
   is_effective 是租约有效性的去规范化镜像：入库时按租约当前状态
   派生，``terminate_lease`` 退租时统一翻成 False。

注意：应用层重叠查询直接读租约的实时 status（不只读 is_effective
镜像），所以即使有人绕开 terminate_lease() 直接改 lease.status，
应用层校验仍然正确；只有 PG 排他约束依赖 is_effective 镜像，
直接改状态又不走 terminate_lease() 时，镜像会滞后——这是已知边界，
见 README。
"""

from __future__ import annotations

from datetime import date

import sqlalchemy as sa
from sqlalchemy import event
from sqlalchemy.orm import Session

from src.models import Lease, LeaseWorkstation, VALID_LEASE_STATUSES


class OverlapError(ValueError):
    """同一工位同一时段已有有效租约，无法再分配。"""


def periods_overlap(a_start: date, a_end: date, b_start: date, b_end: date) -> bool:
    """闭区间重叠判定：首尾相接（a_end 次日 = b_start）不算重叠。"""
    return a_start <= b_end and b_start <= a_end


def find_overlaps(
    session: Session,
    workstation_id,
    start_date: date,
    end_date: date,
    exclude_lease_id=None,
) -> list[LeaseWorkstation]:
    """查出与 [start_date, end_date] 重叠的有效租约工位行。

    有效 = 链接行未软删除，且所属租约未软删除、status 在
    VALID_LEASE_STATUSES 内。SQL 谓词与 periods_overlap 同义：
    start_date <= end_date 且 end_date >= start_date。
    """
    stmt = (
        sa.select(LeaseWorkstation)
        .join(Lease, LeaseWorkstation.lease_id == Lease.id)
        .where(
            LeaseWorkstation.workstation_id == workstation_id,
            LeaseWorkstation.deleted_at.is_(None),
            Lease.deleted_at.is_(None),
            Lease.status.in_(VALID_LEASE_STATUSES),
            LeaseWorkstation.start_date <= end_date,
            LeaseWorkstation.end_date >= start_date,
        )
    )
    if exclude_lease_id is not None:
        stmt = stmt.where(LeaseWorkstation.lease_id != exclude_lease_id)
    return list(session.execute(stmt).scalars().all())


def assert_no_overlap(
    session: Session,
    workstation_id,
    start_date: date,
    end_date: date,
    exclude_lease_id=None,
) -> None:
    """有重叠的有效租约时报 OverlapError，否则静默通过。"""
    rows = find_overlaps(session, workstation_id, start_date, end_date, exclude_lease_id)
    if rows:
        raise OverlapError(
            f"workstation {workstation_id} 在 {start_date}..{end_date} 已有 "
            f"{len(rows)} 份有效租约（lease_id={rows[0].lease_id}）"
        )


def assign_workstation(
    session: Session,
    lease: Lease,
    workstation_id,
    start_date: date,
    end_date: date,
) -> LeaseWorkstation:
    """给租约分配工位：先校验重叠，再插入链接行。

    is_effective 按租约当前状态派生（terminated 的租约不占位）。
    调用方负责 session.commit()。
    """
    assert_no_overlap(session, workstation_id, start_date, end_date)
    link = LeaseWorkstation(
        org_id=lease.org_id,
        site_id=lease.site_id,
        lease_id=lease.id,
        workstation_id=workstation_id,
        start_date=start_date,
        end_date=end_date,
        is_effective=lease.status in VALID_LEASE_STATUSES,
    )
    session.add(link)
    return link


def terminate_lease(
    session: Session,
    lease: Lease,
    vacated_date: date,
    reason_code: str,
) -> Lease:
    """退租：租约 status 改 terminated，记退租日期与原因编码，
    其全部工位链接行的 is_effective 翻成 False（释放工位，
    PG 排他约束的 WHERE 条件随之放开）。调用方负责 commit()。"""
    lease.status = "terminated"
    lease.vacated_date = vacated_date
    lease.vacate_reason_code = reason_code
    links = list(
        session.execute(
            sa.select(LeaseWorkstation).where(
                LeaseWorkstation.lease_id == lease.id,
                LeaseWorkstation.deleted_at.is_(None),
            )
        )
        .scalars()
        .all()
    )
    for link in links:
        link.is_effective = False
    return lease


def _validate_new_links(session: Session, flush_context=None, instances=None) -> None:
    """before_flush 监听器：入库前校验全部新增 LeaseWorkstation 行。

    签名须接 before_flush 的三个参数（session、flush_context、instances）。

    在 no_autoflush 下查库，避免 flush 中间触发自动 flush；
    新增行尚未落库，不会与自身撞上。is_effective 在入库前按租约
    当前状态派生一次，保证 PG 排他约束的镜像与租约状态一致。
    """
    new_links = [o for o in session.new if isinstance(o, LeaseWorkstation)]
    if not new_links:
        return
    with session.no_autoflush:
        for link in new_links:
            lease = session.get(Lease, link.lease_id)
            if lease is not None:
                link.is_effective = lease.status in VALID_LEASE_STATUSES
            assert_no_overlap(
                session,
                link.workstation_id,
                link.start_date,
                link.end_date,
            )


# 注册到 Session 类：所有会话共用同一道应用层防线。
event.listen(Session, "before_flush", _validate_new_links)
