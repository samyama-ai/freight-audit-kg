// id: R10-late-delivery-refund
// name: Guaranteed shipment delivered late and not refunded
// severity: high
// version: 1
// description: A shipment on a guaranteed service whose delivery scan is after its committed date, with no credit on any invoice. Under the guarantee term every charge for it is refundable; the finding sits on its base line.
MATCH (s:Shipment)-[:VIA_SERVICE]->(:Service {guaranteed: true})
MATCH (s)-[:HAS_EVENT]->(e:TrackingEvent {status: 'DELIVERED'})
WHERE e.date > s.committed_date
  AND NOT EXISTS { MATCH (s)<-[:FOR_SHIPMENT]-(:InvoiceLine {kind: 'CREDIT'}) }
MATCH (s)-[:UNDER_CONTRACT]->(:Contract)-[:HAS_TERM]->(g:ContractTerm {kind: 'guarantee'})
MATCH (s)<-[:FOR_SHIPMENT]-(b:InvoiceLine {kind: 'BASE'})
MATCH (s)<-[:FOR_SHIPMENT]-(l:InvoiceLine)
WITH s, g, b, sum(l.amount) AS total
RETURN b.id AS line_id, s.tracking_no AS tracking_no, round(total * 100) / 100.0 AS billed, 0.0 AS expected, g.id AS term_id
