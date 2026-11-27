# 迁移说明（#3208）

一条迁移：`versions/0001_create_lease_workstation.py`，建 `lease` 与
`lease_workstation` 两张表，外加两库通用的重叠查询索引。

PostgreSQL 专属的排他约束（`EXCLUDE USING gist`）只在方言为
postgresql 时执行，SQLite 上跳过——SQLite 没有 GiST 与 daterange。
离线渲染核对：

```bash
ALEMBIC_SQL_URL='postgresql://user:pass@localhost:5432/db' \
  python -m alembic -c migrations/alembic.ini upgrade head --sql
```

输出里须出现 `EXCLUDE USING gist` 与 `btree_gist`（不连接数据库，
只生成 SQL）。`scripts/verify_alembic.py` 会自动跑这一步。
