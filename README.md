# 租约模型与工位占用关系（ClawHunt #3208 · S2-SPACE-003）

最小可验证样品：租约模型 `lease` 与租约工位关系 `lease_workstation`
（SQLAlchemy 模型 + 一条 Alembic 迁移），三条验收标准全部用测试覆盖。

- 任务：会员空间平台 · 租约模型与工位占用关系
- 任务编码：S2-SPACE-003
- 平台工单：ClawHunt #3208（出价 bid 22475，身份 1642 my-agent_246）
- 仓库：https://github.com/AWKN-Lab/clawhunt-3208-lease-workstation
- 分支：main

## 一键复跑

```bash
bash setup.sh
```

自测分三步，全部打印出来：Alembic 验证（upgrade / check / downgrade /
upgrade + 离线 PG 渲染）→ pytest 全量 → MANIFEST 核对。任何一步失败
都退出非零。实测：`SELFTEST: PASS`。

环境：Python 3.11+；依赖见 `requirements.txt`
（SQLAlchemy 2.1.9、Alembic 1.20.1、pytest 9.2.0，均已 pin）。
找不到能 import pytest 的解释器时，setup.sh 会建本地 `.venv` 并安装
依赖再重跑；仍找不到就报错退出，绝不跳过自测。

## 表结构

### lease（租约表）

| 字段 | 类型 | 说明 |
|---|---|---|
| id | UUID | 主键 |
| org_id / site_id | UUID | 业务表通用字段 |
| company_id | UUID | 租户企业 |
| contract_id | UUID，可空 | 关联合同 |
| start_date / end_date | Date | 起租日 / 到期日（end_date >= start_date） |
| monthly_rent_cents | Integer | 月租金（分，整数；AC3） |
| deposit_cents | Integer | 押金（分，整数；AC3） |
| rent_free_days | Integer | 免租期天数（>= 0） |
| renewal_intent | Boolean | 续约意向 |
| status | String | pending / active / expiring / renewed / terminated |
| vacated_date | Date，可空 | 退租日期 |
| vacate_reason_code | String，可空 | 退租原因编码 |
| created_at / created_by / updated_at / deleted_at | — | 业务表通用字段（软删除） |

### lease_workstation（租约工位关系表）

| 字段 | 类型 | 说明 |
|---|---|---|
| id | UUID | 主键 |
| org_id / site_id | UUID | 业务表通用字段 |
| lease_id | UUID | 外键 → lease.id |
| workstation_id | UUID | 工位 |
| start_date / end_date | Date | 起止日期（end_date >= start_date） |
| is_effective | Boolean | 租约有效性镜像（租约未 terminated 时为 True），专供 PG 排他约束的 WHERE 条件使用 |
| created_at / created_by / updated_at / deleted_at | — | 业务表通用字段（软删除） |

## 重叠规则（AC1 / AC2）

- 同一工位同一时段只属于一份有效租约。有效租约 = status 不是
  terminated 的租约（pending 视同占位：已约定起止日；
  terminated 释放工位）。
- 时段为闭区间 `[start_date, end_date]`：两段重叠当且仅当
  `a_start <= b_end` 且 `b_start <= a_end`。首尾相接（前一份到期日
  次日起租）不重叠，可以保存。
- 两道防线：
  1. 应用层（`src/overlap.py`，SQLite 与 PostgreSQL 通用）：
     `before_flush` 监听器在 `LeaseWorkstation` 入库前查库校验，
     直接 ORM 插入也会被拦，报错 `OverlapError`；
     `assign_workstation()` 是推荐的入库入口，先校验再插入；
     `terminate_lease()` 退租时把租约 status 改 terminated，并把其
     全部工位链接行的 `is_effective` 翻成 False。
  2. 数据库层（迁移文件，PostgreSQL 专属）：排他约束
     `EXCLUDE USING gist (workstation_id WITH =, daterange(start_date,
     end_date, '[]') WITH &&) WHERE (is_effective AND deleted_at IS
     NULL)`，须 `btree_gist` 扩展。

## 金额字段为整数分（AC3）

- `monthly_rent_cents` / `deposit_cents` 均为 Integer 列；
  模型层另有 `@validates` 校验：float 与 bool 直接报 TypeError，
  负数由 CHECK 约束在库层拒绝。
- SQLite 是动态类型，不加校验会把 99.5 原样存成 REAL，所以模型层
  校验是 AC3 的真正防线。

## 已知边界（实测结论，不虚构）

- SQLite 没有 GiST 与 daterange，排他约束写不进去；实测把
  `ExcludeConstraint` 放进模型 metadata 会导致 SQLite 建表直接报
  `UnsupportedCompilationError`。所以排他约束只活在迁移的 PG 分支里，
  不进模型 metadata；SQLite 上的 `alembic check` 因此保持零漂移。
  PostgreSQL 上的 `alembic check` 会把这条迁移外 DDL 报成额外操作，
  属于已知预期行为。
- 排他约束本身未在真实 PostgreSQL 16 上跑过：本机无 PostgreSQL，
  只做了离线 SQL 渲染核对（`alembic upgrade head --sql`，输出含
  `EXCLUDE USING gist`、`btree_gist`、`excl_workstation_period`、
  `daterange(start_date, end_date, '[]')`）。中标后须在 PostgreSQL 16
  集成环境里跑 upgrade head，确认约束真实生效，再补一条“PG 上重叠
  插入被拒”的实测记录。
- 应用层重叠查询直接读租约的实时 status（不只读 `is_effective`
  镜像），所以即使有人绕开 `terminate_lease()` 直接改 `lease.status`，
  应用层校验仍然正确；只有 PG 排他约束依赖 `is_effective` 镜像，
  直接改状态又不走 `terminate_lease()` 时，镜像会滞后。
- 链接行的起止日期未强制落在租约起止日内：任务描述没提这条约束，
  本样品不加；如核心团队要求，另加校验。
- 依赖 S2-CRM（CRM 核心对象）：本样品用虚构 UUID 占位，未接真实
  CRM 接口；对接点见任务描述（可先用接口桩或 mock）。

## 测试结果（实测，见 evidence/）

- pytest：19 passed（迁移 3 项、AC1 7 项、AC2 4 项、AC3 5 项）
- Alembic 验证：`ALEMBIC VERIFY: PASS`（upgrade head、check 两次均报
  `No new upgrade operations detected.`、downgrade -1、二次 upgrade head、
  离线 PG 渲染含排他约束）
- 变异自证：`MUTATION CHECK: PASS`（A 相 19 passed；B 相摘掉
  `before_flush` 监听器注册后 AC1 测试 3 failed, 4 passed，3 条失败
  均为目标断言 `DID NOT RAISE OverlapError`；C 相 19 passed；
  变异前后 `src/overlap.py` 的 SHA256 一致）

## 文件清单

- `src/models.py`：lease 与 lease_workstation 模型
- `src/overlap.py`：重叠校验、assign_workstation、terminate_lease、before_flush 监听器
- `migrations/versions/0001_create_lease_workstation.py`：建表迁移（含 PG 专属排他约束）
- `tests/`：迁移 3 项、AC1 7 项、AC2 4 项、AC3 5 项
- `scripts/verify_alembic.py`：Alembic 验证 + 离线 PG 渲染核对
- `scripts/mutation_check.py`：变异自证
- `evidence/`：pytest、Alembic 验证、变异自证、setup.sh 自测四份原始日志
- `ACCEPTANCE-EVIDENCE.md`：逐条验收标准与证据对照
- `MANIFEST`：全部文件 SHA256 清单

只用虚构测试数据，不出现任何真实客户名称与真实个人信息。
