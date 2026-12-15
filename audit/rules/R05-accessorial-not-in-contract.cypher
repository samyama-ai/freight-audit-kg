// id: R05-accessorial-not-in-contract
// name: Accessorial the contract does not provide for
// severity: high
// version: 1
// description: An accessorial charge whose code has no accessorial term in the shipper's contract with that carrier. The whole charge is disputed.
MATCH (l:InvoiceLine {kind: 'ACC'})-[:FOR_SHIPMENT]->(s:Shipment)-[:UNDER_CONTRACT]->(c:Contract)
WHERE NOT EXISTS { MATCH (c)-[:HAS_TERM]->(t:ContractTerm {kind: 'accessorial'}) WHERE t.code = l.code }
RETURN l.id AS line_id, s.tracking_no AS tracking_no, l.amount AS billed, 0.0 AS expected, null AS term_id
