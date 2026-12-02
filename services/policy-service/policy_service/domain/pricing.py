"""Premium calculation — POL-BR-01, POL-BR-02, POL-BR-04 (tariff table in specs/business-rules.md)."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from policy_service.domain.errors import VehicleTooOldForComprehensive

CENT = Decimal("0.01")
GST_RATE = Decimal("0.18")
THIRD_PARTY_SUM_INSURED = Decimal("750000.00")
MIN_IDV = Decimal("10000.00")
MAX_IDV = Decimal("10000000.00")
MAX_COMPREHENSIVE_AGE = 15


class PolicyType(StrEnum):
    COMPREHENSIVE = "COMPREHENSIVE"
    THIRD_PARTY = "THIRD_PARTY"


class VehicleType(StrEnum):
    PRIVATE_CAR = "PRIVATE_CAR"
    TWO_WHEELER = "TWO_WHEELER"


# (upper engine-cc bound inclusive, premium); last band has no upper bound.
TP_TARIFF: dict[VehicleType, list[tuple[int | None, Decimal]]] = {
    VehicleType.PRIVATE_CAR: [(1000, Decimal("2094")), (1500, Decimal("3416")), (None, Decimal("7897"))],
    VehicleType.TWO_WHEELER: [
        (75, Decimal("538")),
        (150, Decimal("714")),
        (350, Decimal("1366")),
        (None, Decimal("2804")),
    ],
}
OD_BASE_RATE = {VehicleType.PRIVATE_CAR: Decimal("0.0200"), VehicleType.TWO_WHEELER: Decimal("0.0175")}


@dataclass(frozen=True, slots=True)
class Premium:
    tp_premium: Decimal
    od_premium: Decimal
    net_premium: Decimal
    gst: Decimal
    total_premium: Decimal


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def tp_premium(vehicle_type: VehicleType, engine_cc: int) -> Decimal:
    for upper, premium in TP_TARIFF[vehicle_type]:
        if upper is None or engine_cc <= upper:
            return money(premium)
    raise AssertionError("unreachable: last band is open-ended")


def age_factor(vehicle_age: int) -> Decimal:
    """POL-BR-04."""
    if vehicle_age > MAX_COMPREHENSIVE_AGE:
        raise VehicleTooOldForComprehensive(MAX_COMPREHENSIVE_AGE)
    if vehicle_age <= 5:
        return Decimal("1.00")
    return Decimal("1.10") if vehicle_age <= 10 else Decimal("1.25")


def calculate_premium(
    policy_type: PolicyType, vehicle_type: VehicleType, engine_cc: int, vehicle_age: int, idv: Decimal | None
) -> Premium:
    tp = tp_premium(vehicle_type, engine_cc)
    od = Decimal("0.00")
    if policy_type is PolicyType.COMPREHENSIVE:
        if idv is None:
            raise ValueError("idv is required for COMPREHENSIVE")
        od = money(idv * OD_BASE_RATE[vehicle_type] * age_factor(vehicle_age))
    net = money(tp + od)
    gst = money(net * GST_RATE)
    return Premium(tp, money(od), net, gst, money(net + gst))


def sum_insured_for(policy_type: PolicyType, idv: Decimal | None) -> Decimal:
    """POL-BR-02."""
    if policy_type is PolicyType.COMPREHENSIVE:
        assert idv is not None
        return money(idv)
    return THIRD_PARTY_SUM_INSURED
