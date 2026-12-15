from datetime import date

import pytest

from etl import pricing as px


def test_money_rounds_half_up():
    assert px.money(2.675) == 2.68
    assert px.money(0.125) == 0.13
    assert px.money(10.0) == 10.0


def test_band_edges():
    assert px.band(1) == (0, 1)
    assert px.band(5) == (4, 5)
    assert px.band(6) == (5, 10)
    assert px.band(70) == (50, 70)
    with pytest.raises(ValueError):
        px.band(71)
    assert px.next_band_max(6) == 15
    assert px.next_band_max(70) is None


def test_billable_weight_uses_the_greater_of_scanned_and_dimensional():
    assert px.billable_weight(2.1, 10, 10, 10) == 8      # 1000 / 139 = 7.19
    assert px.billable_weight(9.2, 10, 10, 10) == 10
    assert px.billable_weight(3.0, 4, 4, 4) == 3         # exact pound stays put


def test_fuel_table_is_integer_arithmetic():
    # (3.650 - 3.200) / 0.100 is 4.4999... in floating point; the table must say 4.
    assert px.fuel_bp(3650, 3200, 1300) == 1300 + 4 * px.FUEL_STEP_BP
    assert px.fuel_bp(3199, 3200, 1300) == 1300 - px.FUEL_STEP_BP
    assert px.fuel_bp(0, 3200, 100) == 0


def test_discount_and_list_rate():
    lst = px.list_rate(1.0, "GROUND", 2, 1)
    assert lst == px.money(6.40 + 0.62)
    assert px.discounted(100.0, 20) == 80.0
    assert px.list_rate(1.0, "OVERNIGHT", 5, 10) > px.list_rate(1.0, "2DAY", 5, 10) \
        > px.list_rate(1.0, "GROUND", 5, 10)


def test_business_days_skip_weekends():
    friday = date(2025, 1, 10)
    assert px.add_business_days(friday, 1) == date(2025, 1, 13)
    assert px.monday_of(friday) == date(2025, 1, 6)
