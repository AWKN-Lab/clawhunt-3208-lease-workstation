# 验收证据（ClawHunt #3208 · S2-SPACE-003）

任务：会员空间平台 · 租约模型与工位占用关系。
平台验收标准逐字见各测试文件头；本文件只写证据对照，不复述规则。

## 环境

- Python 3.12.3，SQLAlchemy 2.1.9，Alembic 1.20.1，pytest 9.2.0
- 临时 SQLite 文件（测试与验证均不连真实库）
- 原始日志：`evidence/pytest-20261127.log`、
  `evidence/alembic-20261127.log`、
  `evidence/mutation-check-20261127.log`、
  `evidence/selftest-setup-sh-20261127.log`

## AC1：同一工位时段重叠的两份有效租约无法同时存在（测试通过）

- 测试：`tests/test_ac1_overlap.py`，7 项，全部通过
  （`19 passed` 的一部分，见 `evidence/pytest-20261127.log`）
- 覆盖：共享同一天被拒、完全包含被拒、完全包住被拒、不同工位可共存、
  退租后释放工位、软删除链接行不占位、服务入口 `assign_workstation`
  同样先校验再插入
- 防线：应用层 `before_flush` 监听器（`src/overlap.py`）+
  PostgreSQL 排他约束（迁移文件；离线渲染见下）

## AC2：时段首尾相接（前一份到期日次日起租）可以保存（测试通过）

- 测试：`tests/test_ac2_adjacent.py`，4 项，全部通过
- 覆盖：次日起租可保存、反向相接可保存、起租日等于前一份到期日
  （共享同一天）被拒、中间空一天可保存

## AC3：金额字段为整数分（模型断言）

- 测试：`tests/test_ac3_amounts.py`，5 项，全部通过
- 覆盖：往返后 `monthly_rent_cents` / `deposit_cents` 均为 int
  （500000 / 1000000）、float 月租金被拒、float 押金被拒、
  bool 金额被拒、负数金额被 CHECK 约束拒绝

## 迁移

- 测试：`tests/test_migration.py`，3 项，全部通过
- upgrade head 建出 `lease` 与 `lease_workstation` 两张表；
  downgrade base 删掉两张表；离线 PG 渲染输出含
  `EXCLUDE USING gist`、`btree_gist`、`excl_workstation_period`、
  `daterange(start_date, end_date, '[]')`
- Alembic 验证脚本：`ALEMBIC VERIFY: PASS`（upgrade head、check
  两次均报 `No new upgrade operations detected.`、downgrade -1、
  二次 upgrade head、离线 PG 渲染核对），见
  `evidence/alembic-20261127.log`

## 变异自证

- 脚本：`scripts/mutation_check.py`，`MUTATION CHECK: PASS`
- A 相：原代码全量 pytest，19 passed
- B 相：摘掉 `before_flush` 监听器注册后，AC1 测试
  3 failed, 4 passed；3 条失败均为目标断言
  `Failed: DID NOT RAISE OverlapError`（直接插入拒绝断言变红），
  其余 4 项不依赖监听器故通过
- C 相：原代码全量 pytest，19 passed
- 变异前后 `src/overlap.py` 的 SHA256 一致
  （`937f031eb0285650bf499e739b4c1e3f465e4e7189bd133bd20ae9d5060a4ccb`）
- 原始日志：`evidence/mutation-check-20261127.log`

## 一键复跑

- `bash setup.sh`：`SELFTEST: PASS`（Alembic 验证 + pytest +
  MANIFEST 核对），见 `evidence/selftest-setup-sh-20261127.log`

## 未覆盖项（诚实记录）

- 排他约束未在真实 PostgreSQL 16 上跑过：本机无 PostgreSQL，
  只做了离线 SQL 渲染核对。中标后须在 PostgreSQL 16 集成环境里
  跑 upgrade head，确认约束真实生效，再补一条“PG 上重叠插入被拒”
  的实测记录。
- 链接行的起止日期未强制落在租约起止日内：任务描述没提这条约束，
  本样品不加。
- S2-CRM 依赖用虚构 UUID 占位，未接真实 CRM 接口。
