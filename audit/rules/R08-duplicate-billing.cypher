// id: R08-duplicate-billing
// name: Shipment billed more than once
// severity: high
// version: 1
// description: More than one base charge for the same shipment. The earliest is kept; every later one is disputed in full.
MATCH (l:InvoiceLine {kind: 'BASE'})-[:FOR_SHIPMENT]->(s:Shipment)
WITH s, l ORDER BY l.invoice_date, l.line_no
WITH s, collect(l) AS lines
WHERE size(lines) > 1
UNWIND lines[1..] AS dup
RETURN dup.id AS line_id, s.tracking_no AS tracking_no, dup.amount AS billed, 0.0 AS expected, null AS term_id
