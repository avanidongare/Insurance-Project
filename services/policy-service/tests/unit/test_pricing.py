"""Unit tests for premium calculation (test-scenarios #1-#3)."""

from decimal import Decimal

import pytest

from policy_service.domain.errors import VehicleTooOldForComprehensive
from policy_service.domain.pricing import (
    PolicyType,
    VehicleType,
    age_factor,
    calculate_premium,
    money,
    sum_insured_for,
    tp_premium,
)


@pytest.mark.parametrize(
    ("vehicle_type", "cc", "expected"),
    [
        (VehicleType.PRIVATE_CAR, 50, "2094.00"),
        (VehicleType.PRIVATE_CAR, 1000, "2094.00"),
        (VehicleType.PRIVATE_CAR, 1001, "3416.00"),
        (VehicleType.PRIVATE_CAR, 1500, "3416.00"),
        (VehicleType.PRIVATE_CAR, 1501, "7897.00"),
        (VehicleType.TWO_WHEELER, 75, "538.00"),
        (VehicleType.TWO_WHEELER, 76, "714.00"),
        (VehicleType.TWO_WHEELER, 150, "714.00"),
        (VehicleType.TWO_WHEELER, 151, "1366.00"),
        (VehicleType.TWO_WHEELER, 350, "1366.00"),
        (VehicleType.TWO_WHEELER, 351, "2804.00"),
    ],
)
def test_tp_tariff_bands(vehicle_type: VehicleType, cc: int, expected: str) -> None:
    """POL-BR-01 / AC-POL-02."""
    assert tp_premium(vehicle_type, cc) == Decimal(expected)


def test_worked_example() -> None:
    """AC-POL-01: the worked example in business-rules.md."""
    p = calculate_premium(PolicyType.COMPREHENSIVE, VehicleType.PRIVATE_CAR, 1197, 3, Decimal("500000.00"))
    assert (p.tp_premium, p.od_premium, p.net_premium, p.gst, p.total_premium) == (
        Decimal("3416.00"),
        Decimal("10000.00"),
        Decimal("13416.00"),
        Decimal("2414.88"),
        Decimal("15830.88"),
    )


def test_third_party_has_no_od_and_fixed_sum_insured() -> None:
    p = calculate_premium(PolicyType.THIRD_PARTY, VehicleType.TWO_WHEELER, 110, 20, None)
    assert p.od_premium == Decimal("0.00")
    assert p.total_premium == Decimal("842.52")  # 714 + 18 %
    assert sum_insured_for(PolicyType.THIRD_PARTY, None) == Decimal("750000.00")


def test_rounding_is_half_up() -> None:
    assert money(Decimal("0.005")) == Decimal("0.01")
    assert money(Decimal("2.675")) == Decimal("2.68")
    p = calculate_premium(PolicyType.COMPREHENSIVE, VehicleType.TWO_WHEELER, 110, 7, Decimal("12345.67"))
    assert p.od_premium == Decimal("237.65")  # 12345.67 * 0.0175 * 1.10 = 237.654...


@pytest.mark.parametrize(
    ("age", "factor"), [(0, "1.00"), (5, "1.00"), (6, "1.10"), (10, "1.10"), (11, "1.25"), (15, "1.25")]
)
def test_age_factor_boundaries(age: int, factor: str) -> None:
    """POL-BR-04."""
    assert age_factor(age) == Decimal(factor)


def test_comprehensive_refused_above_15_years_but_tp_allowed() -> None:
    with pytest.raises(VehicleTooOldForComprehensive):
        calculate_premium(PolicyType.COMPREHENSIVE, VehicleType.PRIVATE_CAR, 1197, 16, Decimal("50000.00"))
    assert calculate_premium(PolicyType.THIRD_PARTY, VehicleType.PRIVATE_CAR, 1197, 30, None).total_premium > 0
