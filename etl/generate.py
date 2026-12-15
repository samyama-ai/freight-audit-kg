"""The generated layer: carriers, contracts, shipments, tracking and invoices.

Everything here is invented from a seed. Carrier and shipper names are coined;
rates, discounts and surcharges follow the shape of real parcel contracts but
describe no real one. What is real is underneath: the ZIP3 areas shipments
travel between, and the weekly diesel and jet fuel prices fuel surcharges are
pegged to.

The point of generating rather than collecting is the answer key. Every
invoice line is first priced correctly from its contract. Then a known share of
shipments is given exactly one billing error, and each error is written to the
answer key with the rule that should catch it and the overcharge. The audit
rules never see the answer key; audit/evaluate.py scores them against it.
"""
from __future__ import annotations

import itertools
from collections import defaultdict
from datetime import date, timedelta

from etl import pricing as px
from etl.helpers import GENERATED_SOURCE, SYNTHETIC, edge, node, seeded, weighted_pick
from etl.real_layer import is_contiguous, miles, zone_for

DEFAULT_SEED = 20250106
SHIPMENTS_AT_SCALE_1 = 4000
SHIP_FROM = date(2025, 1, 6)
SHIP_TO = date(2025, 3, 28)
ERROR_SHARE = 0.09          # shipments given one billing error
LATE_SHARE = 0.06           # shipments delivered after their committed date
REFUNDED_SHARE = 0.40       # of late guaranteed shipments, the carrier credits these

# (key, name, price multiple, tracking prefix). Coined names; no real carrier.
CARRIERS = [
    ("kestrel", "Kestrel Parcel", 1.00, "KP"),
    ("meridian", "Meridian Express", 1.06, "MX"),
    ("juniper", "Juniper Ground", 0.95, "JG"),
]
# (key, name, number of facilities). Coined names; no real shipper.
SHIPPERS = [
    ("harbor", "Harbor Home Goods", 2),
    ("ridge", "Ridgeline Outdoor Supply", 1),
    ("lumen", "Lumen Lab Instruments", 1),
]
SERVICE_MIX = (["GROUND", "2DAY", "OVERNIGHT"], [0.75, 0.17, 0.08])

ACCESSORIALS = {        # code -> (name, price range under contract)
    "RES": ("Residential delivery", (4.20, 5.80)),
    "SIG": ("Signature required", (6.00, 7.50)),
    "AHS": ("Additional handling", (18.00, 26.00)),
}
NOT_IN_CONTRACT = {"PEAK": "Peak season surcharge", "SAT": "Saturday delivery"}

# Error type -> the rule that should catch it.
RULE_FOR = {
    "RATE": "R01-base-rate",
    "MISSED_DISCOUNT": "R02-missed-discount",
    "ZONE": "R03-zone",
    "WEIGHT": "R04-weight",
    "ACC_NOT_IN_CONTRACT": "R05-accessorial-not-in-contract",
    "ACC_PRICE": "R06-accessorial-price",
    "ACC_WITHOUT_CAUSE": "R07-accessorial-without-cause",
    "DUPLICATE": "R08-duplicate-billing",
    "FUEL": "R09-fuel-surcharge",
    "LATE_NOT_REFUNDED": "R10-late-delivery-refund",
}
SEEDED_TYPES = [t for t in RULE_FOR if t != "LATE_NOT_REFUNDED"]
# One fuel table per index: (clause, index, services it covers, index name in the
# contract text, base percentages to draw from, in basis points).
FUEL_TABLES = [
    ("5.1", "diesel", "GROUND", "EIA weekly US diesel price", [1200, 1250, 1300, 1350, 1400]),
    ("5.2", "jet", "2DAY and OVERNIGHT", "EIA weekly US Gulf Coast jet fuel spot price",
     [1500, 1550, 1600, 1650, 1700]),
]


def _syn(label: str, node_id: str, **props) -> dict:
    return node(label, node_id, SYNTHETIC, GENERATED_SOURCE, **props)


def _e(edge_type: str, src: str, dst: str, **props) -> dict:
    return edge(edge_type, src, dst, SYNTHETIC, **props)


def business_days(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


class Builder:
    def __init__(self, areas: dict, weeks: list, seed: int, scale: float):
        self.rng = seeded(seed)
        # The jet fuel tables draw from their own stream, so adding them left
        # every other generated value (shipments, errors, late deliveries) as
        # it was for the same seed.
        self.jet_rng = seeded(seed * 1000 + 1)
        self.areas = areas
        self.weeks = weeks                      # {"diesel"|"jet": [(monday, price)]}
        self.scale = scale
        self.nodes: list[dict] = []
        self.edges: list[dict] = []
        self.answer_key: list[dict] = []

    def add(self, n: dict) -> dict:
        self.nodes.append(n)
        return n

    def link(self, *args, **props) -> None:
        self.edges.append(_e(*args, **props))

    # -- carriers, services, rate cards --------------------------------------
    def carriers(self) -> None:
        self.service_ids: dict[tuple[str, str], str] = {}
        self.rates: dict[tuple[str, int, int], float] = {}   # (service_id, zone, band max)
        for key, name, mult, prefix in CARRIERS:
            cid = f"carrier:{key}"
            self.add(_syn("Carrier", cid, name=name, tracking_prefix=prefix))
            for code, (guaranteed, _, days) in px.SERVICES.items():
                sid = f"service:{key}:{code}"
                self.service_ids[(key, code)] = sid
                self.add(_syn("Service", sid, carrier=key, code=code, guaranteed=guaranteed,
                              fuel_index=px.FUEL_INDEX[code],
                              **{f"transit_days_z{z}": days[z] for z in px.ZONES}))
                self.link("OFFERS", cid, sid)
                lower = 0
                for upper in px.WEIGHT_BANDS:
                    for zone in px.ZONES:
                        rate = px.list_rate(mult, code, zone, upper)
                        rid = f"rate:{key}:{code}:z{zone}:{upper}lb"
                        self.rates[(sid, zone, upper)] = rate
                        self.add(_syn("RateCard", rid, service_id=sid, zone=zone,
                                      min_lb=lower, max_lb=upper, list_rate=rate))
                        self.link("HAS_RATE", sid, rid)
                    lower = upper

    # -- shippers, facilities, contracts --------------------------------------
    def shippers(self) -> None:
        dense = [z for z, a in self.areas.items()
                 if a["zcta_count"] >= 40 and is_contiguous(z)]
        self.rng.shuffle(dense)
        self.facilities: dict[str, list[str]] = {}
        self.facility_zip3: dict[str, str] = {}
        self.contracts: dict[str, list[dict]] = {}
        window_min = {index: min(int(round(p * 1000)) for d, p in series
                                 if SHIP_FROM - timedelta(days=7) <= d <= SHIP_TO)
                      for index, series in self.weeks.items()}
        for key, name, n_fac in SHIPPERS:
            sh = f"shipper:{key}"
            self.add(_syn("Shipper", sh, name=name))
            self.facilities[key] = []
            for i in range(n_fac):
                z3 = dense.pop()
                fid = f"facility:{key}:{i + 1}"
                self.facilities[key].append(fid)
                self.facility_zip3[fid] = z3
                self.add(_syn("Facility", fid, name=f"{name} DC {i + 1}", zip3=z3))
                self.link("OPERATES", sh, fid)
                self.link("LOCATED_IN", fid, f"zip3:{z3}")
            self.contracts[key] = []
            for carrier in self.rng.sample(CARRIERS, 2):
                self.contracts[key].append(self.contract(key, carrier, window_min))

    def contract(self, shipper: str, carrier: tuple, window_min: dict) -> dict:
        ckey = carrier[0]
        con = f"contract:{shipper}:{ckey}"
        r = self.rng
        terms = {"discount": {}, "acc": {}, "fuel": {}}
        self.add(_syn("Contract", con, shipper=shipper, carrier=ckey,
                      contract_no=f"{ckey[:3].upper()}-{shipper[:3].upper()}-2025",
                      effective_from="2025-01-01", effective_to="2025-12-31"))
        self.link("PARTY_TO", f"shipper:{shipper}", con)
        self.link("WITH_CARRIER", con, f"carrier:{ckey}")
        page = 3
        for i, (code, rng_pct) in enumerate([("GROUND", (12, 25)), ("2DAY", (20, 35)),
                                              ("OVERNIGHT", (15, 30))]):
            pct = r.randint(*rng_pct)
            tid = f"term:{con}:discount:{code}"
            terms["discount"][code] = pct
            self.add(_syn("ContractTerm", tid, kind="discount", service=code,
                          discount_pct=pct, clause=f"3.{i + 1}", page=page,
                          text=f"{code} shipments are invoiced at the published rate "
                               f"less {pct}%."))
            self.link("HAS_TERM", con, tid)
        page = 5
        for i, (code, (aname, (lo, hi))) in enumerate(ACCESSORIALS.items()):
            price = px.money(r.uniform(lo, hi))
            tid = f"term:{con}:acc:{code}"
            terms["acc"][code] = price
            self.add(_syn("ContractTerm", tid, kind="accessorial", code=code, price=price,
                          clause=f"4.{i + 1}", page=page,
                          text=f"{aname} ({code}) is charged at ${price:.2f} per package."))
            self.link("HAS_TERM", con, tid)
        for clause, index, services, index_name, bps in FUEL_TABLES:
            rng = self.jet_rng if index == "jet" else r
            base_milli = (window_min[index] // 100) * 100 - 100 * rng.randint(0, 2)
            base_bp = rng.choice(bps)
            terms["fuel"][index] = (base_milli, base_bp)
            tid = f"term:{con}:fuel:{index}"
            self.add(_syn("ContractTerm", tid, kind="fuel", index=index,
                          base_milli=base_milli, base_bp=base_bp,
                          step_milli=px.FUEL_STEP_MILLI, step_bp=px.FUEL_STEP_BP,
                          clause=clause, page=6,
                          text=f"Fuel surcharge on {services} is {base_bp / 100:.2f}% of the "
                               f"transportation charge when the {index_name} is "
                               f"${base_milli / 1000:.2f}/gal, plus "
                               f"{px.FUEL_STEP_BP / 100:.2f} points per "
                               f"${px.FUEL_STEP_MILLI / 1000:.2f} above it."))
            self.link("HAS_TERM", con, tid)
        tid = f"term:{con}:guarantee"
        self.add(_syn("ContractTerm", tid, kind="guarantee", clause="6.1", page=7,
                      text="2DAY and OVERNIGHT shipments delivered after the committed "
                           "date are refunded in full."))
        self.link("HAS_TERM", con, tid)
        return {"id": con, "carrier": carrier, "terms": terms}

    # -- shipments -------------------------------------------------------------
    def fuel_week(self, d: date, index: str) -> tuple[date, int]:
        best = max((w for w in self.weeks[index] if w[0] <= d), key=lambda w: w[0])
        return best[0], int(round(best[1] * 1000))

    def shipments(self) -> list[dict]:
        r = self.rng
        days = business_days(SHIP_FROM, SHIP_TO)
        dests = [z for z in self.areas if is_contiguous(z)]
        dest_w = [self.areas[z]["zcta_count"] for z in dests]
        shipper_keys = [s[0] for s in SHIPPERS]
        out = []
        seq = itertools.count(1)
        for i in range(int(SHIPMENTS_AT_SCALE_1 * self.scale)):
            shipper = weighted_pick(r, shipper_keys, [0.45, 0.35, 0.20])
            fid = r.choice(self.facilities[shipper])
            con = r.choice(self.contracts[shipper])
            ckey, _, _, prefix = con["carrier"]
            service = weighted_pick(r, *SERVICE_MIX)
            origin = self.facility_zip3[fid]
            dest = weighted_pick(r, dests, dest_w)
            zone = zone_for(miles(self.areas[origin], self.areas[dest]))
            ship_date = r.choice(days)
            while True:
                declared = round(min(65.0, r.lognormvariate(1.6, 0.8)) + 0.1, 1)
                dims = sorted((r.randint(4, 30), r.randint(4, 24), r.randint(2, 20)),
                              reverse=True)
                if r.random() < 0.03:
                    dims[0] = r.randint(49, 60)
                scanned = max(0.1, round(declared + r.uniform(-0.4, 0.4), 1))
                billable = px.billable_weight(scanned, *dims)
                if billable <= px.MAX_LB:
                    break
            guaranteed, _, transit = px.SERVICES[service]
            committed = px.add_business_days(ship_date, transit[zone])
            late = r.random() < LATE_SHARE
            if late:
                delivered = px.add_business_days(committed, r.randint(1, 2))
            else:
                delivered = px.add_business_days(ship_date, max(1, transit[zone]
                                                                - r.choice([0, 0, 0, 1])))
            fuel_index = px.FUEL_INDEX[service]
            week, fuel_milli = self.fuel_week(ship_date, fuel_index)
            sid = f"shipment:{i + 1:06d}"
            s = {
                "id": sid, "shipper": shipper, "facility": fid, "contract": con,
                "carrier": ckey, "service": service,
                "service_id": self.service_ids[(ckey, service)],
                "origin": origin, "dest": dest, "zone": zone, "ship_date": ship_date,
                "declared": declared, "scanned": scanned, "dims": dims, "billable": billable,
                "residential": r.random() < 0.40, "signature": r.random() < 0.10,
                "committed": committed, "delivered": delivered,
                "late_guaranteed": late and guaranteed, "week": week,
                "fuel_index": fuel_index, "fuel_milli": fuel_milli,
                "tracking_no": f"{prefix}{next(seq):09d}",
            }
            s["ahs"] = px.needs_additional_handling(billable, dims[0])
            out.append(s)
            self.add(_syn(
                "Shipment", sid, tracking_no=s["tracking_no"], service=service,
                service_id=s["service_id"], zone=zone, origin_zip3=origin, dest_zip3=dest,
                ship_date=ship_date.isoformat(), committed_date=committed.isoformat(),
                declared_lb=declared, scanned_lb=scanned, length_in=dims[0], width_in=dims[1],
                height_in=dims[2], dim_lb=round(px.dim_weight(*dims), 2), billable_lb=billable,
                residential=s["residential"], signature=s["signature"]))
            self.link("FROM_FACILITY", sid, fid)
            self.link("DEST_ZIP3", sid, f"zip3:{dest}")
            self.link("VIA_SERVICE", sid, s["service_id"])
            self.link("UNDER_CONTRACT", sid, con["id"])
            self.link("IN_FUEL_WEEK", sid, f"fuel:{fuel_index}:{week.isoformat()}")
            for status, when in (("PICKUP", ship_date), ("DELIVERED", delivered)):
                eid = f"event:{sid}:{status.lower()}"
                self.add(_syn("TrackingEvent", eid, status=status, date=when.isoformat()))
                self.link("HAS_EVENT", sid, eid)
        return out

    # -- correct pricing, then errors -----------------------------------------
    def price(self, s: dict) -> list[dict]:
        """The lines a correct invoice would carry for one shipment."""
        terms = s["contract"]["terms"]
        _, upper = px.band(s["billable"])
        lst = self.rates[(s["service_id"], s["zone"], upper)]
        base = px.discounted(lst, terms["discount"][s["service"]])
        lines = [{"kind": "BASE", "amount": base, "billed_zone": s["zone"],
                  "billed_lb": s["billable"], "service": s["service"]}]
        for code, wanted in (("RES", s["residential"]), ("SIG", s["signature"]),
                             ("AHS", s["ahs"])):
            if wanted:
                lines.append({"kind": "ACC", "code": code, "amount": terms["acc"][code]})
        base_milli, base_bp = terms["fuel"][s["fuel_index"]]
        bp = px.fuel_bp(s["fuel_milli"], base_milli, base_bp)
        lines.append({"kind": "FUEL", "fuel_bp": bp, "basis": base,
                      "amount": px.fuel_amount(base, bp)})
        return lines

    def eligible(self, s: dict, lines: list[dict]) -> list[str]:
        ok = ["RATE", "MISSED_DISCOUNT", "ACC_NOT_IN_CONTRACT", "DUPLICATE", "FUEL"]
        if s["zone"] <= 6:
            ok.append("ZONE")
        if px.next_band_max(s["billable"]) is not None:
            ok.append("WEIGHT")
        if any(ln["kind"] == "ACC" for ln in lines):
            ok.append("ACC_PRICE")
        if not s["residential"]:
            ok.append("ACC_WITHOUT_CAUSE")
        return ok

    def corrupt(self, s: dict, lines: list[dict], kind: str) -> dict:
        """Apply one error in place. Returns the answer-key row (minus line id)."""
        r = self.rng
        terms = s["contract"]["terms"]
        base = lines[0]
        good = base["amount"]
        disc = terms["discount"][s["service"]]

        def reprice(zone: int, weight: int) -> float:
            _, upper = px.band(weight)
            return px.discounted(self.rates[(s["service_id"], zone, upper)], disc)

        def refuel():
            fuel = next(ln for ln in lines if ln["kind"] == "FUEL")
            fuel["basis"] = base["amount"]
            fuel["amount"] = px.fuel_amount(base["amount"], fuel["fuel_bp"])

        if kind == "RATE":
            base["amount"] = px.money(good * (1 + r.uniform(0.04, 0.12)) + 0.25)
            refuel()
            return {"target": base, "billed": base["amount"], "expected": good}
        if kind == "MISSED_DISCOUNT":
            _, upper = px.band(s["billable"])
            base["amount"] = self.rates[(s["service_id"], s["zone"], upper)]
            refuel()
            return {"target": base, "billed": base["amount"], "expected": good}
        if kind == "ZONE":
            base["billed_zone"] = s["zone"] + r.choice([1, 2] if s["zone"] <= 6 else [1])
            base["billed_zone"] = min(8, base["billed_zone"])
            base["amount"] = reprice(base["billed_zone"], s["billable"])
            refuel()
            return {"target": base, "billed": base["amount"], "expected": good}
        if kind == "WEIGHT":
            base["billed_lb"] = px.next_band_max(s["billable"])
            base["amount"] = reprice(s["zone"], base["billed_lb"])
            refuel()
            return {"target": base, "billed": base["amount"], "expected": good}
        if kind == "ACC_NOT_IN_CONTRACT":
            code = r.choice(sorted(NOT_IN_CONTRACT))
            line = {"kind": "ACC", "code": code, "amount": px.money(r.uniform(3.50, 9.00))}
            lines.insert(1, line)
            return {"target": line, "billed": line["amount"], "expected": 0.0}
        if kind == "ACC_PRICE":
            line = r.choice([ln for ln in lines if ln["kind"] == "ACC"])
            fair = line["amount"]
            line["amount"] = px.money(fair * r.uniform(1.2, 1.5) + 0.25)
            return {"target": line, "billed": line["amount"], "expected": fair}
        if kind == "ACC_WITHOUT_CAUSE":
            line = {"kind": "ACC", "code": "RES", "amount": terms["acc"]["RES"]}
            lines.insert(1, line)
            return {"target": line, "billed": line["amount"], "expected": 0.0}
        if kind == "FUEL":
            fuel = next(ln for ln in lines if ln["kind"] == "FUEL")
            fair = fuel["amount"]
            fuel["fuel_bp"] += r.choice([150, 200, 250, 300])
            fuel["amount"] = px.fuel_amount(fuel["basis"], fuel["fuel_bp"])
            return {"target": fuel, "billed": fuel["amount"], "expected": fair}
        raise ValueError(kind)   # DUPLICATE is handled when invoices are cut

    # -- invoices ---------------------------------------------------------------
    def invoices(self, shipments: list[dict]) -> None:
        r = self.rng
        per_invoice: dict[tuple, list[tuple[dict, dict]]] = defaultdict(list)
        pending: list[dict] = []           # answer-key rows waiting for line ids
        types = itertools.cycle(r.sample(SEEDED_TYPES, len(SEEDED_TYPES)))
        for s in shipments:
            lines = self.price(s)
            week = px.monday_of(s["ship_date"])
            key = (s["contract"]["id"], week)
            error = None
            if not s["late_guaranteed"] and r.random() < ERROR_SHARE:
                ok = self.eligible(s, lines)
                error = next(t for t in types if t in ok)
            if error and error != "DUPLICATE":
                row = self.corrupt(s, lines, error)
                pending.append({**row, "type": error, "shipment": s})
            for ln in lines:
                per_invoice[key].append((s, ln))
            if error == "DUPLICATE":
                dup = dict(lines[0])
                per_invoice[(s["contract"]["id"], week + timedelta(days=7))].append((s, dup))
                pending.append({"target": dup, "billed": dup["amount"], "expected": 0.0,
                                "type": "DUPLICATE", "shipment": s})
            if s["late_guaranteed"]:
                total = px.money(sum(ln["amount"] for ln in lines))
                if r.random() < REFUNDED_SHARE:
                    credit = {"kind": "CREDIT", "amount": -total, "reason": "service guarantee"}
                    per_invoice[(s["contract"]["id"], week + timedelta(days=14))].append(
                        (s, credit))
                else:
                    pending.append({"target": lines[0], "billed": total, "expected": 0.0,
                                    "type": "LATE_NOT_REFUNDED", "shipment": s})

        for (con_id, week), rows in sorted(per_invoice.items()):
            s0 = rows[0][0]
            ckey, shipper = s0["carrier"], s0["shipper"]
            inv_date = week + timedelta(days=7)
            inv_no = f"{ckey[:3].upper()}-{shipper[:3].upper()}-{inv_date:%Y%m%d}"
            iid = f"invoice:{inv_no}"
            total = px.money(sum(ln["amount"] for _, ln in rows))
            self.add(_syn("Invoice", iid, invoice_no=inv_no, carrier=ckey, shipper=shipper,
                          invoice_date=inv_date.isoformat(), total=total, lines=len(rows)))
            self.link("ISSUED_BY", iid, f"carrier:{ckey}")
            self.link("BILLED_TO", iid, f"shipper:{shipper}")
            self.link("UNDER_CONTRACT", iid, con_id)
            for n, (s, ln) in enumerate(rows, start=1):
                lid = f"line:{inv_no}:{n:04d}"
                ln["_id"] = lid
                props = {k: v for k, v in ln.items() if not k.startswith("_")}
                self.add(_syn("InvoiceLine", lid, invoice_no=inv_no, line_no=n,
                              invoice_date=inv_date.isoformat(), tracking_no=s["tracking_no"],
                              **props))
                self.link("HAS_LINE", iid, lid)
                self.link("FOR_SHIPMENT", lid, s["id"])

        for p in pending:
            s = p["shipment"]
            self.answer_key.append({
                "line_id": p["target"]["_id"], "shipment_id": s["id"],
                "tracking_no": s["tracking_no"], "error_type": p["type"],
                "rule_id": RULE_FOR[p["type"]], "billed": p["billed"],
                "expected": p["expected"],
                "overcharge": px.money(p["billed"] - p["expected"]),
            })
        self.answer_key.sort(key=lambda row: (row["rule_id"], row["line_id"]))


def generate(areas: dict, weeks: list, seed: int = DEFAULT_SEED, scale: float = 1.0):
    """Returns (nodes, edges, answer_key)."""
    b = Builder(areas, weeks, seed, scale)
    b.carriers()
    b.shippers()
    shipments = b.shipments()
    b.invoices(shipments)
    return b.nodes, b.edges, b.answer_key
