"""Build and load the freight audit graph into Samyama.

Same habits as supplychain-logistics-kg:

* **It verifies edges, not just nodes.** An edge whose endpoint is missing is
  silently skipped by the engine, so verification counts every label AND every
  edge type against what was sent and exits non-zero on any difference.
* **It runs without the engine.** `--dry-run` writes the whole load as Cypher.

It also writes the answer key, data/generated/answer_key.csv: every seeded
billing error, the rule that should catch it and the overcharge. The graph never
contains it; audit/evaluate.py reads it to score the rules.

Usage:
    python -m etl.download_data                 # once, fetches data/raw/
    python -m etl.loader --dry-run              # emit Cypher, no engine needed
    python -m etl.loader                        # embedded engine, then exits
    python -m etl.loader --url http://127.0.0.1:8080 --graph freight-audit --reset
"""
from __future__ import annotations

import csv
import sys
import time
from collections import Counter
from pathlib import Path

import click

from etl import download_data, real_layer
from etl import generate as gen
from etl.helpers import (
    GENERATED_SOURCE,
    REAL,
    SYNTHETIC,
    create_edges,
    create_nodes,
    edge_props,
    props_map,
)

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "schema" / "freight_audit_kg.cypher"
GENERATED_DIR = ROOT / "data" / "generated"
DRY_RUN_PATH = GENERATED_DIR / "load.cypher"
ANSWER_KEY_PATH = GENERATED_DIR / "answer_key.csv"
GRAPH = "default"

# Pinned to the schema header and docs by tests/test_docs_match_data.py.
REAL_LABELS = ["ZIP3", "FuelWeek"]
SYNTHETIC_LABELS = [
    "Carrier", "Service", "RateCard", "Shipper", "Facility", "Contract", "ContractTerm",
    "Shipment", "TrackingEvent", "Invoice", "InvoiceLine",
]
NODE_LABELS = REAL_LABELS + SYNTHETIC_LABELS
# Written by audit/runner.py, not by this loader.
AUDIT_LABELS = ["AuditRule", "AuditFinding", "AuditLogEntry"]

ANSWER_KEY_FIELDS = ["line_id", "shipment_id", "tracking_no", "error_type", "rule_id",
                     "billed", "expected", "overcharge"]


class MissingData(RuntimeError):
    """data/raw/ is incomplete. Raised rather than loading a partial graph."""


def build(seed: int = gen.DEFAULT_SEED, scale: float = 1.0,
          raw_dir: Path = download_data.RAW_DIR, zcta_rows=None, diesel=None, jet=None):
    """Assemble the graph. Returns (nodes, edges, answer_key).

    `zcta_rows`, `diesel` and `jet` let tests pass a small real-shaped fixture
    instead of reading data/raw/.
    """
    if zcta_rows is None or diesel is None or jet is None:
        gone = download_data.missing(raw_dir)
        if gone:
            raise MissingData(
                f"{len(gone)} source file(s) missing from {raw_dir}: {', '.join(gone)}. "
                f"Run `python -m etl.download_data`.")
    real_nodes, areas, weeks = real_layer.build(raw_dir, zcta_rows, diesel, jet)
    nodes, edges, answer_key = gen.generate(areas, weeks, seed=seed, scale=scale)
    return real_nodes + nodes, edges, answer_key


def check_integrity(nodes: list[dict], edges: list[dict]) -> list[str]:
    """Everything checkable before a single statement is sent."""
    problems: list[str] = []
    ids = Counter(n["id"] for n in nodes)
    problems += [f"duplicate id: {i} appears {c} times" for i, c in ids.items() if c > 1]
    known = set(ids)
    for e in edges:
        for end in ("src", "dst"):
            if e[end] not in known:
                problems.append(f"{e['_type']}: {end} {e[end]!r} matches no node -- this "
                                f"edge would be silently skipped by the engine")
    if problems:
        return problems
    unknown = {n["_label"] for n in nodes} - set(NODE_LABELS)
    if unknown:
        problems.append(f"labels not declared in NODE_LABELS: {sorted(unknown)}")
    for n in nodes:
        want = REAL if n["_label"] in REAL_LABELS else SYNTHETIC
        if n.get("provenance") != want:
            problems.append(f"{n['id']} is a {n['_label']} but is stamped "
                            f"{n.get('provenance')!r}, expected {want!r}")
        if (n.get("source") == GENERATED_SOURCE) != (want == SYNTHETIC):
            problems.append(f"{n['id']} has source {n.get('source')!r}")
    # No public source supplies an edge here: every link is generated, even one
    # that ends on a real ZIP3 area or fuel week.
    problems += [f"{e['_type']} {e['src']} -> {e['dst']} is stamped {e.get('provenance')!r}"
                 for e in edges if e.get("provenance") != SYNTHETIC]
    return problems


class HttpClient:
    """Minimal client over the engine's `POST /api/query`, standard library only.

    Matches SamyamaClient's `.query(stmt, graph)` shape so `create_nodes` and
    `create_edges` work against either without knowing which they have.
    """

    def __init__(self, url: str):
        self.url = url.rstrip("/") + "/api/query"

    class _Result:
        __slots__ = ("records", "columns")

        def __init__(self, payload: dict):
            self.records = payload.get("records") or []
            self.columns = payload.get("columns") or []

    def query(self, statement: str, graph: str = GRAPH):
        import json
        import urllib.error
        import urllib.request

        body = json.dumps({"query": statement, "graph": graph}).encode()
        req = urllib.request.Request(self.url, data=body,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                return self._Result(json.loads(resp.read()))
        except urllib.error.HTTPError as exc:
            detail = exc.read()[:400].decode(errors="replace")
            raise RuntimeError(f"HTTP {exc.code}: {detail}\n  {statement[:180]}") from exc


def connect(url: str | None):
    """An HTTP client for a URL, the embedded engine otherwise.

    A graph loaded into the embedded engine is gone when the process exits. It
    serves the tests, the demo and the MCP server, which load and query in one
    run. To keep a graph, load it into a running server with --url.
    """
    if url:
        return HttpClient(url)
    from samyama import SamyamaClient
    return SamyamaClient.embedded()


def schema_statements() -> list[str]:
    out = []
    for raw in SCHEMA_PATH.read_text(encoding="utf-8").splitlines():
        stmt = raw.split("//", 1)[0].strip().rstrip(";")
        if stmt:
            out.append(stmt)
    return out


def apply_schema(client, graph: str = GRAPH, log=None) -> int:
    applied = 0
    for stmt in schema_statements():
        try:
            client.query(stmt, graph)
            applied += 1
        except Exception as exc:  # already exists, or unsupported syntax
            if log:
                log(f"  ! schema stmt skipped ({exc.__class__.__name__}): {stmt[:60]}")
    return applied


def reset_graph(client, graph: str = GRAPH) -> None:
    client.query("MATCH (n) DETACH DELETE n", graph)


def load(client, nodes: list[dict], edges: list[dict], graph: str = GRAPH, log=None) -> None:
    """Send everything. Nodes by label, then edges by type."""
    say = log or (lambda _msg: None)
    by_label: dict[str, list[dict]] = {}
    for n in nodes:
        by_label.setdefault(n["_label"], []).append(n)
    for label in NODE_LABELS:
        rows = by_label.get(label, [])
        if rows:
            create_nodes(client, graph, label, rows)
            say(f"  {label:16} {len(rows):7,}")
    label_of = {n["id"]: n["_label"] for n in nodes}
    by_type: dict[str, list[dict]] = {}
    for e in edges:
        by_type.setdefault(e["_type"], []).append(e)
    for edge_type, rows in sorted(by_type.items()):
        create_edges(client, graph, rows, label_of)
        say(f"  {edge_type:16} {len(rows):7,}")


def scalar(client, statement: str, graph: str = GRAPH):
    return client.query(statement, graph).records[0][0]


def verify(client, nodes: list[dict], edges: list[dict], graph: str = GRAPH) -> list[str]:
    """Count what is in the graph against what was sent. Per label, per type."""
    mismatches: list[str] = []
    sent_nodes = Counter(n["_label"] for n in nodes)
    for label in NODE_LABELS:
        expected = sent_nodes.get(label, 0)
        got = scalar(client, f"MATCH (n:{label}) RETURN count(n) AS n", graph)
        if got != expected:
            mismatches.append(f"{label}: expected {expected}, graph has {got}")
    for edge_type, expected in sorted(Counter(e["_type"] for e in edges).items()):
        got = scalar(client, f"MATCH ()-[r:{edge_type}]->() RETURN count(r) AS n", graph)
        if got != expected:
            mismatches.append(f"{edge_type}: expected {expected}, graph has {got}"
                              + ("  <- endpoints probably missing" if got < expected else ""))
    return mismatches


def write_answer_key(answer_key: list[dict], path: Path = ANSWER_KEY_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=ANSWER_KEY_FIELDS)
        w.writeheader()
        w.writerows(answer_key)
    return path


def read_answer_key(path: Path = ANSWER_KEY_PATH) -> list[dict]:
    with path.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        for k in ("billed", "expected", "overcharge"):
            r[k] = float(r[k])
    return rows


def load_embedded(seed: int = gen.DEFAULT_SEED, scale: float = 1.0, zcta_rows=None,
                  diesel=None, jet=None, log=None):
    """Build, check, load into a fresh embedded engine and verify.

    Returns (client, nodes, edges, answer_key). Raises on any integrity or count
    problem: a graph that loaded short would audit slightly wrong.
    """
    nodes, edges, answer_key = build(seed, scale, zcta_rows=zcta_rows, diesel=diesel,
                                     jet=jet)
    problems = check_integrity(nodes, edges)
    if problems:
        raise RuntimeError("integrity check failed: " + "; ".join(problems[:5]))
    client = connect(None)
    apply_schema(client)
    load(client, nodes, edges, log=log)
    mismatches = verify(client, nodes, edges)
    if mismatches:
        raise RuntimeError("load verification failed: " + "; ".join(mismatches))
    return client, nodes, edges, answer_key


def write_cypher(nodes: list[dict], edges: list[dict], path: Path = DRY_RUN_PATH) -> Path:
    """Emit the whole load as Cypher. No engine required."""
    path.parent.mkdir(parents=True, exist_ok=True)
    label_of = {n["id"]: n["_label"] for n in nodes}
    with path.open("w", encoding="utf-8") as out:
        out.write("// Generated by etl/loader.py --dry-run. Do not edit.\n\n")
        for stmt in schema_statements():
            out.write(stmt + ";\n")
        out.write("\n")
        for n in nodes:
            out.write(f"CREATE (:{n['_label']} {props_map(n)});\n")
        for e in edges:
            props = edge_props(e)
            rel = f"[:{e['_type']}" + (f" {props_map(props)}]" if props else "]")
            out.write(f'MATCH (a:{label_of[e["src"]]}), (b:{label_of[e["dst"]]}) '
                      f'WHERE a.id = "{e["src"]}" AND b.id = "{e["dst"]}" '
                      f"CREATE (a)-{rel}->(b);\n")
    return path


def summarise(nodes, edges, answer_key, echo) -> None:
    real = sum(1 for n in nodes if n["provenance"] == REAL)
    by_label = Counter(n["_label"] for n in nodes)
    echo(f"  {len(nodes):,} nodes ({real:,} real, {len(nodes) - real:,} synthetic), "
         f"{len(edges):,} edges")
    echo(f"  {by_label['Shipment']:,} shipments, {by_label['Invoice']:,} invoices, "
         f"{by_label['InvoiceLine']:,} invoice lines")
    errors = Counter(r["error_type"] for r in answer_key)
    total = sum(r["overcharge"] for r in answer_key)
    echo(f"  {len(answer_key):,} seeded errors, ${total:,.2f} overcharged: "
         + ", ".join(f"{k} {v}" for k, v in sorted(errors.items())))


@click.command()
@click.option("--url", default=None, help="Samyama URL. Omit for the embedded engine.")
@click.option("--graph", default=GRAPH, show_default=True, help="Graph (tenant) name.")
@click.option("--seed", type=int, default=gen.DEFAULT_SEED, show_default=True)
@click.option("--scale", type=float, default=1.0, show_default=True,
              help=f"Multiplier on {gen.SHIPMENTS_AT_SCALE_1:,} shipments.")
@click.option("--reset", is_flag=True, help="Delete everything in the graph first.")
@click.option("--dry-run", is_flag=True, help="Emit Cypher and check it. No engine.")
@click.option("--audit", is_flag=True, help="Run the audit rules after loading.")
def main(url, graph, seed, scale, reset, dry_run, audit):
    click.echo(f"[build] seed={seed} scale={scale}")
    try:
        nodes, edges, answer_key = build(seed, scale)
    except MissingData as exc:
        click.echo(f"  ! {exc}", err=True)
        sys.exit(1)
    summarise(nodes, edges, answer_key, click.echo)
    key_path = write_answer_key(answer_key)
    click.echo(f"  answer key -> {key_path.relative_to(ROOT)}")

    click.echo("[check] pre-load integrity")
    problems = check_integrity(nodes, edges)
    if problems:
        for p in problems[:20]:
            click.echo(f"  ! {p}", err=True)
        click.echo("  refusing to load a graph that is already known to be wrong", err=True)
        sys.exit(1)
    click.echo("  ok")

    if dry_run:
        out = write_cypher(nodes, edges)
        click.echo(f"[dry-run] wrote {out.relative_to(ROOT)} ({out.stat().st_size // 1024:,} KB)"
                   "; no engine used, nothing loaded")
        return

    click.echo("[connect] " + (url or "embedded engine"))
    try:
        client = connect(url)
    except Exception as exc:
        click.echo(f"  ! could not connect: {exc}", err=True)
        sys.exit(1)
    if reset:
        click.echo("[reset] deleting existing graph contents")
        reset_graph(client, graph)
    click.echo(f"[schema] {apply_schema(client, graph, click.echo)} statements applied")
    click.echo("[load]")
    started = time.time()
    load(client, nodes, edges, graph, click.echo)
    click.echo(f"  loaded in {time.time() - started:.1f}s")
    click.echo("[verify] counting the graph against what was sent")
    mismatches = verify(client, nodes, edges, graph)
    if mismatches:
        for m in mismatches:
            click.echo(f"  ! {m}", err=True)
        sys.exit(1)
    click.echo(f"  ok -- {len(nodes):,} nodes and {len(edges):,} edges accounted for")

    if audit:
        from audit import evaluate, runner
        click.echo("[audit]")
        runner.run_all(client, graph, log=click.echo)
        report = evaluate.evaluate(client, answer_key, graph)
        click.echo(evaluate.format_report(report))
    if not url:
        click.echo("  note: the embedded engine is in-process; this graph is gone when "
                   "the command exits. Use --url to keep one.")


if __name__ == "__main__":
    main()
