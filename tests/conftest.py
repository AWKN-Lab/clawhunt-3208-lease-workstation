"""pytest 配置：仓根进 sys.path；Alembic 与临时 SQLite 夹具。

每个测试用全新的临时 SQLite 文件：先 ``alembic upgrade head`` 建库，
再用 SQLAlchemy 会话操作；结束时关闭连接并删除文件。
外键用 PRAGMA foreign_keys=ON 打开（SQLite 默认不强制外键），
否则 lease_workstation.lease_id 的外键测不到。

注意：import src.overlap 会注册 before_flush 监听器（应用层重叠
防线）；本文件显式 import 一次，保证所有测试文件共用这道防线，
不依赖各测试文件的 import 顺序。
"""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from datetime import date

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import src.overlap  # noqa: E402,F401  (注册 before_flush 重叠监听器)
from src.models import Lease, LeaseWorkstation  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALEMBIC_INI = os.path.join(ROOT, "migrations", "alembic.ini")

# 虚构数据：固定 UUID 与编号，不含任何真实客户信息。
ORG_A = uuid.UUID("11111111-1111-4111-8111-111111111111")
SITE_A = uuid.UUID("33333333-3333-4333-8333-333333333333")
COMPANY_A = uuid.UUID("55555555-5555-4555-8555-555555555555")
COMPANY_B = uuid.UUID("66666666-6666-4666-8666-666666666666")
WS_101 = uuid.UUID("77777777-7777-4777-8777-777777777777")
WS_102 = uuid.UUID("88888888-8888-4888-8888-888888888888")


def run_alembic(*args: str, db_path: str) -> subprocess.CompletedProcess:
    """在仓根跑 alembic CLI，数据库指向临时 SQLite 文件。返回 CompletedProcess。"""
    env = dict(os.environ, ALEMBIC_SQL_URL=f"sqlite:///{db_path}")
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", ALEMBIC_INI, *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )


def make_lease(
    org_id: uuid.UUID = ORG_A,
    site_id: uuid.UUID = SITE_A,
    company_id: uuid.UUID = COMPANY_A,
    start: date = date(2026, 1, 1),
    end: date = date(2026, 12, 31),
    monthly_rent_cents: int = 500000,
    deposit_cents: int = 1000000,
    rent_free_days: int = 30,
    renewal_intent: bool = False,
    status: str = "active",
) -> Lease:
    """一份虚构租约。金额均为整数分，日期均为虚构值。"""
    return Lease(
        org_id=org_id,
        site_id=site_id,
        company_id=company_id,
        start_date=start,
        end_date=end,
        monthly_rent_cents=monthly_rent_cents,
        deposit_cents=deposit_cents,
        rent_free_days=rent_free_days,
        renewal_intent=renewal_intent,
        status=status,
    )


def make_link(
    lease: Lease,
    workstation_id: uuid.UUID = WS_101,
    start: date = date(2026, 1, 1),
    end: date = date(2026, 12, 31),
) -> LeaseWorkstation:
    """一条虚构租约工位关系。起止日期均为虚构值。"""
    return LeaseWorkstation(
        org_id=lease.org_id,
        site_id=lease.site_id,
        lease_id=lease.id,
        workstation_id=workstation_id,
        start_date=start,
        end_date=end,
    )


@pytest.fixture()
def db_path(tmp_path):
    """全新临时 SQLite 文件路径（文件本身由 alembic 创建）。"""
    return str(tmp_path / "test-3208.db")


@pytest.fixture()
def upgraded_db(db_path):
    """upgrade head 后的数据库路径。"""
    proc = run_alembic("upgrade", "head", db_path=db_path)
    assert proc.returncode == 0, f"alembic upgrade head 失败：\n{proc.stdout}\n{proc.stderr}"
    yield db_path
    run_alembic("downgrade", "base", db_path=db_path)


@pytest.fixture()
def session(upgraded_db):
    """带外键强制的 SQLAlchemy 会话。"""
    engine = create_engine(f"sqlite:///{upgraded_db}")

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    sess = Session(engine)
    yield sess
    sess.close()
    engine.dispose()


@pytest.fixture()
def lease(session):
    """SITE_A 下已入库的一份虚构有效租约（2026 全年，active）。"""
    row = make_lease()
    session.add(row)
    session.commit()
    return row
