"""Contract PDFs: every clause on the page its ContractTerm says, same bytes every time."""
import json
import re

import pytest
from pypdf import PdfReader

from etl import contract_docs
from tests.conftest import SCALE, SEED


@pytest.fixture(scope="module")
def written(built, tmp_path_factory):
    nodes, edges, _ = built
    contracts = contract_docs.contracts_from(nodes, edges)
    out = tmp_path_factory.mktemp("contracts")
    contract_docs.write_all(contracts, out, seed=SEED, scale=SCALE)
    return contracts, out


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def test_one_pdf_per_contract_and_a_truth_file(written, built):
    contracts, out = written
    n_contracts = sum(1 for n in built[0] if n["_label"] == "Contract")
    assert len(contracts) == n_contracts
    assert sorted(p.name for p in out.glob("*.pdf")) == sorted(c["file"] for c in contracts)
    truth = json.loads((out / "contracts.json").read_text())
    assert truth == {"seed": SEED, "scale": SCALE, "contracts": contracts}


def test_every_clause_is_on_its_declared_page(written):
    contracts, out = written
    for c in contracts:
        pages = [_flat(p.extract_text()) for p in PdfReader(out / c["file"]).pages]
        assert len(pages) == contract_docs.PAGES
        for t in c["terms"]:
            clause = _flat(f"{t['clause']} {t['text']}")
            on = [i + 1 for i, text in enumerate(pages) if clause in text]
            assert on == [t["page"]], (c["contract_no"], t["clause"], on)


def test_terms_carry_their_values_into_the_text(written):
    contracts, _ = written
    for c in contracts:
        for t in c["terms"]:
            if t["kind"] == "discount":
                assert f"less {t['discount_pct']}%" in t["text"]
            elif t["kind"] == "accessorial":
                assert f"${t['price']:.2f}" in t["text"]
            elif t["kind"] == "fuel":
                assert f"{t['base_bp'] / 100:.2f}%" in t["text"]
                assert f"${t['base_milli'] / 1000:.2f}/gal" in t["text"]


def test_same_contract_same_bytes(written, tmp_path):
    contracts, out = written
    contract_docs.write_pdf(contracts[0], tmp_path / "again.pdf")
    assert (tmp_path / "again.pdf").read_bytes() == (out / contracts[0]["file"]).read_bytes()
