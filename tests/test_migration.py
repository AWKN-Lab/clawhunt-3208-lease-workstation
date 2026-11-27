"""迁移测试：upgrade / downgrade 往返与 PG 离线 SQL 渲染。

- upgrade head 建出 lease 与 lease_workstation 两张表。
- downgrade base 删掉两张表。
- 离线 PG 渲染（不连接数据库）：upgrade head --sql 的输出须含
  EXCLUDE USING gist 与 btree_gist，证明排他约束 DDL 确实生成。
"""

import os
import subprocess
import sys

from sqlalchemy import create_engine, inspect

from tests.conftest import ROOT, run_alembic


def test_upgrade_creates_both_tables(db_path):
    proc = run_alembic("upgrade", "head", db_path=db_path)
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    engine = create_engine(f"sqlite:///{db_path}")
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
    assert "lease" in tables
    assert "lease_workstation" in tables


def test_downgrade_drops_both_tables(db_path):
    proc = run_alembic("upgrade", "head", db_path=db_path)
    assert proc.returncode == 0
    proc = run_alembic("downgrade", "base", db_path=db_path)
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    engine = create_engine(f"sqlite:///{db_path}")
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
    assert "lease" not in tables
    assert "lease_workstation" not in tables


def test_pg_offline_sql_contains_exclusion():
    """离线 PG 渲染含排他约束：只生成 SQL，不连接数据库。"""
    env = dict(
        os.environ,
        ALEMBIC_SQL_URL="postgresql://user:pass@localhost:5432/fake_db",
    )
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c",
         os.path.join(ROOT, "migrations", "alembic.ini"),
         "upgrade", "head", "--sql"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    assert "EXCLUDE USING gist" in proc.stdout
    assert "btree_gist" in proc.stdout
    assert "excl_workstation_period" in proc.stdout
    assert "daterange(start_date, end_date, '[]')" in proc.stdout
