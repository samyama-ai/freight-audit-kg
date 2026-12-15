"""The action plan: what an audit found for one shipper, in three parts.

1. **Recoverable now.** Every open finding is a claim: the line, the amount
   billed, the amount the contract supports, and the clause and page that say
   so. Written as a dispute file per carrier (CSV) and summarised in the report.
2. **Contract issues.** Findings that point at how the carrier bills the
   contract rather than at one shipment: discounts not applied, charges the
   contract does not provide for, fuel billed above the table. These go to the
   carrier's account manager or into the next negotiation.
3. **Process issues.** Findings the shipper can prevent: residential surcharges
   on commercial addresses, weights and dimensions the carrier disputes,
   guaranteed deliveries nobody claimed, duplicates paid twice.

Every number comes from the graph after `audit.runner` has run.

Usage:
    python -m audit.report                       # build, load, audit, report (embedded)
    python -m audit.report --url http://127.0.0.1:8080 --graph freight-audit
"""
from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path

import click

from etl.helpers import cypher_literal

ROOT = Path(__file__).resolve().parent.parent
REPORTS_DIR = ROOT / "reports"

# Rule -> (part, what to do about it). Every rule is also a claim in part 1.
ACTIONS = {
    "R01-base-rate": ("contract", "Ask the carrier to confirm the rate card and effective date "
                                  "loaded for this account."),
    "R02-missed-discount": ("contract", "Ask the carrier to confirm the discount is loaded against "
                                        "every account number and service."),
    "R03-zone": ("contract", "Ask for the zone chart used and the origin it was applied "
                             "from."),
    "R04-weight": ("process", "Capture weight and dimensions at packing so carrier "
                              "adjustments can be disputed with evidence."),
    "R05-accessorial-not-in-contract": ("contract", "Have the carrier remove them from the "
                                                    "account, and name them as excluded at "
                                                    "renewal."),
    "R06-accessorial-price": ("contract", "Ask the carrier to load the contract accessorial "
                                          "table."),
    "R07-accessorial-without-cause": ("process", "Keep address type and signature requests on "
                                                 "the order and pass them to the label, so a "
                                                 "residential or signature fee can be checked "
                                                 "against it."),
    "R08-duplicate-billing": ("process", "Block payment of a tracking number already "
                                         "paid."),
    "R09-fuel-surcharge": ("contract", "Ask which fuel index week and table the carrier "
                                       "applies."),
    "R10-late-delivery-refund": ("process", "Claim them within the carrier's window; the "
                                            "tracking scans are the evidence."),
}

CLAIM_FIELDS = ["carrier", "invoice_no", "invoice_date", "tracking_no", "line_id", "rule_id",
                "rule", "billed", "expected", "overcharge", "clause", "page"]


def shippers(client, graph: str) -> list[tuple[str, str]]:
    res = client.query("MATCH (s:Shipper) RETURN s.id, s.name ORDER BY s.id", graph)
    return [(i, n) for i, n in res.records]


def line_summary(client, graph: str, shipper_id: str) -> dict:
    res = client.query(
        f"MATCH (:Shipper {{id: {cypher_literal(shipper_id)}}})<-[:BILLED_TO]-(:Invoice)"
        f"-[:HAS_LINE]->(l:InvoiceLine) "
        f"RETURN l.status, count(l), sum(l.amount)", graph)
    out = {"lines": 0, "billed": 0.0}
    for status, n, amount in res.records:
        out[status or "unaudited"] = {"lines": n, "amount": round(amount, 2)}
        out["lines"] += n
        out["billed"] += amount
    out["billed"] = round(out["billed"], 2)
    return out


def claims(client, graph: str, shipper_id: str) -> list[dict]:
    res = client.query(
        f"MATCH (:Shipper {{id: {cypher_literal(shipper_id)}}})<-[:BILLED_TO]-(i:Invoice)"
        f"-[:HAS_LINE]->(l:InvoiceLine)<-[:ON_LINE]-(f:AuditFinding)-[:BY_RULE]->(a:AuditRule) "
        f"MATCH (i)-[:ISSUED_BY]->(c:Carrier) "
        f"WHERE f.status = 'open' "
        f"OPTIONAL MATCH (f)-[:AGAINST_TERM]->(t:ContractTerm) "
        f"RETURN c.name, i.invoice_no, i.invoice_date, l.tracking_no, l.id, a.id, a.name, "
        f"f.billed, f.expected, f.overcharge, t.clause, t.page "
        f"ORDER BY c.name, i.invoice_date, l.id", graph)
    return [dict(zip(CLAIM_FIELDS, rec, strict=True)) for rec in res.records]


def write_claims(rows: list[dict], shipper_key: str, out_dir: Path) -> list[Path]:
    """One dispute file per carrier."""
    by_carrier = defaultdict(list)
    for r in rows:
        by_carrier[r["carrier"]].append(r)
    paths = []
    for carrier, items in sorted(by_carrier.items()):
        slug = carrier.lower().replace(" ", "-")
        path = out_dir / f"claims-{shipper_key}-{slug}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=CLAIM_FIELDS)
            w.writeheader()
            w.writerows(items)
        paths.append(path)
    return paths


def _money(x: float) -> str:
    return f"${x:,.2f}"


def render(shipper_name: str, summary: dict, rows: list[dict], claim_files: list[Path]) -> str:
    total = round(sum(r["overcharge"] for r in rows), 2)
    flagged = summary.get("flagged", {}).get("lines", 0)
    pct = 100 * total / summary["billed"] if summary["billed"] else 0.0
    out = [f"# Action plan: {shipper_name}", ""]
    out += [
        "Generated from the freight-audit-kg graph after an audit run. The carriers, "
        "contracts and invoices in this repository are synthetic; see DATASET_CARD.md.", "",
        "## Summary", "",
        "| | |", "|---|---:|",
        f"| Invoice lines audited | {summary['lines']:,} |",
        f"| Lines approved | {summary.get('approved', {}).get('lines', 0):,} |",
        f"| Lines flagged | {flagged:,} |",
        f"| Credits already received | {summary.get('credit', {}).get('lines', 0):,} |",
        f"| Billed (net of credits) | {_money(summary['billed'])} |",
        f"| **Recoverable** | **{_money(total)}** ({pct:.1f}% of billed) |", "",
    ]

    by_carrier = defaultdict(lambda: defaultdict(lambda: [0, 0.0]))
    rule_name = {}
    for r in rows:
        cell = by_carrier[r["carrier"]][r["rule_id"]]
        cell[0] += 1
        cell[1] += r["overcharge"]
        rule_name[r["rule_id"]] = r["rule"]

    out += ["## 1. Recoverable now", "",
            "Every finding below is a claim with its evidence: the line, the amount the "
            "contract supports, and the clause and page. Dispute files, one per carrier, "
            "next to this report:", ""]
    out += [f"- `{p.name}`" for p in claim_files] + [""]
    out += ["| Carrier | Claims | Recoverable |", "|---|---:|---:|"]
    for carrier, rules in sorted(by_carrier.items(),
                                 key=lambda kv: -sum(v[1] for v in kv[1].values())):
        out.append(f"| {carrier} | {sum(v[0] for v in rules.values()):,} | "
                   f"{_money(sum(v[1] for v in rules.values()))} |")
    out.append("")
    out += ["Largest five:", "",
            "| Carrier | Tracking | Rule | Billed | Contract supports | Recoverable | Clause |",
            "|---|---|---|---:|---:|---:|---|"]
    for r in sorted(rows, key=lambda r: -r["overcharge"])[:5]:
        clause = f"{r['clause']} (p. {r['page']})" if r["clause"] else "none in contract"
        out.append(f"| {r['carrier']} | {r['tracking_no']} | {r['rule']} | {_money(r['billed'])}"
                   f" | {_money(r['expected'])} | {_money(r['overcharge'])} | {clause} |")
    out.append("")

    for part, heading in (("contract", "## 2. Contract issues"),
                          ("process", "## 3. Process issues")):
        out += [heading, ""]
        items = []
        for rule_id, (p, action) in ACTIONS.items():
            if p != part:
                continue
            per_carrier = [(c, rules[rule_id]) for c, rules in by_carrier.items()
                           if rule_id in rules]
            if not per_carrier:
                continue
            n = sum(v[0] for _, v in per_carrier)
            amount = sum(v[1] for _, v in per_carrier)
            where = ", ".join(f"{c} {v[0]}" for c, v in sorted(per_carrier, key=lambda x: -x[1][0]))
            items.append((amount, f"- **{rule_name[rule_id]}**: {n:,} lines, {_money(amount)} "
                                  f"({where}). {action}"))
        if items:
            out += [text for _, text in sorted(items, reverse=True)]
        else:
            out.append("Nothing found.")
        out.append("")
    return "\n".join(out)


def build_reports(client, graph: str, out_dir: Path = REPORTS_DIR, log=None) -> list[Path]:
    say = log or (lambda _msg: None)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for shipper_id, name in shippers(client, graph):
        key = shipper_id.split(":", 1)[1]
        rows = claims(client, graph, shipper_id)
        files = write_claims(rows, key, out_dir)
        path = out_dir / f"action-plan-{key}.md"
        path.write_text(render(name, line_summary(client, graph, shipper_id), rows, files) + "\n")
        written += [path, *files]
        say(f"  {name:28} {len(rows):4} claims  "
            f"{_money(sum(r['overcharge'] for r in rows)):>11}  -> {path}")
    return written


@click.command()
@click.option("--url", default=None, help="Samyama server with an audited graph. "
                                          "Omit to build, load and audit in-process.")
@click.option("--graph", default="default", show_default=True)
@click.option("--scale", type=float, default=1.0, show_default=True,
              help="Embedded only: dataset scale.")
def main(url, graph, scale):
    from etl.loader import connect, load_embedded

    if url:
        client = connect(url)
    else:
        from audit import runner
        click.echo(f"[load] embedded, scale={scale}")
        client, *_ = load_embedded(scale=scale)
        graph = "default"
        click.echo("[audit]")
        runner.run_all(client, graph)
    click.echo("[report]")
    build_reports(client, graph, log=click.echo)


if __name__ == "__main__":
    main()
