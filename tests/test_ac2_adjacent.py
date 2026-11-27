"""AC2：时段首尾相接（前一份到期日次日起租）可以保存。

平台验收标准逐字：
2. 时段首尾相接（前一份到期日次日起租）可以保存（测试通过）

时段为闭区间：前一份 2026-01-01..2026-06-30，后一份从次日
2026-07-01 起租，两段不相交。反向边界（后一份起租日等于前一份
到期日）共享同一天，属于重叠，须被拒绝。
"""

from datetime import date

import pytest

from src.models import LeaseWorkstation
from src.overlap import OverlapError
from tests.conftest import COMPANY_B, WS_101, make_lease, make_link


def test_next_day_start_ok(session, lease):
    session.add(make_link(lease, start=date(2026, 1, 1), end=date(2026, 6, 30)))
    session.commit()
    other = make_lease(company_id=COMPANY_B)
    session.add(other)
    session.commit()
    session.add(
        make_link(other, start=date(2026, 7, 1), end=date(2026, 12, 31))
    )
    session.commit()
    assert (
        session.query(LeaseWorkstation)
        .filter_by(workstation_id=WS_101)
        .count()
        == 2
    )


def test_previous_day_end_ok(session, lease):
    # 后一份先入库，前一份补在它前一天结束，同样首尾相接。
    session.add(make_link(lease, start=date(2026, 7, 1), end=date(2026, 12, 31)))
    session.commit()
    other = make_lease(company_id=COMPANY_B)
    session.add(other)
    session.commit()
    session.add(
        make_link(other, start=date(2026, 1, 1), end=date(2026, 6, 30))
    )
    session.commit()


def test_same_day_start_rejected(session, lease):
    # 起租日等于前一份到期日：共享 2026-06-30 当天，是重叠不是相接。
    session.add(make_link(lease, start=date(2026, 1, 1), end=date(2026, 6, 30)))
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


def test_one_day_gap_ok(session, lease):
    # 中间空一天，也能保存。
    session.add(make_link(lease, start=date(2026, 1, 1), end=date(2026, 6, 30)))
    session.commit()
    other = make_lease(company_id=COMPANY_B)
    session.add(other)
    session.commit()
    session.add(
        make_link(other, start=date(2026, 7, 2), end=date(2026, 12, 31))
    )
    session.commit()
