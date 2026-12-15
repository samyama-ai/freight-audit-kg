"""Score the audit rules against the answer key.

A finding is a true positive when its (rule, line) pair is in the answer key.
Anything the rules flag that the generator did not seed is a false positive,
including a right line caught by the wrong rule; anything seeded and not
flagged by its rule is a false negative. Overcharge is compared on true
positives only: did the rule put the right dollar figure on the line it caught.

Usage:
    python -m audit.evaluate                    # build, load, audit and score in-process
    python -m audit.evaluate --scale 0.25 --seed 7
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import click

from etl.generate import DEFAULT_SEED, RULE_FOR

ROOT = Path(__file__).resolve().parent.parent
BENCH_DIR = ROOT / "benchmarks"
RULE_IDS = sorted(set(RULE_FOR.values()))


def findings(client, graph: str) -> list[dict]:
    res = client.query(
        "MATCH (f:AuditFinding) RETURN f.rule_id, f.line_id, f.overcharge", graph)
    return [{"rule_id": r, "line_id": ln, "overcharge": o} for r, ln, o in res.records]


def evaluate(client, answer_key: list[dict], graph: str = "default") -> dict:
    found = findings(client, graph)
    seeded = {(r["rule_id"], r["line_id"]): r for r in answer_key}
    got = {(f["rule_id"], f["line_id"]): f for f in found}
    per_rule = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0, "seeded_overcharge": 0.0,
                                    "found_overcharge": 0.0, "amount_mismatches": 0})
    for key, f in got.items():
        row = per_rule[key[0]]
        if key in seeded:
            row["tp"] += 1
            row["found_overcharge"] += f["overcharge"]
            # To the cent: a rule whose expected amount rounds differently from
            # the contract is a rule bug, not noise.
            if abs(f["overcharge"] - seeded[key]["overcharge"]) > 0.005:
                row["amount_mismatches"] += 1
        else:
            row["fp"] += 1
    for key, s in seeded.items():
        row = per_rule[key[0]]
        row["seeded_overcharge"] += s["overcharge"]
        if key not in got:
            row["fn"] += 1
    out = {}
    for rule_id in RULE_IDS + sorted(set(per_rule) - set(RULE_IDS)):
        r = per_rule[rule_id]
        flagged, seeded_n = r["tp"] + r["fp"], r["tp"] + r["fn"]
        out[rule_id] = {
            **r,
            "precision": round(r["tp"] / flagged, 4) if flagged else None,
            "recall": round(r["tp"] / seeded_n, 4) if seeded_n else None,
            "seeded_overcharge": round(r["seeded_overcharge"], 2),
            "found_overcharge": round(r["found_overcharge"], 2),
        }
    tp = sum(r["tp"] for r in out.values())
    fp = sum(r["fp"] for r in out.values())
    fn = sum(r["fn"] for r in out.values())
    return {
        "rules": out,
        "total": {
            "tp": tp, "fp": fp, "fn": fn,
            "precision": round(tp / (tp + fp), 4) if tp + fp else None,
            "recall": round(tp / (tp + fn), 4) if tp + fn else None,
            "seeded_overcharge": round(sum(r["seeded_overcharge"] for r in out.values()), 2),
            "found_overcharge": round(sum(r["found_overcharge"] for r in out.values()), 2),
        },
    }


def _pct(x) -> str:
    return "  n/a" if x is None else f"{100 * x:5.1f}%"


def format_report(report: dict) -> str:
    lines = [f"  {'rule':34} {'TP':>5} {'FP':>4} {'FN':>4} {'prec':>7} {'recall':>7} "
             f"{'seeded $':>11} {'found $':>11}"]
    for rule_id, r in report["rules"].items():
        lines.append(f"  {rule_id:34} {r['tp']:5} {r['fp']:4} {r['fn']:4} {_pct(r['precision']):>7}"
                     f" {_pct(r['recall']):>7} {r['seeded_overcharge']:11,.2f}"
                     f" {r['found_overcharge']:11,.2f}")
    t = report["total"]
    lines.append(f"  {'TOTAL':34} {t['tp']:5} {t['fp']:4} {t['fn']:4} {_pct(t['precision']):>7}"
                 f" {_pct(t['recall']):>7} {t['seeded_overcharge']:11,.2f}"
                 f" {t['found_overcharge']:11,.2f}")
    return "\n".join(lines)


def write_report(report: dict, seed: int, scale: float, meta: dict) -> Path:
    BENCH_DIR.mkdir(exist_ok=True)
    path = BENCH_DIR / f"audit-eval-seed{seed}-scale{scale:g}.json"
    path.write_text(json.dumps({"seed": seed, "scale": scale, **meta, **report}, indent=2) + "\n")
    return path


@click.command()
@click.option("--seed", type=int, default=DEFAULT_SEED, show_default=True)
@click.option("--scale", type=float, default=1.0, show_default=True)
@click.option("--write/--no-write", default=True, show_default=True,
              help="Write the result to benchmarks/.")
def main(seed, scale, write):
    from audit import runner
    from etl.loader import load_embedded

    click.echo(f"[load] seed={seed} scale={scale} (embedded engine)")
    client, nodes, edges, answer_key = load_embedded(seed, scale)
    click.echo(f"  {len(nodes):,} nodes, {len(edges):,} edges, {len(answer_key):,} seeded errors")
    click.echo("[audit]")
    run = runner.run_all(client, "default", log=click.echo)
    report = evaluate(client, answer_key)
    click.echo("[evaluate]")
    click.echo(format_report(report))
    if write:
        path = write_report(report, seed, scale, {"nodes": len(nodes), "edges": len(edges),
                                                  "lines": run["lines"]})
        click.echo(f"  -> {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
