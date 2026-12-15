// id: R02-missed-discount
// name: Contract discount not applied
// severity: high
// version: 2
// description: The base charge equals the carrier's undiscounted published rate although the contract grants a discount on that service.
MATCH (l:InvoiceLine {kind: 'BASE'})-[:FOR_SHIPMENT]->(s:Shipment)-[:UNDER_CONTRACT]->(c:Contract)-[:HAS_TERM]->(t:ContractTerm {kind: 'discount'})
WHERE t.service = s.service AND t.discount_pct > 0 AND l.billed_zone = s.zone AND l.billed_lb = s.billable_lb
MATCH (s)-[:VIA_SERVICE]->(:Service)-[:HAS_RATE]->(r:RateCard)
WHERE r.zone = s.zone AND r.min_lb < s.billable_lb AND s.billable_lb <= r.max_lb
WITH l, s, t, r, floor(r.list_rate * (100 - t.discount_pct) + 0.5 + 0.000001) / 100.0 AS expected
WHERE abs(l.amount - r.list_rate) <= 0.02
RETURN l.id AS line_id, s.tracking_no AS tracking_no, l.amount AS billed, expected, t.id AS term_id
