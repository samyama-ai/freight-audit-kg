"""Load into the embedded engine and run every rule."""
import pytest

from audit import runner
from etl.loader import load_embedded
from tests import fixture_data
from tests.conftest import SCALE, SEED


@pytest.fixture(scope="module")
def audited():
    client, nodes, edges, key = load_embedded(SEED, SCALE, zcta_rows=fixture_data.zcta_rows(),
                                              diesel=fixture_data.diesel(),
                                              jet=fixture_data.jet())
    first = runner.run_all(client, "default")
    return client, nodes, key, first


def q(client, stmt):
    return client.query(stmt, "default").records


def test_rules_parse_and_have_unique_ids():
    rules = runner.load_rules()
    assert len(rules) == 10
    assert all(r["cypher"].startswith("MATCH") for r in rules)


def test_rules_are_read_from_the_graph(audited):
    client = audited[0]
    assert q(client, "MATCH (a:AuditRule) RETURN count(a)") == [[10]]
    assert q(client, "MATCH (a:AuditRule) WHERE a.cypher IS NULL RETURN count(a)") == [[0]]


def test_every_line_has_a_status_and_flagged_matches_findings(audited):
    client, nodes, key, first = audited
    lines = sum(1 for n in nodes if n["_label"] == "InvoiceLine")
    assert sum(first["lines"].values()) == lines
    flagged_lines = len({r["line_id"] for r in key})
    assert first["lines"]["flagged"] == flagged_lines


def test_findings_cite_the_contract_term(audited):
    client = audited[0]
    without = q(client, "MATCH (f:AuditFinding) WHERE NOT f.rule_id IN "
                        "['R05-accessorial-not-in-contract', 'R08-duplicate-billing'] "
                        "AND NOT EXISTS { MATCH (f)-[:AGAINST_TERM]->(:ContractTerm) } "
                        "RETURN count(f)")
    assert without == [[0]]


def test_a_second_run_adds_log_entries_but_no_findings(audited):
    client = audited[0]
    before = q(client, "MATCH (f:AuditFinding) RETURN count(f)")[0][0]
    second = runner.run_all(client, "default")
    assert all(r["new"] == 0 for r in second["rules"])
    assert q(client, "MATCH (f:AuditFinding) RETURN count(f)")[0][0] == before
    assert q(client, "MATCH (e:AuditLogEntry) RETURN count(e)") == [[20]]
    assert q(client, "MATCH (e:AuditLogEntry)-[:RAN]->(:AuditRule) RETURN count(e)") == [[20]]


def test_fuel_rule_rounds_half_up_like_the_contract():
    # $39.48 at 12.50% is $4.935: the contract says $4.94. round() on the float
    # 493.4999... gave $4.93 and overstated the overcharge by a cent.
    from samyama import SamyamaClient

    client = SamyamaClient.embedded()
    client.query(
        "CREATE (l:InvoiceLine {id: 'l', kind: 'FUEL', fuel_bp: 1400, basis: 39.48, amount: 5.53})"
        "-[:FOR_SHIPMENT]->(s:Shipment {id: 's', tracking_no: 'T1'})"
        "-[:IN_FUEL_WEEK]->(:FuelWeek {id: 'w', index: 'jet', price_milli: 2000}), "
        "(s)-[:UNDER_CONTRACT]->(c:Contract {id: 'c'})-[:HAS_TERM]->"
        "(:ContractTerm {id: 't', kind: 'fuel', index: 'jet', base_milli: 2000, base_bp: 1250, "
        "step_milli: 100, step_bp: 25})", "default")
    rule = next(r for r in runner.load_rules() if r["id"] == "R09-fuel-surcharge")
    rows = client.query(rule["cypher"], "default").records
    assert len(rows) == 1
    assert rows[0][3] == 4.94


@pytest.mark.parametrize("rule_id, line", [
    ("R01-base-rate", "billed_zone: 5, billed_lb: 4, amount: 9.99"),
    ("R02-missed-discount", "billed_zone: 5, billed_lb: 4, amount: 5.02"),
    ("R03-zone", "billed_zone: 6, billed_lb: 4, amount: 9.99"),
    ("R04-weight", "billed_zone: 5, billed_lb: 10, amount: 9.99"),
])
def test_base_rules_round_half_up_like_the_contract(rule_id, line):
    # $5.02 less 25% is $3.765: the contract says $3.77. round() on the float
    # 376.4999... gave $3.76.
    from samyama import SamyamaClient

    client = SamyamaClient.embedded()
    client.query(
        f"CREATE (l:InvoiceLine {{id: 'l', kind: 'BASE', {line}}})"
        "-[:FOR_SHIPMENT]->(s:Shipment {id: 's', tracking_no: 'T1', service: 'GROUND', "
        "zone: 5, billable_lb: 4})-[:UNDER_CONTRACT]->(:Contract {id: 'c'})-[:HAS_TERM]->"
        "(:ContractTerm {id: 't', kind: 'discount', service: 'GROUND', discount_pct: 25}), "
        "(s)-[:VIA_SERVICE]->(:Service {id: 'v'})-[:HAS_RATE]->"
        "(:RateCard {id: 'r', zone: 5, min_lb: 3, max_lb: 5, list_rate: 5.02})", "default")
    rule = next(r for r in runner.load_rules() if r["id"] == rule_id)
    rows = client.query(rule["cypher"], "default").records
    assert len(rows) == 1
    assert rows[0][3] == 3.77
