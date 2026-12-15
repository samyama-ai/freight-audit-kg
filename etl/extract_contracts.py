"""Read the contract PDFs back with graphrag-rs and score what it extracted.

    python -m etl.contract_docs        # writes the PDFs and contracts.json
    python -m etl.extract_contracts    # extracts, scores, writes the benchmark

graphrag-rs (github.com/samyama-ai/graphrag-rs) ingests the PDFs against
extraction/freight-contract.yaml and keeps its own graph in a data directory.
This module stages only the PDFs (contracts.json is the answer, and must not be
read as a document), runs the ingest, reads every extracted entity back with
`graphrag-rs query`, and compares it with contracts.json field by field.

The extraction uses an LLM (`--provider claude-cli` by default). Select
`codex-cli` to use the authenticated Codex CLI. Provider runs can vary and are
not run by the test suite. `score()` is, on fixed input.

What is scored:
- every clause found, and nothing invented
- every value, against the contract's own figure
- the page graphrag-rs cites against the page the clause is on
- each clause linked to its agreement
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import click

from etl import pricing as px
from etl.contract_docs import CONTRACTS_DIR
from etl.loader import GENERATED_DIR, ROOT

SCHEMA_PATH = ROOT / "extraction" / "freight-contract.yaml"
EXTRACTED_PATH = GENERATED_DIR / "extracted_contracts.json"
BENCHMARK_DIR = ROOT / "benchmarks"

# Extracted entity type -> generator term kind, and how each extracted field
# maps onto the generator's term (as a function of the term).
KIND_FOR = {"Discount": "discount", "AccessorialCharge": "accessorial",
            "FuelTable": "fuel", "ServiceGuarantee": "guarantee"}
FIELDS = {
    "discount": {"service": lambda t: t["service"],
                 "discount_pct": lambda t: t["discount_pct"]},
    "accessorial": {"code": lambda t: t["code"], "price": lambda t: t["price"]},
    "fuel": {"index": lambda t: t["index"],
             "base_pct": lambda t: t["base_bp"] / 100,
             "base_price": lambda t: t["base_milli"] / 1000,
             "step_points": lambda t: t["step_bp"] / 100,
             "step_price": lambda t: t["step_milli"] / 1000},
    "guarantee": {"services": lambda t: GUARANTEED},
}
# Service sets compare as sets of codes: "2DAY and OVERNIGHT" == "OVERNIGHT, 2DAY".
FIELDS["fuel"]["services"] = lambda t: frozenset(
    code for code, index in px.FUEL_INDEX.items() if index == t["index"])
GUARANTEED = frozenset(code for code, (guaranteed, _, _) in px.SERVICES.items() if guaranteed)
# Free text with no single right wording; reported in the result as unscored.
NOT_SCORED = ["ServiceGuarantee.remedy"]
AGREEMENT_FIELDS = ["carrier", "shipper", "effective_from", "effective_to"]
AGREEMENT_PAGE = 1           # parties, number and term are all on page 1
TYPE_FOR = {kind: etype for etype, kind in KIND_FOR.items()}
LINK_FOR = {"Discount": "DISCOUNT_IN", "AccessorialCharge": "ACCESSORIAL_IN",
            "FuelTable": "FUEL_TABLE_IN", "ServiceGuarantee": "GUARANTEE_IN"}

PROPS = ["name", "entity_type", "source_file", "source_page", "source_location",
         "number", "carrier", "shipper", "effective_from", "effective_to", "clause",
         "service", "discount_pct", "code", "price", "index", "base_pct", "base_price",
         "step_points", "step_price", "services", "remedy", "has_conflicts"]


def find_binary() -> str:
    """$GRAPHRAG_RS, else graphrag-rs on PATH, else a sibling checkout's release build."""
    for candidate in (os.environ.get("GRAPHRAG_RS"), shutil.which("graphrag-rs"),
                      str(Path.home() / "github/graphrag-rs/target/release/graphrag-rs"),
                      str(ROOT.parent / "graphrag-rs/target/release/graphrag-rs")):
        if candidate and Path(candidate).is_file():
            return candidate
    raise click.ClickException("graphrag-rs not found: set GRAPHRAG_RS or put it on PATH")


def build_commit(binary: str) -> str | None:
    """The checkout commit the binary was built from, when that can be told.

    The crate version does not move with the code, so the commit is what
    identifies the build. It is only trusted when the binary is newer than the
    checkout's HEAD commit: a pull after the build would otherwise be recorded
    as the code that ran.
    """
    repo = Path(binary).resolve().parent
    out = subprocess.run(["git", "-C", str(repo), "log", "-1", "--format=%h %ct"],
                         capture_output=True, text=True).stdout.split()
    if len(out) != 2:
        return None
    sha, committed = out[0], int(out[1])
    return sha if Path(binary).stat().st_mtime >= committed else None


def _run(args: list[str], what: str, **kw) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(args, capture_output=True, text=True, check=True, **kw)
    except subprocess.CalledProcessError as e:
        raise click.ClickException(f"{what} failed (exit {e.returncode}):\n"
                                   f"{(e.stdout or '')[-1000:]}{(e.stderr or '')[-1000:]}") from e


def _query(binary: str, data_dir: Path, cypher: str) -> list[dict]:
    out = _run([binary, "--data-dir", str(data_dir), "query", cypher], "graphrag-rs query").stdout
    try:
        res = json.loads(out)
    except json.JSONDecodeError as e:
        raise click.ClickException(f"graphrag-rs query did not return JSON: {out[:500]}") from e
    cols = [c.split(".", 1)[-1] for c in res["columns"]]
    return [dict(zip(cols, row, strict=True)) for row in res["records"]]


def extract(pdf_dir: Path, binary: str, provider: str, model: str, echo=print) -> dict:
    """Run graphrag-rs over the PDFs in a fresh data directory. Returns entities and links."""
    with tempfile.TemporaryDirectory(prefix="freight-extract-") as tmp:
        docs, data = Path(tmp) / "docs", Path(tmp) / "data"
        docs.mkdir()
        for pdf in sorted(pdf_dir.glob("*.pdf")):
            shutil.copy2(pdf, docs / pdf.name)
        cmd = [binary, "--provider", provider]
        # Codex CLI uses the locally configured model; its provider adapter
        # deliberately runs without loading user config or MCP servers.
        if provider != "codex-cli":
            cmd.extend(["--model", model])
        cmd.extend(["--data-dir", str(data), "ingest", str(docs), "--schema", str(SCHEMA_PATH)])
        echo(f"[extract] {' '.join(cmd[:5])} ... ingest ({len(list(docs.glob('*.pdf')))} PDFs)")
        # graphrag-rs reports each schema rejection and conflict as a warning.
        env = {**os.environ, "RUST_LOG": os.environ.get("RUST_LOG", "warn")}
        run = subprocess.run(cmd, capture_output=True, text=True, env=env)
        log = re.sub(r"\x1b\[[0-9;]*m", "", run.stdout + run.stderr)   # tracing colours it
        if run.returncode:
            raise click.ClickException(f"graphrag-rs ingest failed:\n{log[-2000:]}")
        returns = ", ".join(f"n.{p}" for p in PROPS)
        entities = _query(binary, data, f"MATCH (n:Entity) RETURN {returns} ORDER BY n.name")
        links = _query(binary, data, "MATCH (a:Entity)-[r]->(b:Entity) "
                                     "RETURN a.name AS src, type(r) AS rel, b.name AS dst "
                                     "ORDER BY src")
    for e in entities:
        if e.get("source_file"):
            e["source_file"] = Path(e["source_file"]).name
    return {"entities": entities,
            "links": [{"from": r["src"], "type": r["rel"], "to": r["dst"]} for r in links],
            "ingest_summary": [ln for ln in log.splitlines()
                               if ln.startswith(("Ingestion", "Graph now", "Not written",
                                                 "Conflicting"))],
            # Warnings name the document, so drop the staging directory from them.
            "ingest_warnings": [ln.split(" WARN ", 1)[-1].replace(str(docs) + "/", "")
                                for ln in log.splitlines() if " WARN " in ln]}


def _same(got, want) -> bool:
    if isinstance(want, (int, float)) and not isinstance(want, bool):
        try:
            return abs(float(got) - float(want)) < 1e-6
        except (TypeError, ValueError):
            return False
    if isinstance(want, frozenset):
        return _services(got) == want
    return str(got).strip().lower() == str(want).strip().lower()


def _services(text) -> frozenset:
    """'2DAY and OVERNIGHT' -> {'2DAY', 'OVERNIGHT'}: service codes, however joined."""
    return frozenset(code for code in px.SERVICES if code in str(text or "").upper())


def _mismatch(entity: str, check: str, got=None, want=None, **extra) -> dict:
    """One shape for every mismatch, so the list can be filtered by `check`."""
    return {"entity": entity, "check": check, "got": got, "want": want, **extra}


def score(contracts: list[dict], extracted: dict) -> dict:
    """Compare extracted entities with the contracts that were written. Pure, testable."""
    mismatches = []
    by_name: dict[str, dict] = {}
    for e in extracted["entities"]:
        if e["name"] in by_name:
            # graphrag-rs keys entities by name, so this should not happen; if
            # it does, scoring the first silently would hide the second.
            mismatches.append(_mismatch(e["name"], "duplicate name"))
            continue
        by_name[e["name"]] = e
    linked = {(lk["from"], lk["type"], lk["to"]) for lk in extracted["links"]}
    fields = {"checked": 0, "correct": 0}
    pages = {"checked": 0, "correct": 0}
    found = links_ok = 0
    expected_names = set()

    def check_page(name, e, want):
        pages["checked"] += 1
        if e.get("source_page") == want:
            pages["correct"] += 1
        else:
            mismatches.append(_mismatch(name, "source_page", e.get("source_page"), want,
                                        cited=e.get("source_location")))

    def check_value(name, field, got, want):
        fields["checked"] += 1
        if _same(got, want):
            fields["correct"] += 1
        else:
            if isinstance(want, frozenset):
                want = " and ".join(sorted(want))
            mismatches.append(_mismatch(name, field, got, want))

    for c in contracts:
        no = c["contract_no"]
        expected_names.add(no)
        agreement = by_name.get(no)
        if agreement is None:
            mismatches.append(_mismatch(no, "found", None, "Agreement"))
        else:
            found += 1
            for f in AGREEMENT_FIELDS:
                check_value(no, f, agreement.get(f), c[f])
            check_page(no, agreement, AGREEMENT_PAGE)
        for t in c["terms"]:
            name = f"{no} clause {t['clause']}"
            expected_names.add(name)
            e = by_name.get(name)
            if e is None:
                mismatches.append(_mismatch(name, "found", None, TYPE_FOR[t["kind"]]))
                continue
            found += 1
            if e.get("entity_type") != TYPE_FOR[t["kind"]]:
                mismatches.append(_mismatch(name, "entity_type", e.get("entity_type"),
                                            TYPE_FOR[t["kind"]]))
            for f, want in FIELDS[t["kind"]].items():
                check_value(name, f, e.get(f), want(t))
            check_page(name, e, t["page"])
            # The link the clause should have, whatever type it was extracted as.
            link = LINK_FOR[TYPE_FOR[t["kind"]]]
            if (name, link, no) in linked:
                links_ok += 1
            else:
                mismatches.append(_mismatch(name, "linked", None, f"{link} -> {no}"))
    invented = sorted(set(by_name) - expected_names)
    n_terms = sum(len(c["terms"]) for c in contracts)

    def rate(ok, n):
        return round(ok / n, 4) if n else None

    return {
        "entities": {"expected": len(expected_names), "found": found,
                     "invented": invented, "recall": rate(found, len(expected_names))},
        "values": {**fields, "accuracy": rate(fields["correct"], fields["checked"])},
        "pages": {**pages, "accuracy": rate(pages["correct"], pages["checked"])},
        "links": {"expected": n_terms, "found": links_ok, "rate": rate(links_ok, n_terms)},
        "not_scored": NOT_SCORED,
        "mismatches": mismatches,
    }


def _pct(x) -> str:
    return "n/a" if x is None else f"{x:.1%}"


def format_score(s: dict) -> str:
    e, v, p, k = s["entities"], s["values"], s["pages"], s["links"]
    return "\n".join([
        f"  entities  {e['found']}/{e['expected']} found, {len(e['invented'])} invented",
        f"  values    {v['correct']}/{v['checked']} correct ({_pct(v['accuracy'])})",
        f"  pages     {p['correct']}/{p['checked']} cited on the right page "
        f"({_pct(p['accuracy'])})",
        f"  links     {k['found']}/{k['expected']} clauses linked to their agreement",
    ])


@click.command()
@click.option("--pdf-dir", type=click.Path(path_type=Path), default=CONTRACTS_DIR,
              show_default=True)
@click.option("--provider", default="claude-cli", show_default=True)
@click.option("--model", default="claude-haiku-4-5", show_default=True)
@click.option("--output", type=click.Path(path_type=Path), default=None,
              help="Benchmark JSON path (defaults to a provider-specific filename).")
def main(pdf_dir, provider, model, output):
    truth_path = pdf_dir / "contracts.json"
    if not truth_path.exists():
        raise click.ClickException(f"{truth_path} missing: run `python -m etl.contract_docs`")
    truth = json.loads(truth_path.read_text())
    # The seed comes from the PDFs' own manifest, so the result cannot be filed
    # under a dataset it did not read.
    seed, scale, contracts = truth["seed"], truth["scale"], truth["contracts"]
    binary = find_binary()
    version = _run([binary, "--version"], "graphrag-rs --version").stdout.strip()
    commit = build_commit(binary)
    extracted = extract(pdf_dir, binary, provider, model, echo=click.echo)
    EXTRACTED_PATH.parent.mkdir(parents=True, exist_ok=True)
    EXTRACTED_PATH.write_text(json.dumps(extracted, indent=2) + "\n")
    result = score(contracts, extracted)
    click.echo("[score]\n" + format_score(result))
    BENCHMARK_DIR.mkdir(parents=True, exist_ok=True)
    provider_label = "codex-cli default model" if provider == "codex-cli" else model
    out = output or (BENCHMARK_DIR / f"contract-extraction-seed{seed}-codex-cli.json"
                     if provider == "codex-cli" else
                     BENCHMARK_DIR / f"contract-extraction-seed{seed}.json")
    out = out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "seed": seed, "scale": scale, "provider": provider, "model": provider_label,
        "graphrag_rs": version, "graphrag_rs_commit": commit,
        "schema": str(SCHEMA_PATH.relative_to(ROOT)),
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "documents": len(contracts), "ingest_summary": extracted["ingest_summary"],
        "ingest_warnings": extracted["ingest_warnings"],
        **result}, indent=2) + "\n")
    # --output can point anywhere, so a path outside the repo must not raise after the
    # result has already been written and scored.
    def shown(path: Path) -> str:
        try:
            return str(path.relative_to(ROOT))
        except ValueError:
            return str(path)

    click.echo(f"  -> {shown(out)}; extracted entities -> {shown(EXTRACTED_PATH)}")


if __name__ == "__main__":
    main()
