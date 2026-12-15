"""Score the rules against the answer key: every seeded error caught, nothing else."""
import pytest

from audit import evaluate, runner
from etl.loader import load_embedded
from tests import fixture_data
from tests.conftest import SCALE, SEED


@pytest.fixture(scope="module")
def report():
    client, _, _, key = load_embedded(SEED, SCALE, zcta_rows=fixture_data.zcta_rows(),
                                      diesel=fixture_data.diesel(),
                                      jet=fixture_data.jet())
    runner.run_all(client, "default")
    return evaluate.evaluate(client, key)


def test_every_rule_catches_its_seeded_errors_and_nothing_else(report):
    for rule_id, r in report["rules"].items():
        assert r["fp"] == 0 and r["fn"] == 0, (rule_id, r)


def test_every_rule_is_scored(report):
    assert set(report["rules"]) == set(evaluate.RULE_IDS)
    assert all(r["tp"] > 0 for r in report["rules"].values())


def test_overcharges_agree_with_the_answer_key(report):
    for rule_id, r in report["rules"].items():
        assert r["amount_mismatches"] == 0, (rule_id, r)
    t = report["total"]
    assert abs(t["found_overcharge"] - t["seeded_overcharge"]) < 0.005


def test_report_formats(report):
    text = evaluate.format_report(report)
    assert "TOTAL" in text and "R10-late-delivery-refund" in text
