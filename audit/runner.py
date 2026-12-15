"""Run the audit rules against the graph and write the audit trail back into it.

Rules are plain Cypher files in audit/rules/, one rule per file, with a header:

    // id: R01-base-rate
    // name: Base rate differs from the contract
    // severity: high
    // version: 1
    // description: ...

`install_rules` stores each one in the graph as an `AuditRule` node, Cypher
included. `run_all` then reads the rules *from the graph* and runs them, so the
graph alone says what was checked and how. A rule can be changed by editing its
node; the file is the reviewed starting point.

Every rule returns the same columns: line_id, tracking_no, billed, expected,
term_id. For each row the runner writes one `AuditFinding` (deterministic id, so
a re-run never duplicates it) linked to the line, the rule and the contract term
it was checked against. Every execution of every rule, flagged rows or not,
writes one `AuditLogEntry`: that log is the audit trail.

The engine has no triggers, so "always on" means: run this after every load.

Usage:
    python -m audit.runner --url http://127.0.0.1:8080 --graph freight-audit
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path

import click

from etl.helpers import (
    DERIVED,
    RUNNER_SOURCE,
    create_edges,
    create_nodes,
    cypher_literal,
    edge,
    node,
)
from etl.pricing import money

RULES_DIR = Path(__file__).resolve().parent / "rules"
HEADER_KEYS = ("id", "name", "severity", "version", "description")
RESULT_COLUMNS = ["line_id", "tracking_no", "billed", "expected", "term_id"]


def parse_rule(text: str) -> dict:
    meta, body = {}, []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("//"):
            key, _, value = stripped[2:].partition(":")
            if key.strip() in HEADER_KEYS:
                meta[key.strip()] = value.strip()
        elif stripped:
            body.append(stripped)
    missing = [k for k in HEADER_KEYS if k not in meta]
    if missing:
        raise ValueError(f"rule header missing {missing}")
    meta["version"] = int(meta["version"])
    meta["cypher"] = " ".join(body)
    return meta


def load_rules(rules_dir: Path = RULES_DIR) -> list[dict]:
    rules = [parse_rule(p.read_text(encoding="utf-8")) for p in sorted(rules_dir.glob("*.cypher"))]
    ids = [r["id"] for r in rules]
    if len(ids) != len(set(ids)):
        raise ValueError(f"duplicate rule ids in {rules_dir}")
    return rules


def install_rules(client, graph: str, rules: list[dict] | None = None) -> int:
    """Create or update one AuditRule node per rule. Returns how many were written."""
    rules = rules if rules is not None else load_rules()
    for r in rules:
        props = {k: r[k] for k in ("name", "severity", "version", "description", "cypher")}
        sets = ", ".join(f"a.{k} = {cypher_literal(v)}" for k, v in props.items())
        client.query(
            f"MERGE (a:AuditRule {{id: {cypher_literal(r['id'])}}}) "
            f"ON CREATE SET a.provenance = {cypher_literal(DERIVED)}, "
            f"a.source = {cypher_literal(RUNNER_SOURCE)}, a.active = true "
            f"SET {sets}", graph)
    return len(rules)


def active_rules(client, graph: str) -> list[dict]:
    res = client.query(
        "MATCH (a:AuditRule) WHERE a.active = true "
        "RETURN a.id, a.version, a.cypher ORDER BY a.id", graph)
    return [{"id": i, "version": v, "cypher": c} for i, v, c in res.records]


def existing_findings(client, graph: str, rule_id: str) -> set[str]:
    res = client.query(
        f"MATCH (f:AuditFinding) WHERE f.rule_id = {cypher_literal(rule_id)} RETURN f.line_id",
        graph)
    return {row[0] for row in res.records}


def run_rule(client, graph: str, rule: dict, run_id: str) -> dict:
    started = time.perf_counter()
    res = client.query(rule["cypher"], graph)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    rows = [dict(zip(RESULT_COLUMNS, rec, strict=True)) for rec in res.records]

    seen = existing_findings(client, graph, rule["id"])
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    findings, edges, label_of = [], [], {}
    for row in rows:
        if row["line_id"] in seen:
            continue
        seen.add(row["line_id"])
        fid = f"finding:{rule['id']}:{row['line_id']}"
        findings.append(node(
            "AuditFinding", fid, DERIVED, RUNNER_SOURCE, rule_id=rule["id"],
            rule_version=rule["version"], line_id=row["line_id"], tracking_no=row["tracking_no"],
            billed=row["billed"], expected=row["expected"],
            overcharge=money(row["billed"] - row["expected"]), run_id=run_id,
            detected_at=now, status="open"))
        label_of.update({fid: "AuditFinding", row["line_id"]: "InvoiceLine",
                         rule["id"]: "AuditRule"})
        edges.append(edge("BY_RULE", fid, rule["id"], DERIVED))
        edges.append(edge("ON_LINE", fid, row["line_id"], DERIVED))
        if row["term_id"]:
            label_of[row["term_id"]] = "ContractTerm"
            edges.append(edge("AGAINST_TERM", fid, row["term_id"], DERIVED))
    if findings:
        create_nodes(client, graph, "AuditFinding", findings)
        create_edges(client, graph, edges, label_of)

    log_id = f"log:{run_id}:{rule['id']}"
    create_nodes(client, graph, "AuditLogEntry", [node(
        "AuditLogEntry", log_id, DERIVED, RUNNER_SOURCE, run_id=run_id, rule_id=rule["id"],
        rule_version=rule["version"], ran_at=now, duration_ms=elapsed_ms,
        rows_flagged=len(rows), new_findings=len(findings))])
    create_edges(client, graph, [edge("RAN", log_id, rule["id"], DERIVED)],
                 {log_id: "AuditLogEntry", rule["id"]: "AuditRule"})
    return {"rule_id": rule["id"], "flagged": len(rows), "new": len(findings),
            "ms": elapsed_ms}


def mark_lines(client, graph: str) -> dict:
    """Set every line's status: flagged, approved, or credit."""
    client.query(
        "MATCH (l:InvoiceLine) SET l.status = CASE "
        "WHEN l.kind = 'CREDIT' THEN 'credit' "
        "WHEN EXISTS { MATCH (l)<-[:ON_LINE]-(:AuditFinding) } THEN 'flagged' "
        "ELSE 'approved' END", graph)
    res = client.query("MATCH (l:InvoiceLine) RETURN l.status, count(l) ORDER BY l.status", graph)
    return {status: n for status, n in res.records}


def run_all(client, graph: str, log=None, rules: list[dict] | None = None) -> dict:
    say = log or (lambda _msg: None)
    install_rules(client, graph, rules)
    run_id = datetime.now(timezone.utc).strftime("run-%Y%m%dT%H%M%S%fZ")
    results = []
    for rule in active_rules(client, graph):
        r = run_rule(client, graph, rule, run_id)
        results.append(r)
        say(f"  {r['rule_id']:34} {r['flagged']:5} flagged {r['new']:5} new  {r['ms']:8.1f} ms")
    statuses = mark_lines(client, graph)
    say("  lines: " + ", ".join(f"{k} {v:,}" for k, v in statuses.items()))
    return {"run_id": run_id, "rules": results, "lines": statuses}


@click.command()
@click.option("--url", required=True, help="Samyama server holding a loaded graph.")
@click.option("--graph", default="default", show_default=True)
def main(url, graph):
    from etl.loader import connect
    click.echo(f"[audit] {url} graph={graph}")
    run_all(connect(url), graph, log=click.echo)


if __name__ == "__main__":
    main()
