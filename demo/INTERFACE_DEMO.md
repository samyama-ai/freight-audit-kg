# Samyama Graph — Carrier Invoice Audit, interface walkthrough

A 20–25 minute demo driven from the query console, for a supply-chain audience.
Run `demo/interface.sh up`, open the console, and work down section 3.

**The data is synthetic.** Three coined carriers and three coined shippers over
real US Census ZIP3 geography and real EIA fuel indexes. Nothing from any client
engagement appears here, and nothing in this repo should be replaced with client
data for a demo — see section 5.

---

## 1. The problem

A shipper's parcel invoices and the contract that prices them live in different
systems and different formats. The contract is a signed PDF: rate tables,
discount tiers by service, accessorial schedules, fuel tables pegged to a
published index, service guarantees. The invoices are a weekly flat file of
charge lines. Nothing joins one to the other.

So the question "was this line billed correctly?" is not a lookup. It is a join
across four things at once — the charge, the shipment it bills, the contract
clause that prices that service on that lane, and what actually happened to the
parcel:

- **the discount tier** depends on service level, and services are billed under
  codes that do not match the contract's own wording;
- **the zone** depends on origin and destination, which the invoice restates and
  can restate wrongly;
- **the billable weight** is the greater of actual and dimensional weight, so
  checking it needs the parcel's dimensions, not just the invoice's number;
- **the fuel surcharge** is a percentage pegged to the index for the week the
  parcel shipped, so checking it needs the ship date and the index history;
- **a service guarantee** only converts into money owed if the parcel was
  actually late, which is in the tracking events, not on the invoice at all.

In practice this means audit is sampled, not complete. Teams check the largest
invoices, or spot-check a percentage, because checking every line by hand is not
affordable. Three consequences follow, and they are the ones worth naming to a
prospect:

1. **Small, repeated errors are the ones that survive.** A $15 zone error on one
   parcel is below anyone's threshold; the same error on 39 parcels is not, but
   nobody sees the 39 together.
2. **A finding without its proof cannot be disputed.** The carrier's dispute
   window is short and the burden is on the shipper. "Your invoice looks wrong"
   is not a claim; "line 0125 on invoice MER-HAR-20250310 billed zone 5 for a
   zone 4 lane, against clause 3.3 on page 3" is.
3. **Nobody can say what was *not* checked.** A sampled audit has no honest
   coverage statement, so the shipper cannot tell the difference between "clean"
   and "unexamined".

## 2. What Samyama Graph provides

Load both sides into one property graph and the join stops being a join. The
charge line, the shipment, the contract clause and the tracking events are nodes;
the relationships between them are edges; and the audit is a traversal.

```
(Invoice)-[:HAS_LINE]->(InvoiceLine)-[:FOR_SHIPMENT]->(Shipment)
(Shipment)-[:UNDER_CONTRACT]->(Contract)-[:HAS_TERM]->(ContractTerm)
(Shipment)-[:DEST_ZIP3]->(ZIP3)        (Shipment)-[:IN_FUEL_WEEK]->(FuelWeek)
(AuditFinding)-[:ON_LINE]->(InvoiceLine)
(AuditFinding)-[:BY_RULE]->(AuditRule)
(AuditFinding)-[:AGAINST_TERM]->(ContractTerm)
```

Four properties of that model are what actually matter to a buyer:

**Every line is checked, not a sample.** Ten rules run over all 10,478 charge
lines in the quarter. Completeness is a property of the traversal, not a budget
decision.

**Every finding carries its own proof.** An `AuditFinding` is a node with edges
to the line it is on, the rule that raised it, and the contract clause it is
measured against. One query returns the tracking number, billed versus contracted
amount, and the clause and page — the dispute packet, not a spreadsheet cell.

**The rules are data, not code.** Each rule is a Cypher file stored in the graph
as an `AuditRule` node, with an id, a severity and a version. Adding a carrier's
new accessorial means adding a rule, not editing an application.

**Every run is logged and repeatable.** Each execution writes an `AuditLogEntry`.
Re-running the audit the next day produces no duplicate findings, which is what
makes it an always-on control rather than a quarterly project.

**Provenance is on every node.** 958 nodes are `real` (Census ZIP3 areas, EIA
fuel weeks), 23,326 `synthetic`, 424 `derived`. A prospect can ask "which of
this is actually real?" and get an answer from the graph.

### What this finds, on the demo quarter

4,000 shipments, 76 invoices, 10,478 charge lines, $173,659 invoiced.
**404 findings worth $6,287.87** — 3.6% of invoiced spend, across 404 of the
4,000 shipments.

| Rule | Findings | Recoverable |
|---|---:|---:|
| R10 Guaranteed shipment delivered late and not refunded | 32 | $2,678 |
| R08 Shipment billed more than once | 47 | $1,655 |
| R04 Billed weight above the billable weight | 44 | $605 |
| R02 Contract discount not applied | 48 | $548 |
| R05 Accessorial the contract does not provide for | 47 | $295 |
| R03 Billed zone differs from the shipment's zone | 39 | $163 |
| R01 Base rate differs from the contract | 47 | $114 |
| R07 Accessorial billed without the triggering condition | 25 | $112 |
| R06 Accessorial billed above the contract price | 28 | $81 |
| R09 Fuel surcharge above the contract table | 47 | $31 |

The shape is the argument, not the total. **R10 is the largest line and it is
invisible to any invoice-only audit** — it is money owed because a guaranteed
parcel arrived late, which is in the tracking events. An audit that only reads
invoices against contracts cannot find it at all.

## 3. The walkthrough

Console: `http://127.0.0.1:18161/`, graph `freight-audit`. `demo/queries.cypher`
holds these ready to paste.

**Scene 1 — what is in here, and how much is real.** Run the provenance count.
Open with the honesty, not the headline: 958 real nodes, the rest generated.

**Scene 2 — the ten rules and what each found.** Paste the rule summary. This is
the table above, read live. Land the R10 point here.

```cypher
MATCH (f:AuditFinding)-[:BY_RULE]->(r:AuditRule)
RETURN r.id AS rule, r.name AS name, count(f) AS findings,
       round(sum(f.overcharge)*100)/100 AS recoverable
ORDER BY recoverable DESC
```

**Scene 3 — follow one finding to its proof.** The scene that sells it. One
flagged line, traced to the clause that disprices it:

```cypher
MATCH (f:AuditFinding {rule_id: 'R03-zone'})-[:ON_LINE]->(l:InvoiceLine)
      -[:FOR_SHIPMENT]->(s:Shipment)
MATCH (f)-[:AGAINST_TERM]->(t:ContractTerm)
MATCH (l)<-[:HAS_LINE]-(:Invoice)-[:ISSUED_BY]->(c:Carrier)
RETURN s.tracking_no AS tracking, c.name AS carrier,
       s.origin_zip3 AS from_zip3, s.dest_zip3 AS to_zip3,
       s.zone AS true_zone, l.billed_zone AS billed_zone,
       f.billed AS billed, f.expected AS contract,
       f.overcharge AS recoverable, t.clause AS clause, t.page AS page,
       t.text AS clause_text
ORDER BY recoverable DESC LIMIT 1
```

Returns tracking `MX000002254`, Meridian Express, lane 370 → 731, **true zone 4
billed as zone 5**, $207.01 billed against $191.39 contracted, $15.62
recoverable, clause 3.3 on page 3: *"OVERNIGHT shipments are invoiced at the
published rate less 26%."*

Say the line out loud: **that row is the dispute.** Nothing has to be assembled
afterwards.

**Scene 4 — the same question in English (NLQ).** Switch to the NLQ box. These
four are verified against this graph — they return correct results and the
generated Cypher is sound:

| Ask | What comes back |
|---|---|
| *How many audit findings are there and what is the total recoverable amount?* | 404, $6,287.87 |
| *How many audit findings did each audit rule produce?* | the 10-row rule table |
| *Which contract clause is cited by the most audit findings?* | clause 3.1, 134 findings |
| *Show me shipments that were billed more than once* | 47 rows, matching R08 |

Show the **generated Cypher** alongside the answer every time. For this audience
that is the point: the question is natural language, the artefact is an auditable
query they can read, keep and re-run.

**Read section 4 before using NLQ in front of this audience.**

**Scene 5 — what this does not establish.** Close by naming the limits: the
carriers and invoices are generated; this is a 4,000-shipment quarter, not a
throughput benchmark; no LTL freight bills yet; the contract here is read from
generated PDFs via `graphrag-rs`, and a real agreement is messier.

## 4. Honest notes on NLQ

NLQ works here and it is uneven. Tested against this graph:

- The four questions in scene 4 are **verified correct**.
- *"Which carrier has the most overcharges and how much?"* returns a **confidently
  wrong answer** — it counts contracts per carrier instead of summing overcharges.
- *"Total recoverable amount by carrier"* traverses findings → clause → contract →
  carrier and returns **zeros**.
- *"Which guaranteed shipments were delivered late without a refund?"* returns
  **zero rows** and writes `// ASSUMPTIONS (not in the given schema)` comments
  into the Cypher, because it cannot see how lateness is modelled.

Persistent Systems build GraphRAG themselves. They will probe this, and a wrong
answer discovered by the prospect costs more than an unasked question. Two rules:

1. **Use the verified questions.** They are verified for *this* graph; re-verify
   after any schema change.
2. **If someone asks their own question, show the generated Cypher and read it
   with them.** Reading the query and catching that it measured the wrong thing
   is a better demonstration of the architecture than a lucky answer — the Cypher
   is the audit trail, and that it is inspectable is the actual feature.

Do not claim NLQ is production-ready for open-ended questions. Claim that
questions become inspectable Cypher, which is true and is the differentiator.

## 5. Client-data boundary

Do not use a client's carrier agreement or billing data in this or any demo.
Material supplied to us for a test audit belongs to the party that supplied it
and was given for that audit alone. This repo has been kept clean of any such
material deliberately, and the check is repeated before each release: no
identifiers, no figures, no files, across every branch and every commit. The
synthetic quarter makes the same architectural argument and carries no
obligation.

## 6. Persistent Systems — where this lands

**What is on record.** Persistent is an active partner and one account with four
named contacts: Dattaraj Rao (SVP, Chief Data Scientist) as the senior entry
point, Aniket Goel (Principal Engineering Manager) on delivery, and Santosh Dixit
and Akash Saggam on the biomedical side. Dattaraj's recorded interest is
knowledge graphs and GraphRAG, and an **enterprise knowledge platform reached by
agents over MCP and A2A**. A telecom RCA proof-of-value for Persistent/Orange
went out on 2026-10-21 and has had no reply.

**The strongest hook is MCP, not freight.** This repo ships an MCP server with
nine tools (`mcp_server/server.py`). Dattaraj is building a platform where agents
reach enterprise knowledge over MCP. A graph where every audit finding carries
its own evidence path is close to an ideal MCP-addressable source: an agent can
ask for the findings and get back the proof, not a summary it has to trust. Lead
with that and freight becomes the worked example rather than the pitch.

**What is NOT on record, and must not be invented.** There is no documented
Persistent supply-chain or SCM requirement anywhere in the wiki. The SCM framing
for this demo came from us, not from them. So section 6 cannot answer "what
problems are they facing now" from evidence — and the demo should not assert it.

Ask instead, and let them answer:

- Which of your SCM clients audit freight today, and is it sampled or complete?
- Where does the contract live when a dispute is raised — can anyone produce the
  clause behind a claim?
- Is this a client-delivery capability you would resell, or infrastructure for
  your own platform?
- Would you want this reached over MCP by your agents, or as a standalone audit
  application?

The first answer that comes back is worth more than any slide, because the
account is live, the telecom POV went unanswered, and we still do not know what
they actually want.

---

## Running it

```bash
cd ~/projects/graph_ws/freight-audit-kg     # the script lives in the repo
source ~/projects/venv/bin/activate
demo/interface.sh up        # engine + graph on http, engine's own console
demo/interface.sh hosted    # same on https, for https://graph.samyama.cloud
demo/interface.sh status    # what is loaded
demo/interface.sh down      # stop; data kept
demo/interface.sh reset     # stop and wipe, for a clean run
```

### Using the hosted console at graph.samyama.cloud

`up` serves plain http, and **an https page may not call an http endpoint** — the
browser never sends the request, so the engine logs nothing and looks dead. That
is the usual "the engine is not connecting" report. `hosted` fixes it by serving
https and naming the console's origin:

1. `demo/interface.sh hosted` — makes a self-signed cert (SAN `localhost`,
   `127.0.0.1`, `::1`), starts the engine on **https**, and sets
   `SAMYAMA_CORS_ORIGINS=https://graph.samyama.cloud`.
2. **Once per machine:** open `https://127.0.0.1:18161/health` and accept the
   certificate warning. Until that exception exists the console's request fails
   *silently from inside the page*. Do this before the demo, not during it.
3. Open `https://graph.samyama.cloud` and point it at `https://127.0.0.1:18161`.

Verified on 1.16.1 — the preflight from that origin answers:

```
access-control-allow-origin: https://graph.samyama.cloud
access-control-allow-private-network: true
```

and an origin not on the list gets no `allow-origin` at all, so the browser
blocks it. That second header matters on its own: Chrome blocks a public page
reaching a loopback address unless the engine opts in, and
`SAMYAMA_CORS_ORIGINS` is the **only** list the engine echoes that opt-in to —
so the origin must be named even with TLS on both ends.

`SAMYAMA_CORS_ORIGINS` is **not authentication.** `/api/query` runs arbitrary
Cypher, writes and deletes included, and reads no credential unless `--auth-file`
is configured. Keep the ports on loopback, as the script does.

To skip the certificate exception entirely, issue the cert from a CA the browser
already trusts — `mkcert` installs a local one, and the script will use whatever
is already in the `tls/` directory.

**If the console still says it cannot reach the server,** check in this order:
`/health` with `curl -k`, the scheme on both sides, the port mapping, the cert's
SAN, then the browser console for a CORS or local-network error.

Needs Docker, the `samyama:1.16.1-main-fefd822b-licensed` image, and
`snapshots/freight-audit.sgsnap`. NLQ turns on automatically when a signed-in
`claude` CLI is on PATH.

**The image version is deliberate.** Images before 1.16.1 carry a stored XSS in
the built-in console (#763), and this walkthrough views imported data in that
console. 1.17.0 carries an NLQ regression that refuses every `claudecode` answer
(the translator demands schema-constrained JSON the provider cannot carry; fix
`d204a9e4` lands with the v1.19.0 port). 1.16.1 is the only build where both the
console and NLQ are sound. Do not bump it without re-testing both.

Two traps worth knowing: `SAMYAMA_CORS_ORIGINS='*'` makes the engine panic on
boot and the port then resets every connection — the built-in console is
same-origin and needs no CORS at all. And snapshot import **appends**, so it
refuses a non-empty graph; `up` detects an already-loaded graph and skips the
import rather than doubling it.
