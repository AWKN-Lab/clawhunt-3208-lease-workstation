"""AC3：金额字段为整数分。

平台验收标准逐字：
3. 金额字段为整数分（模型断言）

monthly_rent_cents（月租金）与 deposit_cents（押金）均为 Integer 列；
模型层另有 @validates 校验：float 与 bool 直接报 TypeError，负数由
CHECK 约束在库层拒绝。SQLite 是动态类型，不加校验会把 99.5 原样存
成 REAL，所以模型层校验是 AC3 的真正防线。
"""

import pytest
from sqlalchemy.exc import IntegrityError

from src.models import Lease
from tests.conftest import make_lease


def test_amounts_are_int_after_roundtrip(session):
    lease = make_lease(monthly_rent_cents=500000, deposit_cents=1000000)
    session.add(lease)
    session.commit()
    session.expire_all()
    row = session.get(Lease, lease.id)
    assert isinstance(row.monthly_rent_cents, int)
    assert isinstance(row.deposit_cents, int)
    assert row.monthly_rent_cents == 500000
    assert row.deposit_cents == 1000000


def test_float_monthly_rent_rejected(session):
    with pytest.raises(TypeError):
        make_lease(monthly_rent_cents=500000.5)


def test_float_deposit_rejected(session):
    with pytest.raises(TypeError):
        make_lease(deposit_cents=1000000.0)


def test_bool_amount_rejected(session):
    # bool 是 int 的子类，必须显式拒绝，否则 True 会被存成 1。
    with pytest.raises(TypeError):
        make_lease(monthly_rent_cents=True)


def test_negative_amount_rejected(session):
    lease = make_lease(monthly_rent_cents=-1)
    session.add(lease)
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
