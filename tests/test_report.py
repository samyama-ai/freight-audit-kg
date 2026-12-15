"""The action plan agrees with the findings it is built from."""
import csv

import pytest

from audit import evaluate, report, runner
from etl.loader import load_embedded
from tests import fixture_data
from tests.conftest import SCALE, SEED


@pytest.fixture(scope="module")
def audited(tmp_path_factory):
    client, _, _, key = load_embedded(SEED, SCALE, zcta_rows=fixture_data.zcta_rows(),
                                      diesel=fixture_data.diesel(),
                                      jet=fixture_data.jet())
    runner.run_all(client, "default")
    out = tmp_path_factory.mktemp("reports")
    return client, key, out, report.build_reports(client, "default", out)


def test_every_rule_has_an_action_in_one_part():
    assert set(report.ACTIONS) == set(evaluate.RULE_IDS)
    assert {part for part, _ in report.ACTIONS.values()} == {"contract", "process"}


def test_one_plan_per_shipper_and_one_claims_file_per_carrier(audited):
    client, _, out, written = audited
    plans = [p for p in written if p.name.startswith("action-plan-")]
    assert len(plans) == len(report.shippers(client, "default"))
    assert all(p.parent == out for p in written)


def test_claims_files_hold_every_finding_once(audited):
    _, key, out, _ = audited
    rows = []
    for path in out.glob("claims-*.csv"):
        with path.open() as fh:
            rows += list(csv.DictReader(fh))
    assert sorted((r["rule_id"], r["line_id"]) for r in rows) == \
        sorted((r["rule_id"], r["line_id"]) for r in key)
    total = sum(float(r["overcharge"]) for r in rows)
    seeded = sum(r["overcharge"] for r in key)
    assert abs(total - seeded) <= 0.01 * len(rows)


def test_claims_cite_a_clause_unless_the_contract_has_none(audited):
    _, _, out, _ = audited
    for path in out.glob("claims-*.csv"):
        with path.open() as fh:
            for r in csv.DictReader(fh):
                if r["rule_id"] in ("R05-accessorial-not-in-contract", "R08-duplicate-billing"):
                    assert r["clause"] == ""
                else:
                    assert r["clause"] and r["page"], r


def test_plan_has_three_parts_and_says_the_data_is_synthetic(audited):
    _, _, _, written = audited
    text = next(p for p in written if p.name.startswith("action-plan-")).read_text()
    for heading in ("## Summary", "## 1. Recoverable now", "## 2. Contract issues",
                    "## 3. Process issues"):
        assert heading in text
    assert "synthetic" in text
