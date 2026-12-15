// id: R07-accessorial-without-cause
// name: Accessorial billed without the condition that triggers it
// severity: medium
// version: 1
// description: A residential surcharge on a commercial delivery, a signature charge on a shipment that did not ask for one, or additional handling on a package under the weight and length thresholds.
MATCH (l:InvoiceLine {kind: 'ACC'})-[:FOR_SHIPMENT]->(s:Shipment)-[:UNDER_CONTRACT]->(c:Contract)-[:HAS_TERM]->(t:ContractTerm {kind: 'accessorial'})
WHERE t.code = l.code
  AND ((l.code = 'RES' AND s.residential = false)
    OR (l.code = 'SIG' AND s.signature = false)
    OR (l.code = 'AHS' AND s.billable_lb <= 50 AND s.length_in <= 48))
RETURN l.id AS line_id, s.tracking_no AS tracking_no, l.amount AS billed, 0.0 AS expected, t.id AS term_id
