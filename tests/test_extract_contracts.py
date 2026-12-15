"""Scoring an extraction against the contracts that were written. No LLM, no graphrag-rs."""
import copy

import pytest

from etl import contract_docs
from etl import extract_contracts as ex


@pytest.fixture(scope="module")
def contracts(built):
    nodes, edges, _ = built
    return contract_docs.contracts_from(nodes, edges)


def _as_text(value):
    return " and ".join(sorted(value)) if isinstance(value, frozenset) else value


def perfect(contracts) -> dict:
    """What a flawless extraction would return."""
    entities, links = [], []
    for c in contracts:
        no = c["contract_no"]
        entities.append({"name": no, "entity_type": "Agreement",
                         "source_page": ex.AGREEMENT_PAGE,
                         **{f: c[f] for f in ex.AGREEMENT_FIELDS}})
        for t in c["terms"]:
            name, etype = f"{no} clause {t['clause']}", ex.TYPE_FOR[t["kind"]]
            values = {f: _as_text(want(t)) for f, want in ex.FIELDS[t["kind"]].items()}
            entities.append({"name": name, "entity_type": etype, "source_page": t["page"],
                             **values})
            links.append({"from": name, "type": ex.LINK_FOR[etype], "to": no})
    return {"entities": entities, "links": links}


def _clause(contract, kind, nth=0):
    """The name of the nth clause of a kind, so tests never assume clause numbers."""
    t = [t for t in contract["terms"] if t["kind"] == kind][nth]
    return f"{contract['contract_no']} clause {t['clause']}", t


def _checks(s):
    return sorted(m["check"] for m in s["mismatches"])


def test_a_flawless_extraction_scores_full_marks(contracts):
    s = ex.score(contracts, perfect(contracts))
    assert s["entities"]["recall"] == 1.0 and not s["entities"]["invented"]
    assert s["values"]["accuracy"] == 1.0
    assert s["pages"]["accuracy"] == 1.0
    assert s["links"]["rate"] == 1.0
    assert s["mismatches"] == []
    assert s["not_scored"] == ["ServiceGuarantee.remedy"]


def test_each_kind_of_clause_error_is_counted_once(contracts):
    got = copy.deepcopy(perfect(contracts))
    by_name = {e["name"]: e for e in got["entities"]}
    c = contracts[0]
    discount, _ = _clause(c, "discount")
    fuel, fuel_term = _clause(c, "fuel")
    unlinked, _ = _clause(c, "guarantee")
    missing, _ = _clause(c, "accessorial")
    assert len({discount, fuel, unlinked, missing}) == 4

    by_name[discount]["discount_pct"] += 1                    # wrong value
    by_name[fuel]["source_page"] = fuel_term["page"] + 1      # wrong page, never a no-op
    got["links"] = [lk for lk in got["links"] if lk["from"] != unlinked]
    got["entities"] = [e for e in got["entities"] if e["name"] != missing]
    invented = f"{c['contract_no']} clause 99.9"
    got["entities"].append({"name": invented, "entity_type": "Discount"})

    s = ex.score(contracts, got)
    n_terms = sum(len(c["terms"]) for c in contracts)
    assert s["entities"]["found"] == s["entities"]["expected"] - 1
    assert s["entities"]["invented"] == [invented]
    assert s["values"]["checked"] - s["values"]["correct"] == 1
    assert s["pages"]["checked"] - s["pages"]["correct"] == 1
    assert s["links"]["found"] == n_terms - 2          # the unlinked clause and the missing one
    assert _checks(s) == ["discount_pct", "found", "linked", "source_page"]


def test_agreement_errors_are_counted_and_recorded(contracts):
    got = copy.deepcopy(perfect(contracts))
    first, second = contracts[0]["contract_no"], contracts[1]["contract_no"]
    agreement = next(e for e in got["entities"] if e["name"] == first)
    agreement["carrier"] = "Someone Else"
    agreement["source_page"] = 6
    got["entities"] = [e for e in got["entities"] if e["name"] != second]

    s = ex.score(contracts, got)
    assert s["entities"]["found"] == s["entities"]["expected"] - 1
    assert s["values"]["checked"] - s["values"]["correct"] == 1
    assert s["pages"]["checked"] - s["pages"]["correct"] == 1
    assert _checks(s) == ["carrier", "found", "source_page"]
    page = next(m for m in s["mismatches"] if m["check"] == "source_page")
    assert (page["entity"], page["got"], page["want"]) == (first, 6, ex.AGREEMENT_PAGE)


def test_a_clause_extracted_as_the_wrong_type_is_still_judged_on_its_own_link(contracts):
    got = copy.deepcopy(perfect(contracts))
    name, _ = _clause(contracts[0], "discount")
    e = next(e for e in got["entities"] if e["name"] == name)
    e["entity_type"] = "AccessorialCharge"      # its DISCOUNT_IN link is still correct

    s = ex.score(contracts, got)
    assert s["links"]["rate"] == 1.0
    assert _checks(s) == ["entity_type"]


def test_service_sets_are_scored_whatever_their_wording(contracts):
    got = copy.deepcopy(perfect(contracts))
    guarantee, _ = _clause(contracts[0], "guarantee")
    fuel, _ = _clause(contracts[0], "fuel")
    by_name = {e["name"]: e for e in got["entities"]}
    by_name[guarantee]["services"] = "OVERNIGHT, 2DAY"
    by_name[fuel]["services"] = "all services"

    s = ex.score(contracts, got)
    assert _checks(s) == ["services"]
    assert next(m for m in s["mismatches"])["entity"] == fuel


def test_a_duplicate_name_is_reported_not_silently_merged(contracts):
    got = copy.deepcopy(perfect(contracts))
    got["entities"].append(dict(got["entities"][0]))
    s = ex.score(contracts, got)
    assert _checks(s) == ["duplicate name"]


def test_an_empty_extraction_scores_and_formats(contracts):
    s = ex.score(contracts, {"entities": [], "links": []})
    assert s["entities"]["found"] == 0 and s["values"]["checked"] == 0
    assert s["values"]["accuracy"] is None
    text = ex.format_score(s)
    assert "n/a" in text and "0/" in text


def test_numbers_compare_by_value_and_text_ignores_case():
    assert ex._same("17", 17) and ex._same(13.5, 13.50) and not ex._same("n/a", 17)
    assert ex._same("ground", "GROUND") and not ex._same("2DAY", "GROUND")
