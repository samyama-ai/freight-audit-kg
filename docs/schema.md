# Freight Audit KG — Design Notes

## Node labels

| Label | Provenance | Key fields |
|-------|-----------|-----------|
| ZIP3 | real | id, zip3, lat, lon, zcta_count, land_km2, contiguous |
| FuelWeek | real | id (fuel:<index>:<monday>), index (diesel, jet), week_start, week_end, usd_per_gal, price_milli |
| Carrier | synthetic | id, name, tracking_prefix |
| Service | synthetic | id, carrier, code (GROUND, 2DAY, OVERNIGHT), guaranteed, fuel_index (diesel for GROUND, jet for air), transit_days_z2..z8 |
| RateCard | synthetic | id, service_id, zone, min_lb (exclusive), max_lb (inclusive), list_rate |
| Shipper | synthetic | id, name |
| Facility | synthetic | id, name, zip3 |
| Contract | synthetic | id, shipper, carrier, contract_no, effective_from, effective_to |
| ContractTerm | synthetic | id, kind (discount, accessorial, fuel, guarantee), clause, page, text, plus per kind: service and discount_pct; code and price; index, base_milli, base_bp, step_milli, step_bp |
| Shipment | synthetic | id, tracking_no, service, zone, origin_zip3, dest_zip3, ship_date, committed_date, declared_lb, scanned_lb, length/width/height_in, dim_lb, billable_lb, residential, signature |
| TrackingEvent | synthetic | id, status (PICKUP, DELIVERED), date |
| Invoice | synthetic | id, invoice_no, carrier, shipper, invoice_date, total, lines |
| InvoiceLine | synthetic | id, invoice_no, line_no, invoice_date, tracking_no, kind (BASE, FUEL, ACC, CREDIT), amount, plus per kind: billed_zone, billed_lb, service; code; fuel_bp, basis; reason. `status` is set by the runner |
| AuditRule | derived | id, name, severity, version, description, cypher, active |
| AuditFinding | derived | id, rule_id, rule_version, line_id, tracking_no, billed, expected, overcharge, run_id, detected_at, status |
| AuditLogEntry | derived | id, run_id, rule_id, rule_version, ran_at, duration_ms, rows_flagged, new_findings |

## Edge types

| Edge | From -> To | Meaning |
|------|-----------|---------|
| OFFERS | Carrier -> Service | carrier sells this service |
| HAS_RATE | Service -> RateCard | one published rate cell |
| OPERATES | Shipper -> Facility | shipper ships from here |
| LOCATED_IN | Facility -> ZIP3 | facility's ZIP area |
| PARTY_TO | Shipper -> Contract | shipper signed it |
| WITH_CARRIER | Contract -> Carrier | counterparty |
| HAS_TERM | Contract -> ContractTerm | a priced or conditional clause |
| FROM_FACILITY | Shipment -> Facility | origin |
| DEST_ZIP3 | Shipment -> ZIP3 | destination area |
| VIA_SERVICE | Shipment -> Service | service bought |
| UNDER_CONTRACT | Shipment or Invoice -> Contract | which contract prices it |
| IN_FUEL_WEEK | Shipment -> FuelWeek | week of the ship date, on the service's fuel index |
| HAS_EVENT | Shipment -> TrackingEvent | scan |
| ISSUED_BY | Invoice -> Carrier | |
| BILLED_TO | Invoice -> Shipper | |
| HAS_LINE | Invoice -> InvoiceLine | |
| FOR_SHIPMENT | InvoiceLine -> Shipment | what the line bills |
| BY_RULE | AuditFinding -> AuditRule | which rule raised it |
| ON_LINE | AuditFinding -> InvoiceLine | the disputed line |
| AGAINST_TERM | AuditFinding -> ContractTerm | the clause it was checked against |
| RAN | AuditLogEntry -> AuditRule | one execution of a rule |

## How a line is priced

- Billable weight: whole pounds, rounded up, of the greater of scanned weight
  and dimensional weight (L x W x H / 139).
- Zone: distance between origin and destination ZIP3 centroids, banded at 150,
  300, 600, 1,000, 1,400 and 1,800 miles into zones 2 to 8.
- Base: the rate-card cell for service, zone and weight band, less the
  contract discount for the service, rounded half-up to the cent.
- Accessorials: RES when residential, SIG when signature is requested, AHS
  above 50 lb billable or 48 in longest side, each at the contract price.
- Fuel: base percentage plus 0.25 points per $0.10 of the index price above
  the base price, on the base charge. Ground uses the diesel table (clause
  5.1), 2DAY and OVERNIGHT the jet fuel table (clause 5.2). Integer arithmetic
  in thousandths of a dollar.
- Guarantee: 2DAY and OVERNIGHT delivered after the committed date are
  refunded in full; the refund arrives as a CREDIT line two invoices later.

`etl/pricing.py` implements this for the generator; the rules in `audit/rules/`
implement it again in Cypher, and the evaluation checks the two agree.

## Data sources

| Source | Licence | Contributes |
|---|---|---|
| US Census Bureau, 2023 Gazetteer ZCTA file | Public domain | ZIP3 nodes |
| US EIA, Weekly U.S. No 2 Diesel Retail Prices | Public domain | FuelWeek nodes, index diesel |
| US EIA, Weekly U.S. Gulf Coast Kerosene-Type Jet Fuel Spot Price FOB | Public domain | FuelWeek nodes, index jet |
