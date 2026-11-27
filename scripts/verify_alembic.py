#!/usr/bin/env python3
"""Alembic 验证：临时 SQLite 上跑 upgrade / check / downgrade / upgrade，
外加离线 PostgreSQL SQL 渲染核对排他约束。

- upgrade head：建表成功，alembic_version 为 0001。
- alembic check：必须输出 "No new upgrade operations detected."（零漂移）。
- downgrade -1：lease 与 lease_workstation 两张表消失。
- 再次 upgrade head：往返成功，check 仍零漂移。
- 离线 PG 渲染：ALEMBIC_SQL_URL 用 postgresql://... 的假 URL 跑
  upgrade head --sql（不连接数据库），输出须含 EXCLUDE USING gist、
  btree_gist、excl_workstation_period 与 daterange(...)。
只写临时目录，不碰真实数据库，不写仓内文件（setup.sh 调它时不改 MANIFEST）。
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALEMBIC_INI = os.path.join(ROOT, "migrations", "alembic.ini")


def run(*args: str, db_url: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, ALEMBIC_SQL_URL=db_url)
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", ALEMBIC_INI, *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    print(f"$ alembic {' '.join(args)} (exit={proc.returncode})")
    print(proc.stdout, end="")
    if proc.stderr:
        print(proc.stderr, end="")
    return proc


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="3208-alembic-") as tmp:
        db_path = os.path.join(tmp, "verify.db")
        db_url = f"sqlite:///{db_path}"

        proc = run("upgrade", "head", db_url=db_url)
        if proc.returncode != 0:
            print("FAIL: upgrade head")
            return 1
        proc = run("current", db_url=db_url)
        if proc.returncode != 0 or "0001" not in proc.stdout:
            print("FAIL: alembic current 未见 0001")
            return 1
        proc = run("check", db_url=db_url)
        if proc.returncode != 0 or "No new upgrade operations detected." not in proc.stdout:
            print("FAIL: alembic check 未报零漂移")
            return 1
        proc = run("downgrade", "-1", db_url=db_url)
        if proc.returncode != 0:
            print("FAIL: downgrade -1")
            return 1
        proc = run("upgrade", "head", db_url=db_url)
        if proc.returncode != 0:
            print("FAIL: 二次 upgrade head（往返）")
            return 1
        proc = run("check", db_url=db_url)
        if proc.returncode != 0 or "No new upgrade operations detected." not in proc.stdout:
            print("FAIL: 往返后 alembic check 未报零漂移")
            return 1

    print("=== 离线 PostgreSQL 渲染（不连接数据库）===")
    proc = run(
        "upgrade", "head", "--sql",
        db_url="postgresql://user:pass@localhost:5432/fake_db",
    )
    if proc.returncode != 0:
        print("FAIL: 离线 PG 渲染")
        return 1
    for needle in (
        "EXCLUDE USING gist",
        "btree_gist",
        "excl_workstation_period",
        "daterange(start_date, end_date, '[]')",
    ):
        if needle not in proc.stdout:
            print(f"FAIL: 离线 PG SQL 未见 {needle!r}")
            return 1
        print(f"PG SQL contains: {needle}")
    print("ALEMBIC VERIFY: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
