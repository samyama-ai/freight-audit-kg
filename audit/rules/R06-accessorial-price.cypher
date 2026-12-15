// id: R06-accessorial-price
// name: Accessorial billed above the contract price
// severity: medium
// version: 1
// description: An accessorial the contract allows, billed at more than the contract price for it.
MATCH (l:InvoiceLine {kind: 'ACC'})-[:FOR_SHIPMENT]->(s:Shipment)-[:UNDER_CONTRACT]->(c:Contract)-[:HAS_TERM]->(t:ContractTerm {kind: 'accessorial'})
WHERE t.code = l.code AND l.amount > t.price + 0.02
RETURN l.id AS line_id, s.tracking_no AS tracking_no, l.amount AS billed, t.price AS expected, t.id AS term_id
