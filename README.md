# Freight Audit Knowledge Graph

**24,284 nodes. 49,960 edges. Parcel invoices checked line by line against contracts, shipments and tracking, from 3 public sources and a generated quarter of shipping.**

> Part of the **Samyama** ecosystem — loaded into and queried via the graph engine at [samyama-ai/samyama-graph](https://github.com/samyama-ai/samyama-graph).
> This repo holds the loader, the audit rules and the source-data specifics for the KG.

<a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache_2.0-blue" alt="License"></a>

![Freight audit demo: an invoice line followed to the contract clause that disprices it, then to a dispute file](demo/freight-audit.gif)

---

## What it does

Every carrier invoice line is linked to the shipment it bills, the contract
that should price it and what actually happened to the shipment. Ten audit
rules, stored in the graph as Cypher, check every line. A line that matches is
approved; one that does not becomes an `AuditFinding` with the amount billed,
the amount expected and the contract clause it was checked against. Every run
of every rule writes an `AuditLogEntry`: that is the audit trail.

> *"Which carrier overbilled us most this quarter?"*

```cypher
MATCH (f:AuditFinding)-[:ON_LINE]->(:InvoiceLine)<-[:HAS_LINE]-(:Invoice)-[:ISSUED_BY]->(c:Carrier)
RETURN c.name AS carrier, count(f) AS findings,
       round(sum(f.overcharge) * 100) / 100.0 AS overcharged
ORDER BY overcharged DESC
```

| Carrier | Findings | Overcharged |
|---|---:|---:|
| Kestrel Parcel | 219 | $3,270.20 |
| Meridian Express | 87 | $1,811.83 |
| Juniper Ground | 98 | $1,205.84 |

> *"Why was this line flagged?"*

```cypher
MATCH (f:AuditFinding {rule_id: 'R03-zone'})-[:ON_LINE]->(l:InvoiceLine)-[:FOR_SHIPMENT]->(s:Shipment)
MATCH (f)-[:AGAINST_TERM]->(t:ContractTerm)
RETURN s.tracking_no, s.origin_zip3, s.dest_zip3, s.zone AS true_zone, l.billed_zone,
       f.billed, f.expected, t.clause, t.page
ORDER BY f.overcharge DESC LIMIT 3
```

| Tracking | From | To | True zone | Billed zone | Billed | Expected | Clause | Page |
|---|---|---|---:|---:|---:|---:|---|---:|
| MX000002254 | 370 | 731 | 4 | 5 | $207.01 | $191.39 | 3.3 | 3 |
| MX000002628 | 370 | 431 | 4 | 6 | $99.57 | $85.35 | 3.2 | 3 |
| KP000003199 | 496 | 416 | 4 | 6 | $77.75 | $65.59 | 3.3 | 3 |

The carriers, shippers and amounts are generated (see below). The ZIP3 areas the
zone was computed from are real.

## What is real and what is not

| Layer | Nodes | What it holds |
|---|---:|---|
| **Real** | 958 | 896 three-digit ZIP areas with land-weighted centroids (US Census ZCTA gazetteer); 31 weeks each of the EIA US average diesel price and the EIA US Gulf Coast jet fuel spot price |
| **Generated** | 23,326 | 3 carriers, 3 shippers, 6 contracts with 54 terms, 693 rate-card cells, 4,000 shipments, 8,000 tracking events, 76 invoices, 10,478 invoice lines |

**The geography and the fuel indexes are real. The carriers, contracts and
invoices are invented.** Carrier and shipper names are coined; no real
carrier's rates or contract appear here. Shipment zones are computed from the
real distance between ZIP3 centroids, and fuel surcharges from the real weekly
fuel price, so those two parts of every invoice behave like the real thing. As
carriers do, ground pegs its fuel surcharge to diesel and air (2DAY, OVERNIGHT)
to jet fuel, each on its own contract table.
Facilities and destinations are in the contiguous US only: the 12 ZIP3 areas in
Alaska, Hawaii, Puerto Rico, the Virgin Islands and Guam stay in the graph
(`contiguous: false`) but carry no shipments, because carriers price them on
separate zone charts rather than by distance.

Every node and edge carries `provenance` (`real`, `synthetic`, or `derived` for
what the audit runner writes).

## Terms of use

All three public sources are US federal works in the public domain, so the graph
may be used for any purpose, including commercial use. Three credits are asked for:

> Source: U.S. Energy Information Administration, Weekly U.S. No 2 Diesel Retail Prices.
> Source: U.S. Energy Information Administration, Weekly U.S. Gulf Coast Kerosene-Type Jet Fuel Spot Price FOB.
> Source: U.S. Census Bureau, 2023 Gazetteer Files (ZIP3 aggregates are this repository's estimates).

Details in [`DATASET_CARD.md`](DATASET_CARD.md#licence-and-attribution).

## The answer key, and what the score means

The generator prices every line correctly from its contract, then gives about
9% of shipments exactly one billing error and records it in
`data/generated/answer_key.csv` with the rule that should catch it. The rules
never see the answer key.

| Rule | Catches | Seeded | Found | Precision | Recall |
|---|---|---:|---:|---:|---:|
| R01-base-rate | Base charge differs from published rate less discount | 47 | 47 | 100% | 100% |
| R02-missed-discount | Contract discount not applied | 48 | 48 | 100% | 100% |
| R03-zone | Billed zone differs from the shipment's zone | 39 | 39 | 100% | 100% |
| R04-weight | Billed above the billable weight | 44 | 44 | 100% | 100% |
| R05-accessorial-not-in-contract | Accessorial the contract does not provide for | 47 | 47 | 100% | 100% |
| R06-accessorial-price | Accessorial above the contract price | 28 | 28 | 100% | 100% |
| R07-accessorial-without-cause | Residential, signature or handling charge without its trigger | 25 | 25 | 100% | 100% |
| R08-duplicate-billing | Same shipment billed twice | 47 | 47 | 100% | 100% |
| R09-fuel-surcharge | Fuel percentage above the contract table for the week | 47 | 47 | 100% | 100% |
| R10-late-delivery-refund | Guaranteed shipment late, no refund | 32 | 32 | 100% | 100% |
| **Total** | | **404** | **404** | **100%** | **100%** |

Seed 20250106, scale 1.0; $6,287.87 seeded, $6,287.87 found; every finding's amount matches the answer key to the cent. Result file: [`benchmarks/audit-eval-seed20250106-scale1.json`](benchmarks/audit-eval-seed20250106-scale1.json).

**Read 100% for what it is.** It shows that the rules re-derive the contract
arithmetic correctly, independently of the generator, and that each one fires
on its own error type and nothing else. It does not show accuracy on real
invoices, where data is messier: missing scans, re-bills, address corrections,
contract amendments. That needs a client's own data.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

python -m etl.download_data          # the 3 public sources into data/raw/
python -m etl.loader --dry-run       # build and check the graph, write Cypher; no engine
python -m audit.evaluate             # load, audit and score in-process (about 35 s)
python -m etl.contract_docs          # the 6 contracts as PDFs, into data/generated/contracts/
python -m etl.extract_contracts      # read them back with graphrag-rs and score it (about 5 min)
pytest                               # 71 tests, no download needed
```

Against a running Samyama server:

```bash
python -m etl.loader --url http://127.0.0.1:8080 --graph freight-audit --reset
python -m audit.runner --url http://127.0.0.1:8080 --graph freight-audit
```

Or skip the build and load the audited graph straight from a snapshot:

```bash
python -m etl.snapshot export --url http://127.0.0.1:8080 --graph freight-audit
python -m etl.snapshot import --url http://127.0.0.1:8081 --graph freight-audit  # FRESH server
```

Both commands act on the graph `--graph` names, and `import` restores into that same graph,
which must exist on the target server and be empty. Omit the flag and they act on `default`,
so pass the graph the two commands above loaded or `export` will report an empty graph.

A `.sgsnap` is the built, audited graph: 1.3 MB, loaded in seconds, findings and audit log
included. `snapshots/manifest.json` records the repo commit, engine version, source checksums,
every count and the audit totals, plus the seed and scale as declared by whoever exported it:
nothing in the graph records those two, so the manifest names them as a claim rather than
implying it read them. `import` refuses a file that does not match the manifest, a server that
already holds a graph — import appends silently and would double everything — and a graph
whose audit totals come back different from the manifest. Neither the snapshot nor the
manifest is committed; share the two together.

Building and auditing requires `samyama` 1.11.0 or later: version 0.6.1 answers
`NOT EXISTS { }`, grouped `collect()` and `SET ... RETURN` wrongly, and the rules depend on
all three. Moving a snapshot does not need that version — this one was exported from 1.10.0
and imported into 1.12.0 — but `export` warns when the engine it reads is older than 1.11.0,
because findings produced on it may be wrong.

## Schema

<!-- schema:begin -->
<!-- samyama schema freight-audit-kg.sgsnap | Samyama Graph v1.20.0 | sha256 6aab64f2aaf5cc24c8c3df07f34c65d1f1988d5a4f6e49f27d6f29ba29057c58 | 2026-12-24 -->
```mermaid
graph LR
    AuditFinding["AuditFinding<br/>404"]
    AuditLogEntry["AuditLogEntry<br/>10"]
    AuditRule["AuditRule<br/>10"]
    Carrier["Carrier<br/>3"]
    Contract["Contract<br/>6"]
    ContractTerm["ContractTerm<br/>54"]
    Facility["Facility<br/>4"]
    FuelWeek["FuelWeek<br/>62"]
    Invoice["Invoice<br/>76"]
    InvoiceLine["InvoiceLine<br/>10478"]
    RateCard["RateCard<br/>693"]
    Service["Service<br/>9"]
    Shipment["Shipment<br/>4000"]
    Shipper["Shipper<br/>3"]
    TrackingEvent["TrackingEvent<br/>8000"]
    ZIP3["ZIP3<br/>896"]
    AuditFinding -->|"AGAINST_TERM (310)"| ContractTerm
    AuditFinding -->|"BY_RULE (404)"| AuditRule
    AuditFinding -->|"ON_LINE (404)"| InvoiceLine
    AuditLogEntry -->|"RAN (10)"| AuditRule
    Carrier -->|"OFFERS (9)"| Service
    Contract -->|"HAS_TERM (54)"| ContractTerm
    Contract -->|"WITH_CARRIER (6)"| Carrier
    Facility -->|"LOCATED_IN (4)"| ZIP3
    Invoice -->|"BILLED_TO (76)"| Shipper
    Invoice -->|"HAS_LINE (10478)"| InvoiceLine
    Invoice -->|"ISSUED_BY (76)"| Carrier
    Invoice -->|"UNDER_CONTRACT (76)"| Contract
    InvoiceLine -->|"FOR_SHIPMENT (10478)"| Shipment
    Service -->|"HAS_RATE (693)"| RateCard
    Shipment -->|"DEST_ZIP3 (4000)"| ZIP3
    Shipment -->|"FROM_FACILITY (4000)"| Facility
    Shipment -->|"HAS_EVENT (8000)"| TrackingEvent
    Shipment -->|"IN_FUEL_WEEK (4000)"| FuelWeek
    Shipment -->|"UNDER_CONTRACT (4000)"| Contract
    Shipment -->|"VIA_SERVICE (4000)"| Service
    Shipper -->|"OPERATES (4)"| Facility
    Shipper -->|"PARTY_TO (6)"| Contract
```
<!-- schema:end -->

**Node labels** -- ZIP3, FuelWeek, Carrier, Service, RateCard, Shipper, Facility, Contract, ContractTerm, Shipment, TrackingEvent, Invoice, InvoiceLine, AuditRule, AuditFinding, AuditLogEntry
**Edge types** -- OFFERS, HAS_RATE, OPERATES, LOCATED_IN, PARTY_TO, WITH_CARRIER, HAS_TERM, FROM_FACILITY, DEST_ZIP3, VIA_SERVICE, UNDER_CONTRACT, IN_FUEL_WEEK, HAS_EVENT, ISSUED_BY, BILLED_TO, HAS_LINE, FOR_SHIPMENT, BY_RULE, ON_LINE, AGAINST_TERM, RAN
**Data sources** -- US Census Bureau 2023 Gazetteer (ZCTA), public domain; US EIA weekly retail No. 2 diesel price, public domain; US EIA weekly US Gulf Coast jet fuel spot price, public domain

See [`schema/freight_audit_kg.cypher`](schema/freight_audit_kg.cypher) and [`docs/schema.md`](docs/schema.md).

## Contracts as documents

`python -m etl.contract_docs` writes each generated contract as an 8-page
text-layer PDF, the form a carrier actually sends: discounts on page 3,
accessorials on page 5, fuel tables on page 6, the service guarantee on page 7,
each clause on the page its `ContractTerm` cites. `contracts.json` beside them
records what each says, to score an extraction against. Example:
[`docs/example-contract.pdf`](docs/example-contract.pdf).

`python -m etl.extract_contracts` reads them back with
[graphrag-rs](https://github.com/samyama-ai/graphrag-rs) against
[`extraction/freight-contract.yaml`](extraction/freight-contract.yaml), through an
authenticated Claude CLI (no API key), and scores the result field by field:

| | Result |
|---|---|
| Agreements and clauses found | 60 of 60, none invented |
| Values (discounts, prices, fuel tables, services, parties, dates) | **174 of 174 correct** |
| Clause cited on the right page | 12 of 60 (graphrag-rs #38) |
| Clause linked to its agreement | 48 of 54 (graphrag-rs #39) |

The numbers are right; the evidence trail is not yet. graphrag-rs cites the
first page of the text chunk a clause came from, and drops a clause's link to its
agreement when the agreement was first read from an earlier chunk. Both are
filed upstream. Result file:
[`benchmarks/contract-extraction-seed20250106.json`](benchmarks/contract-extraction-seed20250106.json)
(graphrag-rs `85ce6e9`, `claude-haiku-4-5`; an LLM run, so it can vary between runs).

## The action plan

`python -m audit.report` turns the findings into one plan per shipper, in the
three parts an audit is delivered in: **recoverable now** (every finding as a
claim with its evidence, plus a dispute CSV per carrier), **contract issues**
(how the carrier bills the contract: discounts, rates, zones, fuel,
accessorials) and **process issues** (what the shipper can prevent: address
type, weights, duplicates, unclaimed guarantees). Example:
[`docs/example-action-plan.md`](docs/example-action-plan.md).

## Ask it from an assistant (MCP)

```bash
python -m mcp_server.server --list-tools
python -m mcp_server.server                 # builds, loads and audits a quarter-scale graph, then serves
FREIGHT_AUDIT_KG_URL=http://127.0.0.1:8080 python -m mcp_server.server   # an already-audited server
```

Nine tools: `audit_summary`, `recoverable_by_carrier`, `why_flagged`,
`shipment_lines`, `top_claims`, `unclaimed_refunds`, `contract_terms`,
`list_rules`, `audit_log`. `why_flagged` answers "why was this shipment
disputed?" with the rule, the amounts and the contract clause, page and text.
Every answer carries a note that the carriers, contracts and invoices are
generated.

## Recorded demo

The walkthrough at the top of this page is a real run; `python -m demo.demo`
queries a fresh graph yourself. Ten scenes cover what is real in the graph, the
ten rules and what each flagged, the quarter's invoice lines by status, carrier
priorities, one flagged line followed to the contract clause that disprices it,
guaranteed deliveries that were late and never credited, the action plan and
dispute files, a repeat audit, the graphrag-rs schema, command and measured
extraction results, and what the run does and does not establish. Each scene
shows its question and the Cypher it runs, then the answer appears underneath.
The narration is on-screen text; the business data is synthetic. Recording
instructions are in [`demo/README.md`](demo/README.md).

## Audit rules

One rule per file in [`audit/rules/`](audit/rules/), plain Cypher with a header
(id, name, severity, version, description). The runner stores each as an
`AuditRule` node and runs the Cypher held in the graph. The engine has no
triggers, so "always on" means running the rules after every load; a re-run
adds log entries but never duplicates a finding.

## Structure
```
etl/          # downloads, real layer, contract pricing, generator, loader, snapshot
audit/        # rules (Cypher), runner, evaluation, action-plan report
extraction/   # graphrag-rs schema for reading contract PDFs
schema/       # cypher schema
benchmarks/   # evaluation results
mcp_server/   # MCP server: nine audit tools
demo/         # narrated demo (issue #9)
docs/         # design notes
tests/        # pytest
pyproject.toml
```

## Not done yet

- Contract PDFs extracted back into the graph with graphrag-rs (#7)
- LTL freight bills (#8)
