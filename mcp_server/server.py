"""MCP server exposing the freight audit KG.

    python -m mcp_server.server                      # embedded: build, load, audit (quarter scale)
    python -m mcp_server.server --scale 1.0          # embedded, full dataset
    FREIGHT_AUDIT_KG_URL=http://127.0.0.1:8080 python -m mcp_server.server
    python -m mcp_server.server --list-tools

With no URL the server builds the graph into an embedded engine and runs the
audit at start-up, so every tool has findings to answer from. With a URL it
queries a server that has already been loaded (`etl.loader --url`) and audited
(`audit.runner --url`).

The questions live in mcp_server/tools.py; this file only exposes them.
"""
from __future__ import annotations

import argparse
import os
import sys

from fastmcp import FastMCP

from etl import loader
from mcp_server import tools

URL_ENV = "FREIGHT_AUDIT_KG_URL"
GRAPH_ENV = "FREIGHT_AUDIT_KG_GRAPH"
# A quarter of the dataset loads and audits in about ten seconds.
DEFAULT_SCALE = 0.25

mcp = FastMCP("freight-audit-kg")
_client = None
_settings = {"url": os.environ.get(URL_ENV), "scale": DEFAULT_SCALE,
             "graph": os.environ.get(GRAPH_ENV, loader.GRAPH)}


def graph() -> str:
    return _settings["graph"] if _settings["url"] else loader.GRAPH


def client():
    """Connect on first use, so `--list-tools` needs no engine and no data."""
    global _client
    if _client is None:
        if _settings["url"]:
            _client = loader.connect(_settings["url"])
        else:
            from audit import runner

            def log(msg):
                print(msg, file=sys.stderr)

            _client, *_ = loader.load_embedded(scale=_settings["scale"], log=log)
            runner.run_all(_client, loader.GRAPH, log=log)
    return _client


@mcp.tool()
def audit_summary(shipper: str | None = None) -> dict:
    """Invoice lines and amounts by audit status (approved, flagged, credit), per
    shipper. `shipper` is optional: a name such as "Harbor Home Goods" or a key
    such as "harbor"."""
    return tools.audit_summary(client(), graph(), shipper)


@mcp.tool()
def recoverable_by_carrier(shipper: str | None = None) -> dict:
    """Open findings and the dollars recoverable, per carrier and audit rule."""
    return tools.recoverable_by_carrier(client(), graph(), shipper)


@mcp.tool()
def why_flagged(tracking_no: str) -> dict:
    """Why a shipment's invoice lines were flagged: the rule, what was billed, what
    the contract supports, and the contract clause, page and text behind it."""
    return tools.why_flagged(client(), graph(), tracking_no)


@mcp.tool()
def shipment_lines(tracking_no: str) -> dict:
    """Every invoice line billed for one shipment, with its audit status."""
    return tools.shipment_lines(client(), graph(), tracking_no)


@mcp.tool()
def top_claims(limit: int = 10, carrier: str | None = None, rule_id: str | None = None) -> dict:
    """The largest open findings. Filter by carrier name or by rule id
    (see `list_rules`)."""
    return tools.top_claims(client(), graph(), limit, carrier, rule_id)


@mcp.tool()
def unclaimed_refunds(limit: int = 20) -> dict:
    """Guaranteed shipments delivered after their committed date with no refund,
    with the delivery scan and the amount owed."""
    return tools.unclaimed_refunds(client(), graph(), limit)


@mcp.tool()
def contract_terms(shipper: str, carrier: str) -> dict:
    """Every clause of the contract between a shipper and a carrier: discounts,
    accessorial prices, the fuel table and the delivery guarantee."""
    return tools.contract_terms(client(), graph(), shipper, carrier)


@mcp.tool()
def list_rules() -> dict:
    """The audit rules held in the graph and what each one checks."""
    return tools.list_rules(client(), graph())


@mcp.tool()
def audit_log(limit: int = 20) -> dict:
    """The audit trail: the most recent rule executions, with rule version,
    lines flagged and run time."""
    return tools.audit_log(client(), graph(), limit)


TOOL_NAMES = ["audit_summary", "recoverable_by_carrier", "why_flagged", "shipment_lines",
              "top_claims", "unclaimed_refunds", "contract_terms", "list_rules", "audit_log"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default=_settings["url"], help=f"Samyama server (or ${URL_ENV}).")
    ap.add_argument("--graph", default=_settings["graph"])
    ap.add_argument("--scale", type=float, default=DEFAULT_SCALE)
    ap.add_argument("--list-tools", action="store_true")
    args = ap.parse_args(argv)
    if args.list_tools:
        for name in TOOL_NAMES:
            print(f"{name:24} {getattr(tools, name).__doc__.splitlines()[0]}")
        return
    _settings.update(url=args.url, graph=args.graph, scale=args.scale)
    mcp.run()


if __name__ == "__main__":
    main()
