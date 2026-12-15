// The queries of the freight audit demo, in the order it runs them.
// Written by `python -m demo.demo --write-cypher`; edit demo/demo.py instead.
// They need an audited graph: python -m audit.runner --url <server>.

// 1. What is in this graph, and how much of it is real?
MATCH (n)
RETURN n.provenance AS provenance, count(n) AS nodes
ORDER BY nodes DESC;

// 2. What did the ten audit rules find?
MATCH (a:AuditRule)<-[:BY_RULE]-(f:AuditFinding)
RETURN a.id AS rule, count(f) AS findings,
       round(sum(f.overcharge) * 100) / 100.0 AS recoverable
ORDER BY recoverable DESC;

// 3. How does that land across the quarter's invoice lines?
MATCH (:Invoice)-[:HAS_LINE]->(l:InvoiceLine)
RETURN l.status AS status, count(l) AS lines,
       round(sum(l.amount) * 100) / 100.0 AS amount
ORDER BY lines DESC;

// 4. Which carrier should the audit team start with?
MATCH (c:Carrier)<-[:ISSUED_BY]-(:Invoice)-[:HAS_LINE]->(:InvoiceLine)
            <-[:ON_LINE]-(f:AuditFinding)
RETURN c.name AS carrier, count(f) AS claims,
       round(sum(f.overcharge) * 100) / 100.0 AS recoverable
ORDER BY recoverable DESC;

// 5. Why was this line flagged, and what proves it?
MATCH (f:AuditFinding {rule_id: 'R03-zone'})-[:ON_LINE]->(l:InvoiceLine)
            -[:FOR_SHIPMENT]->(s:Shipment)
MATCH (f)-[:AGAINST_TERM]->(t:ContractTerm)
MATCH (l)<-[:HAS_LINE]-(:Invoice)-[:ISSUED_BY]->(c:Carrier)
RETURN s.tracking_no AS tracking, c.name AS carrier,
       s.origin_zip3 AS from_zip3, s.dest_zip3 AS to_zip3,
       s.zone AS true_zone, l.billed_zone AS billed_zone,
       f.billed AS billed, f.expected AS contract,
       f.overcharge AS recoverable, t.clause AS clause, t.page AS page,
       t.text AS clause_text
ORDER BY recoverable DESC LIMIT 1;

// 6. Which guaranteed deliveries were late and never credited?
MATCH (f:AuditFinding {rule_id: 'R10-late-delivery-refund'})
            -[:ON_LINE]->(:InvoiceLine)-[:FOR_SHIPMENT]->(s:Shipment)
MATCH (s)-[:HAS_EVENT]->(e:TrackingEvent {status: 'DELIVERED'})
RETURN s.tracking_no AS tracking, s.service AS service,
       s.committed_date AS committed, e.date AS delivered,
       f.overcharge AS owed
ORDER BY owed DESC LIMIT 5;

// 8. Can the audit run again safely, every day?
MATCH (e:AuditLogEntry)-[:RAN]->(a:AuditRule)
RETURN a.id AS rule, count(e) AS runs, sum(e.rows_flagged) AS flagged,
       sum(e.new_findings) AS new_findings
ORDER BY rule LIMIT 4;
