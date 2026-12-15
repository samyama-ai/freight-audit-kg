"""Narrated terminal demo: the freight audit knowledge graph on Samyama.

    python -m demo.demo                  # paced for recording and watching
    python -m demo.demo --no-pause       # same run with no pacing, for a log or a test
    python -m demo.demo --write-cypher   # write the demo's queries to demo/queries.cypher

Ten scenes, in the order an audit actually runs: what is in the graph and how much of it is
real, the ten rules and what each flagged, the invoice lines by audit status, which carrier to
start with, one flagged line followed to the contract clause that disprices it, guaranteed
deliveries that were late and never credited, the action plan and dispute files, a repeat audit
that must not duplicate findings, how graphrag-rs reads the same contracts as PDFs, and what
this does not yet establish.

Every number is read from the graph at run time, so the demo cannot claim something the graph
no longer contains. Each query is printed before it runs and its answer appears underneath,
which is also what the recording shows: the question first, then the answer.

The graph is built in process (about 30 seconds) from the three public sources in data/raw, so
no server and no LLM are needed. The carriers, shippers, contracts and invoices are generated:
the dollar amounts demonstrate the audit and are not customer savings.
"""
from __future__ import annotations

import json
import os
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import click
from rich.console import Console
from rich.markup import escape
from rich.padding import Padding
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table

from audit import evaluate, report, runner
from etl import loader
from etl.generate import DEFAULT_SEED

OUT = Path(__file__).resolve().parent.parent / "reports" / "demo"
CYPHER_PATH = Path(__file__).resolve().parent / "queries.cypher"
BENCHMARK = loader.ROOT / "benchmarks" / f"contract-extraction-seed{DEFAULT_SEED}.json"

# One entry per scene, in the order they are shown. `cypher` is the query the scene runs and
# prints; a scene without one shows generated files or a checked-in measurement instead.
SCENES = {
    "data": {
        "q": "What is in this graph, and how much of it is real?",
        "lead": "Every node carries its provenance, so measured data is never mistaken\n"
                "for generated data.",
        "rows": 3,
        "cypher": "MATCH (n)\n"
                  "RETURN n.provenance AS provenance, count(n) AS nodes\n"
                  "ORDER BY nodes DESC",
    },
    "rules": {
        "q": "What did the ten audit rules find?",
        "lead": "The rules are Cypher, held in the graph as AuditRule nodes.",
        "rows": 10,
        "cypher": "MATCH (a:AuditRule)<-[:BY_RULE]-(f:AuditFinding)\n"
                  "RETURN a.id AS rule, count(f) AS findings,\n"
                  "       round(sum(f.overcharge) * 100) / 100.0 AS recoverable\n"
                  "ORDER BY recoverable DESC",
    },
    "status": {
        "q": "How does that land across the quarter's invoice lines?",
        "lead": "Each line is approved, flagged or a credit the carrier already issued.",
        "rows": 3,
        "cypher": "MATCH (:Invoice)-[:HAS_LINE]->(l:InvoiceLine)\n"
                  "RETURN l.status AS status, count(l) AS lines,\n"
                  "       round(sum(l.amount) * 100) / 100.0 AS amount\n"
                  "ORDER BY lines DESC",
    },
    "carrier": {
        "q": "Which carrier should the audit team start with?",
        "lead": "Open findings grouped by the carrier that issued the invoice.",
        "rows": 3,
        "cypher": "MATCH (c:Carrier)<-[:ISSUED_BY]-(:Invoice)-[:HAS_LINE]->(:InvoiceLine)\n"
                  "            <-[:ON_LINE]-(f:AuditFinding)\n"
                  "RETURN c.name AS carrier, count(f) AS claims,\n"
                  "       round(sum(f.overcharge) * 100) / 100.0 AS recoverable\n"
                  "ORDER BY recoverable DESC",
    },
    "zone": {
        "q": "Why was this line flagged, and what proves it?",
        "lead": "One hop from the finding to the shipment it bills, one more to the\n"
                "contract clause it was checked against.",
        "rows": 1,
        "cypher": "MATCH (f:AuditFinding {rule_id: 'R03-zone'})-[:ON_LINE]->(l:InvoiceLine)\n"
                  "            -[:FOR_SHIPMENT]->(s:Shipment)\n"
                  "MATCH (f)-[:AGAINST_TERM]->(t:ContractTerm)\n"
                  "MATCH (l)<-[:HAS_LINE]-(:Invoice)-[:ISSUED_BY]->(c:Carrier)\n"
                  "RETURN s.tracking_no AS tracking, c.name AS carrier,\n"
                  "       s.origin_zip3 AS from_zip3, s.dest_zip3 AS to_zip3,\n"
                  "       s.zone AS true_zone, l.billed_zone AS billed_zone,\n"
                  "       f.billed AS billed, f.expected AS contract,\n"
                  "       f.overcharge AS recoverable, t.clause AS clause, t.page AS page,\n"
                  "       t.text AS clause_text\n"
                  "ORDER BY recoverable DESC LIMIT 1",
        # One row of twelve columns: readable down the page, not across it.
        "down": True,
        "hide": ("clause_text",),
    },
    "refunds": {
        "q": "Which guaranteed deliveries were late and never credited?",
        "lead": "The tracking scan says when it arrived; the contract says what a late\n"
                "guaranteed shipment is worth.",
        "rows": 5,
        "cypher": "MATCH (f:AuditFinding {rule_id: 'R10-late-delivery-refund'})\n"
                  "            -[:ON_LINE]->(:InvoiceLine)-[:FOR_SHIPMENT]->(s:Shipment)\n"
                  "MATCH (s)-[:HAS_EVENT]->(e:TrackingEvent {status: 'DELIVERED'})\n"
                  "RETURN s.tracking_no AS tracking, s.service AS service,\n"
                  "       s.committed_date AS committed, e.date AS delivered,\n"
                  "       f.overcharge AS owed\n"
                  "ORDER BY owed DESC LIMIT 5",
    },
    "plan": {
        "q": "What does the team actually send to the carrier?",
        "lead": "One action plan per shipper, and a dispute CSV per carrier carrying the\n"
                "clause and page behind every claim.",
        "cypher": None,
    },
    "rerun": {
        "q": "Can the audit run again safely, every day?",
        "lead": "Findings must stay unique; every run must leave its own log entry.",
        "rows": 4,
        "cypher": "MATCH (e:AuditLogEntry)-[:RAN]->(a:AuditRule)\n"
                  "RETURN a.id AS rule, count(e) AS runs, sum(e.rows_flagged) AS flagged,\n"
                  "       sum(e.new_findings) AS new_findings\n"
                  "ORDER BY rule LIMIT 4",
    },
    "extract": {
        "q": "The contracts arrive as PDFs. Can we read them the same way?",
        "lead": "graphrag-rs reads the six contract PDFs against a YAML schema, and the run\n"
                "is scored against what the contracts say.",
        "cypher": None,
    },
    "limits": {
        "q": "What does this establish, and what does it not?",
        "lead": "The audit above ran live; the extraction is a saved measurement.",
        "cypher": None,
    },
}
ORDER = list(SCENES)

SCHEMA_SNIPPET = """entities:
  Discount:
    properties:
      clause:       {type: string, required: true}
      service:      {type: string, required: true}
      discount_pct: {type: number, required: true}
relationships:
  DISCOUNT_IN:
    from: Discount
    to: Agreement"""


def cell(value, column: str = "") -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:,.2f}"
    if isinstance(value, int):
        return str(value) if column.endswith(("zone", "page", "runs")) else f"{value:,}"
    text = str(value)
    return text if len(text) <= 46 else text[:43] + "..."


def money(value) -> str:
    return f"${value:,.2f}"


class Narrator:
    """Prints each scene as question, then query, then answer, in one unbroken transcript.

    Nothing is ever cleared: the question and its query stay on screen while the answer
    appears underneath, so a reader of the recording sees what was asked and what came back.
    """

    def __init__(self, console: Console, client, graph: str, paced: bool):
        self.console = console
        self.client = client
        self.graph = graph
        self.paced = paced
        self.step = 0

    def pause(self, seconds: float) -> None:
        """DEMO_PACE scales every pause, so the recording's cadence needs no edit."""
        if self.paced:
            time.sleep(seconds * float(os.environ.get("DEMO_PACE", "1.0")))

    def ask(self, key: str) -> dict:
        scene = SCENES[key]
        self.step = ORDER.index(key) + 1
        self.console.print()
        self.console.rule(f"[bold cyan]{self.step} of {len(ORDER)}  ·  {scene['q']}")
        self.console.print(Padding(f"[italic dim]{scene['lead']}[/]", (0, 0, 0, 2)))
        self.console.print()
        return scene

    def run(self, key: str):
        """Print the query, hold so it can be read, then run it and show the answer."""
        scene = SCENES[key]
        cypher = scene["cypher"]
        first, *rest = cypher.splitlines()
        self.console.print(f"  [dim]cypher>[/] [yellow]{first}[/]", markup=True, highlight=False)
        for line in rest:
            self.console.print(f"  [dim]        [/][yellow]{line}[/]", markup=True,
                               highlight=False)
        self.pause(2.0)

        began = time.perf_counter()
        result = self.client.query(cypher, self.graph)
        took = 1000 * (time.perf_counter() - began)

        self.console.print()
        shown = scene.get("rows", 6)
        if result.records and scene.get("down"):
            hide = scene.get("hide", ())
            table = Table(show_edge=False, pad_edge=False, box=None, header_style="bold magenta")
            table.add_column("field", style="bold magenta")
            table.add_column("value")
            for column, value in zip(result.columns, result.records[0], strict=True):
                if column not in hide:
                    table.add_row(str(column), cell(value, str(column)))
            self.console.print(table)
        elif result.records:
            table = Table(show_edge=False, pad_edge=False, box=None, header_style="bold magenta")
            for column, sample in zip(result.columns, result.records[0], strict=True):
                numeric = isinstance(sample, (int, float)) and not isinstance(sample, bool)
                table.add_column(str(column), justify="right" if numeric else "left")
            for row in result.records[:shown]:
                table.add_row(*(cell(v, c) for v, c in zip(row, result.columns, strict=True)))
            self.console.print(table)
        more = len(result.records) - shown
        note = f", showing {shown}" if more > 0 else ""
        self.console.print(f"  [green]->[/] {len(result.records):,} row(s){note} in "
                           f"[bold]{took:.1f} ms[/]")
        self.pause(3.0)
        return result

    def say(self, renderable, pause: float = 3.0) -> None:
        """An answer that is not a query result: generated files, or a saved measurement."""
        # Padding so a wrapped line keeps the indent the rest of the scene has.
        if isinstance(renderable, str):
            renderable = Padding("\n".join(line.strip() for line in
                                           renderable.strip().splitlines()), (0, 0, 0, 2))
        self.console.print(renderable)
        self.pause(pause)


def write_cypher(path: Path = CYPHER_PATH) -> Path:
    """The demo's queries, in the order it runs them, ready to paste into a query console."""
    lines = ["// The queries of the freight audit demo, in the order it runs them.",
             "// Written by `python -m demo.demo --write-cypher`; edit demo/demo.py instead.",
             "// They need an audited graph: python -m audit.runner --url <server>.", ""]
    for step, key in enumerate(ORDER, start=1):
        scene = SCENES[key]
        if not scene["cypher"]:
            continue
        lines += [f"// {step}. {scene['q']}", scene["cypher"] + ";", ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


@click.command()
@click.option("--scale", default=1.0, type=click.FloatRange(min=0, min_open=True),
              show_default=True, help="Fraction of the 4,000-shipment quarter to generate.")
@click.option("--no-pause", is_flag=True, help="Print every scene immediately, for validation.")
@click.option("--out-dir", default=OUT, type=click.Path(path_type=Path), show_default=True)
@click.option("--write-cypher", "cypher_only", is_flag=True,
              help="Write demo/queries.cypher and exit.")
def main(scale, no_pause, out_dir, cypher_only):
    if cypher_only:
        click.echo(f"wrote {write_cypher()}")
        return

    console = Console(width=100, highlight=False)
    paced = not no_pause

    console.print(Panel.fit(
        "[bold]Samyama · Freight Audit Knowledge Graph[/]\n"
        "Every parcel invoice line checked against the contract that should price it,\n"
        "the shipment it bills, and what the tracking says actually happened.\n"
        "[dim]Census ZIP3 geography and EIA fuel prices are real. Carriers, shippers,\n"
        "contracts and invoices are generated, and so is every dollar amount.[/]",
        border_style="cyan"))
    if paced:
        time.sleep(1.4 * float(os.environ.get("DEMO_PACE", "1.0")))

    console.print()
    console.rule("[bold cyan]Building the graph in process")
    console.print(Padding("[dim]generating a quarter of shipping, loading it, checking every\n"
                          "node and edge, then running the ten rules ...[/]", (0, 0, 0, 2)))
    client, nodes, edges, answer_key = loader.load_embedded(scale=scale)
    run = runner.run_all(client, loader.GRAPH, log=lambda *_: None)
    labels = Counter(n["_label"] for n in nodes)
    evaluation = evaluate.evaluate(client, answer_key)
    total = evaluation["total"]
    if total["fp"] or total["fn"] or any(
            r["amount_mismatches"] for r in evaluation["rules"].values()):
        raise click.ClickException("The demo audit did not match its seeded answer key.")
    console.print(Padding(f"[green]loaded[/] [bold]{len(nodes):,}[/] nodes · "
                          f"[bold]{len(edges):,}[/] edges · {labels['Shipment']:,} shipments · "
                          f"{labels['InvoiceLine']:,} invoice lines", (0, 0, 0, 2)))
    console.print(Padding(f"[green]audited[/] every line against {labels['ContractTerm']} "
                          f"contract terms; the generator seeded "
                          f"{total['tp'] + total['fn']} errors\nand the rules found "
                          f"[bold]{total['tp']}[/], with {total['fp']} false positives",
                          (0, 0, 0, 2)))

    n = Narrator(console, client, loader.GRAPH, paced)

    n.ask("data")
    n.run("data")
    n.say("  [dim]Real: 896 ZIP3 areas and 62 weeks of diesel and jet fuel prices. Derived: "
          "what\n  the audit itself wrote. Everything else is generated.[/]", 2.4)

    n.ask("rules")
    n.run("rules")

    n.ask("status")
    n.run("status")
    n.say(f"  [dim]{money(total['found_overcharge'])} recoverable in this generated quarter, "
          f"from {total['tp']} findings.[/]", 2.4)

    n.ask("carrier")
    n.run("carrier")

    n.ask("zone")
    result = n.run("zone")
    if not result.records:
        raise click.ClickException("no zone finding at this scale; run at --scale 1.0")
    claim = dict(zip(result.columns, result.records[0], strict=True))
    # The clause cited is the one the rule priced against: the service discount applied to
    # the published rate. Spell that out, or citing a discount clause for a zone error reads
    # like the wrong evidence.
    clause_text = escape(str(claim["clause_text"]))      # graph text, not markup
    n.say(Panel(f"Billed at zone [bold]{claim['billed_zone']}[/] — but {claim['from_zip3']} to "
                f"{claim['to_zip3']} is zone [bold]{claim['true_zone']}[/].\n"
                f"The rule reprices it from the carrier's published rate for the true zone, "
                f"under\nclause [bold]{claim['clause']}, page {claim['page']}[/] of this "
                f"contract:\n\n"
                f"    [italic]{clause_text}[/]\n\n"
                f"That is {money(claim['contract'])}, not {money(claim['billed'])}: "
                f"[bold]{money(claim['recoverable'])}[/] recoverable on this one line, with the "
                f"clause and page to quote.",
                title="the evidence behind the claim", border_style="blue"), 5.5)

    n.ask("refunds")
    refunds = n.run("refunds")
    # The query shows the five largest; the quarter's total is its own count, not their sum.
    all_refunds, owed = client.query(
        "MATCH (f:AuditFinding {rule_id: 'R10-late-delivery-refund'}) "
        "RETURN count(f), round(sum(f.overcharge) * 100) / 100.0", loader.GRAPH).records[0]
    n.say(f"  [dim]{len(refunds.records)} largest of {all_refunds} unclaimed guarantee refunds "
          f"in the quarter, {money(owed)} owed in all. Nobody filed them.[/]", 2.4)

    n.ask("plan")
    files = report.build_reports(client, loader.GRAPH, out_dir)
    plans = Table(show_edge=False, pad_edge=False, box=None, header_style="bold magenta")
    for column in ("shipper", "claims", "recoverable", "dispute files"):
        plans.add_column(column, justify="right" if column != "shipper" else "left")
    for shipper_id, name in report.shippers(client, loader.GRAPH):
        claims = report.claims(client, loader.GRAPH, shipper_id)
        carriers = {row["carrier"] for row in claims}
        plans.add_row(name, f"{len(claims):,}",
                      money(sum(row["overcharge"] for row in claims)), str(len(carriers)))
    n.say(plans, 1.0)
    n.say(f"  [green]->[/] wrote {len(files)} files to [bold]{out_dir}[/]\n"
          "  [dim]action-plan-<shipper>.md: recoverable now, carrier contract issues, shipper "
          "process issues\n  claims-<shipper>-<carrier>.csv: invoice, tracking, billed, "
          "expected, clause, page[/]", 4.0)

    n.ask("rerun")
    before = len(evaluate.findings(client, loader.GRAPH))
    second = runner.run_all(client, loader.GRAPH, log=lambda *_: None)
    after = len(evaluate.findings(client, loader.GRAPH))
    added = sum(row["new"] for row in second["rules"])
    log_entries = loader.scalar(client, "MATCH (e:AuditLogEntry) RETURN count(e)")
    if before != after or added or log_entries != 2 * len(evaluation["rules"]):
        raise click.ClickException("Audit rerun did not preserve findings and execution logs.")
    n.run("rerun")
    n.say(f"  [green]->[/] {before} findings before, {after} after, [bold]{added}[/] "
          f"duplicates; {log_entries} log entries across the two runs.\n"
          "  [dim]The engine has no triggers, so 'always on' means running the rules after "
          "every load.[/]", 3.0)

    n.ask("extract")
    n.say(Syntax(SCHEMA_SNIPPET, "yaml", theme="ansi_dark", word_wrap=True), 2.2)
    n.say(Syntax("graphrag-rs --provider claude-cli --model claude-haiku-4-5 \\\n"
                 "  --data-dir <fresh-run-dir> ingest data/generated/contracts \\\n"
                 "  --schema extraction/freight-contract.yaml", "bash",
                 theme="ansi_dark", word_wrap=True), 2.4)
    benchmark = json.loads(BENCHMARK.read_text())
    measured = Table(show_edge=False, pad_edge=False, box=None, header_style="bold magenta")
    measured.add_column("what was checked")
    measured.add_column("measured", justify="right")
    for label, value in (
            ("agreements and clauses found", f"{benchmark['entities']['found']} / "
                                             f"{benchmark['entities']['expected']}"),
            ("values correct (rates, fees, fuel tables, dates)",
             f"{benchmark['values']['correct']} / {benchmark['values']['checked']}"),
            ("cited on the page the clause is on",
             f"{benchmark['pages']['correct']} / {benchmark['pages']['checked']}"),
            ("clause linked to its agreement",
             f"{benchmark['links']['found']} / {benchmark['links']['expected']}")):
        measured.add_row(label, value)
    n.say(measured, 1.0)
    n.say(f"  [dim]{benchmark['documents']} synthetic text-layer PDFs, graphrag-rs "
          f"{benchmark.get('graphrag_rs_commit') or benchmark['graphrag_rs']}, "
          f"{benchmark['model']}. Saved run, not called here.[/]", 4.0)

    n.ask("limits")
    verdict = Table(show_edge=False, pad_edge=False, box=None, header_style="bold magenta")
    verdict.add_column("capability")
    verdict.add_column("status")
    for label, state in (
            ("ten rules, evidence-backed claims, dispute files, repeat runs",
             "[green]ran live just now[/]"),
            ("reading contract values out of a PDF",
             f"[green]{benchmark['values']['correct']} / "
             f"{benchmark['values']['checked']} on six synthetic PDFs[/]"),
            ("citing the page, and linking a clause to its agreement",
             "[yellow]open: graphrag-rs #38, #39[/]"),
            ("extracted PDF terms driving this audit",
             "[yellow]not yet: this run used the structured terms[/]"),
            ("real carrier invoices, and LTL freight bills", "[yellow]untested; issue #8[/]")):
        verdict.add_row(label, state)
    n.say(verdict, 1.0)
    n.say(Panel.fit(
        "[bold green]PDF or structured contract -> invoice line -> finding -> clause and page "
        "-> dispute file.[/]\n"
        f"[dim]{total['tp']} of {total['tp'] + total['fn']} seeded errors found, "
        f"{total['fp']} false positives, every amount exact to the cent.\nThat shows the rules "
        "re-derive the contract arithmetic. It says nothing about real invoices,\nwhere scans "
        "are missing, bills are re-issued and contracts are amended.[/]",
        border_style="green"), 1.0)

    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {"recorded_at": datetime.now(timezone.utc).isoformat(), "seed": DEFAULT_SEED,
               "scale": scale, "source_nodes": len(nodes), "source_edges": len(edges),
               "shipments": labels["Shipment"], "lines": run["lines"],
               "evaluation": evaluation, "example_claim": claim,
               "rerun": {"before": before, "after": after, "new": added,
                         "log_entries": log_entries},
               "report_files": [str(path.relative_to(out_dir)) for path in files]}
    (out_dir / "demo-run.json").write_text(json.dumps(summary, indent=2) + "\n")
    console.print(f"  [dim]run summary: {out_dir / 'demo-run.json'}[/]")
    # The finished transcript is held by agg's --last-frame-duration, not by sleeping here.
    n.pause(1.0)


if __name__ == "__main__":
    main()
