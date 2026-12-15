// id: R03-zone
// name: Billed zone differs from the shipment's zone
// severity: high
// version: 2
// description: The line is billed at a zone other than the one derived from the distance between the origin and destination ZIP3 areas. Expected is the discounted rate at the true zone.
MATCH (l:InvoiceLine {kind: 'BASE'})-[:FOR_SHIPMENT]->(s:Shipment)-[:UNDER_CONTRACT]->(c:Contract)-[:HAS_TERM]->(t:ContractTerm {kind: 'discount'})
WHERE t.service = s.service AND l.billed_zone <> s.zone
MATCH (s)-[:VIA_SERVICE]->(:Service)-[:HAS_RATE]->(r:RateCard)
WHERE r.zone = s.zone AND r.min_lb < s.billable_lb AND s.billable_lb <= r.max_lb
RETURN l.id AS line_id, s.tracking_no AS tracking_no, l.amount AS billed,
       floor(r.list_rate * (100 - t.discount_pct) + 0.5 + 0.000001) / 100.0 AS expected, t.id AS term_id
