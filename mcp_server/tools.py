"""The questions the MCP server answers, as plain functions over a client.

Kept apart from server.py so tests can call them against the embedded engine
without an MCP runtime. Each returns a dict with `columns`, `rows` and `note`;
the note is there so an agent quoting a number knows the carriers, contracts
and invoices behind it are generated.

User input reaches Cypher only through `cypher_literal` (strings) or `int()`
(limits); labels, keys and relationship types are never taken from input.
"""
from __future__ import annotations

from etl.helpers import cypher_literal

NOTE = ("Carriers, shippers, contracts and invoices in this graph are GENERATED; names are "
        "coined. ZIP3 areas and the weekly EIA diesel and jet fuel prices are real. The "
        "numbers show the audit working; they describe no real carrier or shipper.")


def _result(client, graph: str, cypher: str) -> dict:
    res = client.query(cypher, graph)
    return {"columns": list(res.columns), "rows": res.records, "note": NOTE}


def _limit(n, cap: int = 200) -> int:
    return max(1, min(cap, int(n)))


def _shipper_match(shipper: str | None) -> str:
    """A MATCH fragment binding `sh` to one shipper (by id, key or name) or to all."""
    if not shipper:
        return "MATCH (sh:Shipper)"
    s = cypher_literal(shipper)
    return (f"MATCH (sh:Shipper) WHERE sh.id = {s} OR sh.id = 'shipper:' + {s} "
            f"OR toLower(sh.name) = toLower({s})")


def audit_summary(client, graph: str, shipper: str | None = None) -> dict:
    """Lines and amounts by audit status, per shipper."""
    return _result(client, graph,
                   f"{_shipper_match(shipper)} "
                   f"MATCH (sh)<-[:BILLED_TO]-(:Invoice)-[:HAS_LINE]->(l:InvoiceLine) "
                   f"RETURN sh.name AS shipper, l.status AS status, count(l) AS lines, "
                   f"round(sum(l.amount) * 100) / 100.0 AS amount "
                   f"ORDER BY shipper, status")


def recoverable_by_carrier(client, graph: str, shipper: str | None = None) -> dict:
    """Open findings and the amount recoverable, per carrier and rule."""
    return _result(client, graph,
                   f"{_shipper_match(shipper)} "
                   f"MATCH (sh)<-[:BILLED_TO]-(i:Invoice)-[:HAS_LINE]->(:InvoiceLine)"
                   f"<-[:ON_LINE]-(f:AuditFinding)-[:BY_RULE]->(a:AuditRule) "
                   f"MATCH (i)-[:ISSUED_BY]->(c:Carrier) "
                   f"RETURN c.name AS carrier, a.id AS rule, count(f) AS findings, "
                   f"round(sum(f.overcharge) * 100) / 100.0 AS recoverable "
                   f"ORDER BY carrier, recoverable DESC")


def why_flagged(client, graph: str, tracking_no: str) -> dict:
    """Every finding on a shipment: the rule, the amounts and the clause behind it."""
    t = cypher_literal(tracking_no.strip().upper())
    return _result(client, graph,
                   f"MATCH (s:Shipment {{tracking_no: {t}}})<-[:FOR_SHIPMENT]-(l:InvoiceLine)"
                   f"<-[:ON_LINE]-(f:AuditFinding)-[:BY_RULE]->(a:AuditRule) "
                   f"OPTIONAL MATCH (f)-[:AGAINST_TERM]->(term:ContractTerm) "
                   f"RETURN s.tracking_no AS tracking_no, l.invoice_no AS invoice, "
                   f"l.kind AS line_kind, a.name AS rule, a.description AS rule_says, "
                   f"f.billed AS billed, f.expected AS contract_supports, "
                   f"f.overcharge AS recoverable, term.clause AS clause, term.page AS page, "
                   f"term.text AS clause_text, s.service AS service, s.zone AS zone, "
                   f"s.billable_lb AS billable_lb, s.residential AS residential, "
                   f"s.committed_date AS committed")


def shipment_lines(client, graph: str, tracking_no: str) -> dict:
    """Every invoice line billed for a shipment, flagged or not."""
    t = cypher_literal(tracking_no.strip().upper())
    return _result(client, graph,
                   f"MATCH (s:Shipment {{tracking_no: {t}}})<-[:FOR_SHIPMENT]-(l:InvoiceLine) "
                   f"RETURN l.invoice_no AS invoice, l.line_no AS line, l.kind AS kind, "
                   f"l.code AS code, l.amount AS amount, l.billed_zone AS billed_zone, "
                   f"l.billed_lb AS billed_lb, l.status AS status "
                   f"ORDER BY invoice, line")


def top_claims(client, graph: str, limit: int = 10, carrier: str | None = None,
               rule_id: str | None = None) -> dict:
    """The largest open findings, optionally for one carrier or one rule."""
    where = ["f.status = 'open'"]
    if carrier:
        where.append(f"toLower(c.name) CONTAINS toLower({cypher_literal(carrier)})")
    if rule_id:
        where.append(f"a.id = {cypher_literal(rule_id)}")
    return _result(client, graph,
                   f"MATCH (c:Carrier)<-[:ISSUED_BY]-(i:Invoice)-[:HAS_LINE]->(l:InvoiceLine)"
                   f"<-[:ON_LINE]-(f:AuditFinding)-[:BY_RULE]->(a:AuditRule) "
                   f"WHERE {' AND '.join(where)} "
                   f"RETURN c.name AS carrier, l.tracking_no AS tracking_no, "
                   f"i.invoice_no AS invoice, a.id AS rule, f.billed AS billed, "
                   f"f.expected AS contract_supports, f.overcharge AS recoverable "
                   f"ORDER BY recoverable DESC LIMIT {_limit(limit)}")


def unclaimed_refunds(client, graph: str, limit: int = 20) -> dict:
    """Guaranteed shipments delivered late with no credit, and what is owed."""
    return _result(client, graph,
                   f"MATCH (f:AuditFinding {{rule_id: 'R10-late-delivery-refund'}})"
                   f"-[:ON_LINE]->(:InvoiceLine)-[:FOR_SHIPMENT]->(s:Shipment) "
                   f"MATCH (s)-[:HAS_EVENT]->(e:TrackingEvent {{status: 'DELIVERED'}}) "
                   f"RETURN s.tracking_no AS tracking_no, s.service AS service, "
                   f"s.committed_date AS committed, e.date AS delivered, "
                   f"f.overcharge AS owed ORDER BY owed DESC LIMIT {_limit(limit)}")


def contract_terms(client, graph: str, shipper: str, carrier: str) -> dict:
    """Every term of the contract between a shipper and a carrier."""
    return _result(client, graph,
                   f"{_shipper_match(shipper)} "
                   f"MATCH (sh)-[:PARTY_TO]->(k:Contract)-[:WITH_CARRIER]->(c:Carrier) "
                   f"WHERE toLower(c.name) CONTAINS toLower({cypher_literal(carrier)}) "
                   f"MATCH (k)-[:HAS_TERM]->(t:ContractTerm) "
                   f"RETURN k.contract_no AS contract, t.clause AS clause, t.page AS page, "
                   f"t.kind AS kind, t.text AS text ORDER BY clause")


def list_rules(client, graph: str) -> dict:
    """The audit rules held in the graph, with what each checks."""
    return _result(client, graph,
                   "MATCH (a:AuditRule) RETURN a.id AS rule, a.name AS name, "
                   "a.severity AS severity, a.version AS version, a.description AS checks, "
                   "a.active AS active ORDER BY rule")


def audit_log(client, graph: str, limit: int = 20) -> dict:
    """The most recent rule executions: when, which version, how many lines flagged."""
    return _result(client, graph,
                   f"MATCH (e:AuditLogEntry)-[:RAN]->(a:AuditRule) "
                   f"RETURN e.run_id AS run, e.ran_at AS ran_at, a.id AS rule, "
                   f"e.rule_version AS version, e.rows_flagged AS flagged, "
                   f"e.new_findings AS new_findings, e.duration_ms AS ms "
                   f"ORDER BY ran_at DESC, rule LIMIT {_limit(limit)}")
