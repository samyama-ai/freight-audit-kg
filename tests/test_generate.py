from collections import Counter

from etl.generate import RULE_FOR, SEEDED_TYPES
from tests.conftest import SEED, build_fixture


def test_same_seed_same_graph(built):
    again = build_fixture()
    assert [n["id"] for n in built[0]] == [n["id"] for n in again[0]]
    assert built[2] == again[2]


def test_different_seed_different_graph(built):
    other = build_fixture(SEED + 1)
    assert built[2] != other[2]


def test_every_error_type_is_seeded(built):
    types = Counter(r["error_type"] for r in built[2])
    assert set(SEEDED_TYPES) <= set(types)
    assert set(types) <= set(RULE_FOR)


def test_answer_key_points_at_real_lines_and_overcharges(built):
    nodes, _, key = built
    lines = {n["id"]: n for n in nodes if n["_label"] == "InvoiceLine"}
    assert all(r["line_id"] in lines for r in key)
    assert all(r["overcharge"] > 0 for r in key)
    assert all(r["rule_id"] == RULE_FOR[r["error_type"]] for r in key)
    assert len({(r["rule_id"], r["line_id"]) for r in key}) == len(key)


def test_invoice_totals_reconcile_to_their_lines(built):
    nodes, edges, _ = built
    amount = {n["id"]: n["amount"] for n in nodes if n["_label"] == "InvoiceLine"}
    sums = Counter()
    for e in edges:
        if e["_type"] == "HAS_LINE":
            sums[e["src"]] += amount[e["dst"]]
    for n in nodes:
        if n["_label"] == "Invoice":
            assert abs(n["total"] - sums[n["id"]]) < 0.005, n["id"]


def test_carriers_and_shippers_are_coined_and_synthetic(built):
    nodes = built[0]
    for n in nodes:
        if n["_label"] in ("Carrier", "Shipper", "Shipment", "InvoiceLine"):
            assert n["provenance"] == "synthetic" and n["source"] == "generated"


def test_shipments_stay_in_the_contiguous_us(built):
    nodes = built[0]
    dests = {n["dest_zip3"] for n in nodes if n["_label"] == "Shipment"}
    origins = {n["zip3"] for n in nodes if n["_label"] == "Facility"}
    assert dests and not (dests | origins) & {"968", "995"}


def test_air_services_use_the_jet_fuel_table(built):
    # Written out, not imported from etl.pricing, so a wrong mapping there fails here.
    expected = {"GROUND": "diesel", "2DAY": "jet", "OVERNIGHT": "jet"}
    nodes, edges, _ = built
    service = {n["id"]: n["service"] for n in nodes if n["_label"] == "Shipment"}
    fuel_weeks = {n["id"]: n for n in nodes if n["_label"] == "FuelWeek"}
    links = [(e["src"], e["dst"]) for e in edges if e["_type"] == "IN_FUEL_WEEK"]
    assert len(links) == len(service)                     # one each, no duplicates
    assert {src for src, _ in links} == set(service)
    for src, dst in links:
        assert dst in fuel_weeks, (src, dst)
        assert fuel_weeks[dst]["index"] == expected[service[src]], (src, dst)
    assert {fuel_weeks[dst]["index"] for _, dst in links} == {"diesel", "jet"}
    terms = [n for n in nodes if n["_label"] == "ContractTerm" and n["kind"] == "fuel"]
    contracts = [n for n in nodes if n["_label"] == "Contract"]
    assert sorted(t["index"] for t in terms) == sorted(["diesel", "jet"] * len(contracts))
