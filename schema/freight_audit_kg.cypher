// Freight Audit Knowledge Graph — schema
// Node labels: ZIP3, FuelWeek, Carrier, Service, RateCard, Shipper, Facility, Contract, ContractTerm, Shipment, TrackingEvent, Invoice, InvoiceLine, AuditRule, AuditFinding, AuditLogEntry
// Edge types:  OFFERS, HAS_RATE, OPERATES, LOCATED_IN, PARTY_TO, WITH_CARRIER, HAS_TERM, FROM_FACILITY, DEST_ZIP3, VIA_SERVICE, UNDER_CONTRACT, IN_FUEL_WEEK, HAS_EVENT, ISSUED_BY, BILLED_TO, HAS_LINE, FOR_SHIPMENT, BY_RULE, ON_LINE, AGAINST_TERM, RAN

// --- Constraints / indexes (one per node label) ---
CREATE CONSTRAINT zip3_id IF NOT EXISTS FOR (n:ZIP3) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT fuelweek_id IF NOT EXISTS FOR (n:FuelWeek) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT carrier_id IF NOT EXISTS FOR (n:Carrier) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT service_id IF NOT EXISTS FOR (n:Service) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT ratecard_id IF NOT EXISTS FOR (n:RateCard) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT shipper_id IF NOT EXISTS FOR (n:Shipper) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT facility_id IF NOT EXISTS FOR (n:Facility) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT contract_id IF NOT EXISTS FOR (n:Contract) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT contractterm_id IF NOT EXISTS FOR (n:ContractTerm) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT shipment_id IF NOT EXISTS FOR (n:Shipment) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT trackingevent_id IF NOT EXISTS FOR (n:TrackingEvent) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT invoice_id IF NOT EXISTS FOR (n:Invoice) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT invoiceline_id IF NOT EXISTS FOR (n:InvoiceLine) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT auditrule_id IF NOT EXISTS FOR (n:AuditRule) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT auditfinding_id IF NOT EXISTS FOR (n:AuditFinding) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT auditlogentry_id IF NOT EXISTS FOR (n:AuditLogEntry) REQUIRE n.id IS UNIQUE;

// --- Lookup indexes the rules filter on ---
CREATE INDEX shipment_tracking IF NOT EXISTS FOR (n:Shipment) ON (n.tracking_no);
CREATE INDEX line_kind IF NOT EXISTS FOR (n:InvoiceLine) ON (n.kind);
CREATE INDEX term_kind IF NOT EXISTS FOR (n:ContractTerm) ON (n.kind);

// --- Relationship shapes (documentation) ---
// (:Carrier)-[:OFFERS]->(:Service)-[:HAS_RATE]->(:RateCard)
// (:Shipper)-[:OPERATES]->(:Facility)-[:LOCATED_IN]->(:ZIP3)
// (:Shipper)-[:PARTY_TO]->(:Contract)-[:WITH_CARRIER]->(:Carrier)
// (:Contract)-[:HAS_TERM]->(:ContractTerm)
// (:Shipment)-[:FROM_FACILITY]->(:Facility)
// (:Shipment)-[:DEST_ZIP3]->(:ZIP3)
// (:Shipment)-[:VIA_SERVICE]->(:Service)
// (:Shipment)-[:UNDER_CONTRACT]->(:Contract)
// (:Shipment)-[:IN_FUEL_WEEK]->(:FuelWeek)
// (:Shipment)-[:HAS_EVENT]->(:TrackingEvent)
// (:Invoice)-[:ISSUED_BY]->(:Carrier)
// (:Invoice)-[:BILLED_TO]->(:Shipper)
// (:Invoice)-[:UNDER_CONTRACT]->(:Contract)
// (:Invoice)-[:HAS_LINE]->(:InvoiceLine)-[:FOR_SHIPMENT]->(:Shipment)
// (:AuditFinding)-[:BY_RULE]->(:AuditRule)
// (:AuditFinding)-[:ON_LINE]->(:InvoiceLine)
// (:AuditFinding)-[:AGAINST_TERM]->(:ContractTerm)
// (:AuditLogEntry)-[:RAN]->(:AuditRule)
