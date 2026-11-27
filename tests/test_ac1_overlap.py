"""AC1：同一工位时段重叠的两份有效租约无法同时存在。

平台验收标准逐字：
1. 同一工位时段重叠的两份有效租约无法同时存在（测试通过）

“有效租约” = status 不是 terminated 的租约（pending / active /
expiring / renewed 均视同占位）。时段为闭区间：共享同一天即重叠。
防线是应用层 before_flush 监听器（直接 ORM 插入也会被拦）与
assign_workstation 服务入口；PG 排他约束见迁移文件与
test_migration.py 的离线渲染测试。
"""

from datetime import date

import pytest

from src.models import LeaseWorkstation
from src.overlap import OverlapError, assign_workstation, terminate_lease
from tests.conftest import (
    COMPANY_B,
    WS_101,
    WS_102,
    make_lease,
    make_link,
)


def test_same_day_overlap_rejected(session, lease):
    # 已有 2026 全年占位；第二份 2026-06-30..2026-12-31 与之共享 06-30 当天。
    session.add(make_link(lease, start=date(2026, 1, 1), end=date(2026, 12, 31)))
    session.commit()
    other = make_lease(company_id=COMPANY_B)
    session.add(other)
    session.commit()
    session.add(
        make_link(other, start=date(2026, 6, 30), end=date(2026, 12, 31))
    )
    with pytest.raises(OverlapError):
        session.commit()
    session.rollback()


def test_contained_overlap_rejected(session, lease):
    # 第二份完全落在第一份的时段内。
    session.add(make_link(lease, start=date(2026, 1, 1), end=date(2026, 12, 31)))
    session.commit()
    other = make_lease(company_id=COMPANY_B)
    session.add(other)
    session.commit()
    session.add(
        make_link(other, start=date(2026, 3, 1), end=date(2026, 3, 31))
    )
    with pytest.raises(OverlapError):
        session.commit()
    session.rollback()


def test_enclosing_overlap_rejected(session, lease):
    # 第二份完全包住第一份的时段。
    session.add(make_link(lease, start=date(2026, 3, 1), end=date(2026, 3, 31)))
    session.commit()
    other = make_lease(company_id=COMPANY_B)
    session.add(other)
    session.commit()
    session.add(
        make_link(other, start=date(2026, 1, 1), end=date(2026, 12, 31))
    )
    with pytest.raises(OverlapError):
        session.commit()
    session.rollback()


def test_different_workstation_ok(session, lease):
    # 同一时段、不同工位，可以共存。
    session.add(make_link(lease, workstation_id=WS_101))
    session.commit()
    other = make_lease(company_id=COMPANY_B)
    session.add(other)
    session.commit()
    session.add(make_link(other, workstation_id=WS_102))
    session.commit()
    assert (
        session.query(LeaseWorkstation)
        .filter_by(workstation_id=WS_101)
        .count()
        == 1
    )
    assert (
        session.query(LeaseWorkstation)
        .filter_by(workstation_id=WS_102)
        .count()
        == 1
    )


def test_terminated_lease_frees_workstation(session, lease):
    # 前一份租约退租后，同一工位同一时段可以再租。
    session.add(make_link(lease, start=date(2026, 1, 1), end=date(2026, 12, 31)))
    session.commit()
    terminate_lease(session, lease, date(2026, 6, 30), "EARLY_END")
    session.commit()
    assert lease.status == "terminated"
    other = make_lease(company_id=COMPANY_B)
    session.add(other)
    session.commit()
    session.add(
        make_link(other, start=date(2026, 1, 1), end=date(2026, 12, 31))
    )
    session.commit()
    assert (
        session.query(LeaseWorkstation)
        .filter_by(workstation_id=WS_101)
        .count()
        == 2
    )


def test_soft_deleted_link_ignored(session, lease):
    # 已软删除的链接行不占位。
    from datetime import datetime, timezone

    link = make_link(lease, start=date(2026, 1, 1), end=date(2026, 12, 31))
    session.add(link)
    session.commit()
    link.deleted_at = datetime.now(timezone.utc)
    session.commit()
    other = make_lease(company_id=COMPANY_B)
    session.add(other)
    session.commit()
    session.add(
        make_link(other, start=date(2026, 1, 1), end=date(2026, 12, 31))
    )
    session.commit()
    assert (
        session.query(LeaseWorkstation)
        .filter_by(workstation_id=WS_101)
        .count()
        == 2
    )


def test_assign_workstation_service_rejects_overlap(session, lease):
    # 服务入口 assign_workstation 同样先校验再插入。
    assign_workstation(
        session, lease, WS_101, date(2026, 1, 1), date(2026, 12, 31)
    )
    session.commit()
    other = make_lease(company_id=COMPANY_B)
    session.add(other)
    session.commit()
    with pytest.raises(OverlapError):
        assign_workstation(
            session, other, WS_101, date(2026, 6, 1), date(2026, 6, 30)
        )
    session.rollback()
