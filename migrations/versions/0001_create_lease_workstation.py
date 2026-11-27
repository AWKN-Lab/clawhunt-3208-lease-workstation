"""create lease + lease_workstation

Revision ID: 0001
Revises:
Create Date: 2026-11-27

任务编码：S2-SPACE-003。对应平台验收标准（#3208，逐字）：
1. 同一工位时段重叠的两份有效租约无法同时存在（测试通过）
2. 时段首尾相接（前一份到期日次日起租）可以保存（测试通过）
3. 金额字段为整数分（模型断言）

DDL 与 src/models.py 的定义逐字一致，alembic check 用模型 metadata
做真比对。金额字段为 Integer 列（AC3）；模型层另有 @validates 校验
（见 src/models.py），因为 SQLite 动态类型会把 99.5 原样存成 REAL。

排他约束（AC1 的数据库层防线，只在 PostgreSQL 上建）：
- 方言分支用 op.get_context().dialect.name 判断：离线模式（upgrade
  head --sql）下 op.get_bind() 不可用，get_context() 两边都可用。
- CREATE EXTENSION IF NOT EXISTS btree_gist：gist 索引要在 UUID 列
  上做等值比较（workstation_id WITH =）须 btree_gist。
- EXCLUDE USING gist (workstation_id WITH =,
  daterange(start_date, end_date, '[]') WITH &&)
  WHERE (is_effective AND deleted_at IS NULL)：同一工位、日期区间
  相交、且链接行有效的两行不能共存。daterange 用 '[]' 闭区间，与
  应用层闭区间判定（src/overlap.py）同义；首尾相接的区间不相交，
  可以保存（AC2）。
- SQLite 上不建：SQLite 没有 GiST 与 daterange；实测把
  ExcludeConstraint 放进模型 metadata 会导致 SQLite 建表直接报
  UnsupportedCompilationError。所以排他约束只活在迁移的 PG 分支里，
  不进模型 metadata；SQLite 上的 alembic check 因此保持零漂移。
  PostgreSQL 上的 alembic check 会把这条迁移外 DDL 报成额外操作，
  属于已知预期行为，见 README。
"""

from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "lease",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("company_id", sa.Uuid(), nullable=False),
        sa.Column("contract_id", sa.Uuid(), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("monthly_rent_cents", sa.Integer(), nullable=False),
        sa.Column("deposit_cents", sa.Integer(), nullable=False),
        sa.Column("rent_free_days", sa.Integer(), nullable=False),
        sa.Column("renewal_intent", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("vacated_date", sa.Date(), nullable=True),
        sa.Column("vacate_reason_code", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'active', 'expiring', 'renewed', 'terminated')",
            name="ck_lease_status_values",
        ),
        sa.CheckConstraint("end_date >= start_date", name="ck_lease_dates"),
        sa.CheckConstraint(
            "monthly_rent_cents >= 0 AND deposit_cents >= 0",
            name="ck_lease_amounts",
        ),
        sa.CheckConstraint("rent_free_days >= 0", name="ck_lease_rent_free_days"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "lease_workstation",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("lease_id", sa.Uuid(), nullable=False),
        sa.Column("workstation_id", sa.Uuid(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("is_effective", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("end_date >= start_date", name="ck_link_dates"),
        sa.ForeignKeyConstraint(["lease_id"], ["lease.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    # AC1 的重叠查询索引（两库通用）。
    op.create_index(
        "ix_lease_workstation_workstation_period",
        "lease_workstation",
        ["workstation_id", "start_date", "end_date"],
        unique=False,
    )
    # AC1 的数据库层防线：只在 PostgreSQL 上建排他约束。
    if op.get_context().dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
        op.execute(
            "ALTER TABLE lease_workstation ADD CONSTRAINT excl_workstation_period "
            "EXCLUDE USING gist (workstation_id WITH =, "
            "daterange(start_date, end_date, '[]') WITH &&) "
            "WHERE (is_effective AND deleted_at IS NULL)"
        )


def downgrade() -> None:
    # downgrade 是 upgrade 的精确逆操作：两张表与索引都是本次迁移创建的；
    # PostgreSQL 上的排他约束先于表删除。
    if op.get_context().dialect.name == "postgresql":
        op.execute(
            "ALTER TABLE lease_workstation DROP CONSTRAINT IF EXISTS "
            "excl_workstation_period"
        )
    op.drop_index(
        "ix_lease_workstation_workstation_period",
        table_name="lease_workstation",
    )
    op.drop_table("lease_workstation")
    op.drop_table("lease")
