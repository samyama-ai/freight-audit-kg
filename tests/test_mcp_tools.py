"""The MCP tools answer from the audited graph, and quote what they rest on."""
import pytest
import yaml

from audit import runner
from etl.loader import ROOT, load_embedded
from mcp_server import server, tools
from tests import fixture_data
from tests.conftest import SCALE, SEED

G = "default"


@pytest.fixture(scope="module")
def audited():
    client, nodes, _, key = load_embedded(SEED, SCALE, zcta_rows=fixture_data.zcta_rows(),
                                          diesel=fixture_data.diesel(),
                                          jet=fixture_data.jet())
    runner.run_all(client, G)
    return client, nodes, key


def test_every_answer_says_the_data_is_generated(audited):
    client = audited[0]
    for answer in (tools.audit_summary(client, G), tools.list_rules(client, G),
                   tools.top_claims(client, G, 3), tools.audit_log(client, G, 3)):
        assert answer["note"] == tools.NOTE and answer["rows"]


def test_summary_counts_every_line(audited):
    client, nodes, _ = audited
    rows = tools.audit_summary(client, G)["rows"]
    assert sum(r[2] for r in rows) == sum(1 for n in nodes if n["_label"] == "InvoiceLine")


def test_shipper_filter_accepts_key_or_name(audited):
    client = audited[0]
    by_key = tools.audit_summary(client, G, "harbor")["rows"]
    by_name = tools.audit_summary(client, G, "harbor home goods")["rows"]
    assert by_key == by_name and {r[0] for r in by_key} == {"Harbor Home Goods"}


def test_recoverable_matches_the_answer_key(audited):
    client, _, key = audited
    rows = tools.recoverable_by_carrier(client, G)["rows"]
    assert sum(r[2] for r in rows) == len(key)
    assert abs(sum(r[3] for r in rows) - sum(k["overcharge"] for k in key)) <= 0.01 * len(key)


def test_why_flagged_explains_a_seeded_error_with_its_clause(audited):
    client, _, key = audited
    row = next(k for k in key if k["rule_id"] == "R03-zone")
    answer = tools.why_flagged(client, G, row["tracking_no"].lower())
    cols = answer["columns"]
    found = [dict(zip(cols, r, strict=True)) for r in answer["rows"]]
    assert len(found) == 1
    assert abs(found[0]["recoverable"] - row["overcharge"]) <= 0.01
    assert found[0]["clause"] and "less" in found[0]["clause_text"]


def test_unclaimed_refunds_are_late(audited):
    client = audited[0]
    for _, _, committed, delivered, owed in tools.unclaimed_refunds(client, G, 50)["rows"]:
        assert delivered > committed and owed > 0


def test_contract_terms_and_filters(audited):
    client = audited[0]
    carrier = tools.top_claims(client, G, 1)["rows"][0][0]
    only = tools.top_claims(client, G, 50, carrier=carrier.split()[0])["rows"]
    assert {r[0] for r in only} == {carrier}
    rule = tools.top_claims(client, G, 50, rule_id="R08-duplicate-billing")["rows"]
    assert {r[3] for r in rule} == {"R08-duplicate-billing"}


def test_input_cannot_break_out_of_a_string(audited):
    client = audited[0]
    hostile = "x\" }) MATCH (n) DETACH DELETE n //"
    assert tools.why_flagged(client, G, hostile)["rows"] == []
    assert tools.audit_summary(client, G)["rows"]


def test_limits_are_clamped(audited):
    client = audited[0]
    assert len(tools.top_claims(client, G, 10_000)["rows"]) <= 200
    assert len(tools.top_claims(client, G, -5)["rows"]) == 1


def test_server_exposes_every_tool_and_config_lists_them():
    config = yaml.safe_load((ROOT / "mcp_server" / "config.yaml").read_text())
    assert config["tools"] == server.TOOL_NAMES
    assert all(hasattr(tools, name) and hasattr(server, name) for name in server.TOOL_NAMES)
