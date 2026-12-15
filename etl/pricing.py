"""How a parcel shipment is priced under a contract. The generator's arithmetic.

The audit rules in audit/rules/ re-derive every expected amount in Cypher from
the graph, independently of this module. tests/test_audit.py checks the two
agree on every clean line, so a rule that drifts from the contract arithmetic
fails a test instead of quietly flagging good lines.

Money is rounded half-up to the cent. Rules compare with a tolerance
(AMOUNT_TOLERANCE) so a rounding difference between Python and the engine never
becomes a finding; every seeded error is far larger than that.
"""
from __future__ import annotations

import math
from datetime import date, timedelta

AMOUNT_TOLERANCE = 0.02     # dollars; also used by the rules

# Upper bound of each weight band, in pounds. A 7 lb parcel prices on the 10 lb row.
WEIGHT_BANDS = [1, 2, 3, 4, 5, 10, 15, 20, 30, 50, 70]
MAX_LB = WEIGHT_BANDS[-1]
ZONES = [2, 3, 4, 5, 6, 7, 8]

DIM_DIVISOR = 139           # cubic inches per pound
AHS_WEIGHT_LB = 50          # additional handling above this billable weight
AHS_LENGTH_IN = 48          # ... or this longest side

# Service code -> (guaranteed, price multiple over ground, transit days by zone)
SERVICES = {
    "GROUND": (False, 1.0, {2: 1, 3: 2, 4: 3, 5: 3, 6: 4, 7: 4, 8: 5}),
    "2DAY": (True, 2.6, {z: 2 for z in ZONES}),
    "OVERNIGHT": (True, 4.1, {z: 1 for z in ZONES}),
}

# Which EIA weekly price each service's fuel surcharge is pegged to. Carriers peg
# ground to diesel and air to jet fuel, each with its own table.
FUEL_INDEX = {"GROUND": "diesel", "2DAY": "jet", "OVERNIGHT": "jet"}

FUEL_STEP_MILLI = 100       # one table row per $0.10 of the index price
FUEL_STEP_BP = 25           # each row adds 0.25 percentage points


def money(x: float) -> float:
    """Round half-up to the cent."""
    return math.floor(x * 100 + 0.5 + 1e-9) / 100


def band(weight_lb: int) -> tuple[int, int]:
    """(min exclusive, max inclusive) of the band a billable weight prices on."""
    lower = 0
    for upper in WEIGHT_BANDS:
        if weight_lb <= upper:
            return lower, upper
        lower = upper
    raise ValueError(f"{weight_lb} lb is above the {MAX_LB} lb limit")


def next_band_max(weight_lb: int) -> int | None:
    _, upper = band(weight_lb)
    i = WEIGHT_BANDS.index(upper)
    return WEIGHT_BANDS[i + 1] if i + 1 < len(WEIGHT_BANDS) else None


def list_rate(carrier_multiple: float, service: str, zone: int, band_max_lb: int) -> float:
    """A carrier's published (undiscounted) rate for one rate-card cell."""
    _, service_multiple, _ = SERVICES[service]
    ground = (6.40 + 0.95 * (zone - 2)
              + 0.62 * band_max_lb * (1 + 0.09 * (zone - 2)))
    return money(ground * service_multiple * carrier_multiple)


def discounted(list_amount: float, discount_pct: int) -> float:
    return money(list_amount * (100 - discount_pct) / 100)


def dim_weight(length_in: int, width_in: int, height_in: int) -> float:
    return length_in * width_in * height_in / DIM_DIVISOR


def billable_weight(scanned_lb: float, length_in: int, width_in: int, height_in: int) -> int:
    """Whole pounds, rounded up, on the greater of scanned and dimensional weight."""
    return math.ceil(max(scanned_lb, dim_weight(length_in, width_in, height_in)) - 1e-9)


def needs_additional_handling(billable_lb: int, longest_in: int) -> bool:
    return billable_lb > AHS_WEIGHT_LB or longest_in > AHS_LENGTH_IN


def fuel_bp(price_milli: int, base_milli: int, base_bp: int) -> int:
    """Fuel surcharge in basis points for a week's diesel price.

    Integer arithmetic on purpose: (3.65 - 3.20) / 0.10 is 4.4999... in floating
    point, and a table lookup that lands one row low is a false finding.
    """
    steps = (price_milli - base_milli) // FUEL_STEP_MILLI
    return max(0, base_bp + steps * FUEL_STEP_BP)


def fuel_amount(basis: float, bp: int) -> float:
    return money(basis * bp / 10000)


def add_business_days(start: date, days: int) -> date:
    d = start
    while days > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            days -= 1
    return d


def monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())
