"""SQLAlchemy 模型：#3208 租约模型与工位占用关系。

任务编码：S2-SPACE-003。平台验收标准逐字见各测试文件头。

表：
- ``lease``：租约表。租户企业 company_id、关联合同 contract_id、
  起租日 start_date、到期日 end_date、月租金 monthly_rent_cents
  （分，整数）、押金 deposit_cents（分，整数）、免租期天数
  rent_free_days、续约意向 renewal_intent、状态 status
  （pending / active / expiring / renewed / terminated）、
  退租日期 vacated_date、退租原因编码 vacate_reason_code；
  业务表通用字段 id（UUID）、org_id、site_id、created_at、
  created_by、updated_at、deleted_at（软删除）。
- ``lease_workstation``：租约工位关系表。lease_id、workstation_id、
  起止日期 start_date / end_date；is_effective 是租约有效性的
  去规范化镜像（租约未 terminated 时为 True），专供 PostgreSQL
  排他约束的 WHERE 条件使用；业务表通用字段同上。

约束（与 migrations/versions/0001_create_lease_workstation.py 的
DDL 逐字一致，``alembic check`` 用这份 metadata 做零漂移比对）：
- ``ck_lease_status_values``：status 只能是上述 5 种。
- ``ck_lease_dates``：end_date >= start_date。
- ``ck_lease_amounts``：monthly_rent_cents >= 0 且 deposit_cents >= 0。
- ``ck_lease_rent_free_days``：rent_free_days >= 0。
- ``ck_link_dates``：end_date >= start_date。
- ``ix_lease_workstation_workstation_period``：(workstation_id,
  start_date, end_date) 普通索引，给重叠查询用。
- ``lease_workstation.lease_id`` 外键指向 ``lease.id``。

金额字段为整数分（AC3）：
- monthly_rent_cents / deposit_cents 均为 Integer 列；另有
  ``@validates`` 校验：非 int（含 float 与 bool）直接报 TypeError，
  负数由 CHECK 约束在库层拒绝。SQLite 是动态类型，不加校验会把
  99.5 原样存成 REAL，所以模型层校验是 AC3 的真正防线。

时段重叠（AC1 / AC2）：
- 同一工位同一时段只属于一份有效租约。有效租约 = status 不是
  terminated 的租约（pending 视同占位：已约定起止日；terminated
  释放工位）。重叠判定在 src/overlap.py：闭区间比较
  start <= other_end 且 other_start <= end；首尾相接（前一份到期日
  次日起租）不重叠。
- 应用层防线：``before_flush`` 监听器在 LeaseWorkstation 入库前
  查库校验（见 src/overlap.py），直接 ORM 插入也会被拦住。
- 数据库层防线：迁移在 PostgreSQL 上另建排他约束
  EXCLUDE USING gist（见迁移文件），SQLite 上不建——SQLite 没有
  GiST 与 daterange，排他约束写不进去；实测把 ExcludeConstraint
  放进模型 metadata 会导致 SQLite 建表直接报
  UnsupportedCompilationError，所以排他约束只活在迁移的 PG 分支里，
  不进模型 metadata。SQLite 上的 ``alembic check`` 因此保持零漂移；
  PostgreSQL 上的 ``alembic check`` 会把这条迁移外 DDL 报成额外
  操作，属于已知预期行为，见 README。

测试数据全部虚构，不出现任何真实客户名称与真实个人信息。
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Uuid,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, validates

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

#: 租约状态（任务描述逐字）。
LEASE_STATUSES = ("pending", "active", "expiring", "renewed", "terminated")

#: 有效租约状态：除 terminated 外全部有效（pending 已约定起止日，视同占位）。
VALID_LEASE_STATUSES = ("pending", "active", "expiring", "renewed")


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _check_int_cents(key: str, value: object) -> int:
    """金额分字段校验：只接受真 int（bool 与 float 都拒绝）。"""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{key} 必须为整数分，收到 {value!r}")
    return value


class Lease(Base):
    """租约表。"""

    __tablename__ = "lease"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'active', 'expiring', 'renewed', 'terminated')",
            name="ck_lease_status_values",
        ),
        CheckConstraint("end_date >= start_date", name="ck_lease_dates"),
        CheckConstraint(
            "monthly_rent_cents >= 0 AND deposit_cents >= 0",
            name="ck_lease_amounts",
        ),
        CheckConstraint("rent_free_days >= 0", name="ck_lease_rent_free_days"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    company_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    contract_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    monthly_rent_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    deposit_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rent_free_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    renewal_intent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    vacated_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    vacate_reason_code: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    @validates("monthly_rent_cents", "deposit_cents")
    def _validate_cents(self, key: str, value: object) -> int:
        return _check_int_cents(key, value)


class LeaseWorkstation(Base):
    """租约工位关系表。"""

    __tablename__ = "lease_workstation"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="ck_link_dates"),
        Index(
            "ix_lease_workstation_workstation_period",
            "workstation_id",
            "start_date",
            "end_date",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    lease_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("lease.id"), nullable=False
    )
    workstation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_effective: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
