// id: R09-fuel-surcharge
// name: Fuel surcharge above the contract table
// severity: medium
// version: 2
// description: The fuel percentage billed is above the contract's table for the week's price of the service's fuel index (EIA diesel for ground, EIA Gulf Coast jet fuel for air): base percentage at the base price, plus one step per step of price above it. Expected is rounded half-up to the cent, as the contract prices it (round() on a float can land a half cent low).
MATCH (l:InvoiceLine {kind: 'FUEL'})-[:FOR_SHIPMENT]->(s:Shipment)-[:IN_FUEL_WEEK]->(w:FuelWeek)
MATCH (s)-[:UNDER_CONTRACT]->(c:Contract)-[:HAS_TERM]->(t:ContractTerm {kind: 'fuel'})
WHERE t.index = w.index
WITH l, s, t, w, t.base_bp + ((w.price_milli - t.base_milli) / t.step_milli) * t.step_bp AS bp
WITH l, s, t, CASE WHEN bp < 0 THEN 0 ELSE bp END AS bp
WHERE l.fuel_bp > bp
RETURN l.id AS line_id, s.tracking_no AS tracking_no, l.amount AS billed,
       floor(l.basis * bp / 100.0 + 0.5 + 0.000001) / 100.0 AS expected, t.id AS term_id
