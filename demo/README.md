# Freight audit demo

Ten scenes in one unbroken terminal transcript, in the order an audit actually
runs: what is in the graph and how much of it is real, the ten rules and what
each flagged, the quarter's invoice lines by status, which carrier to start
with, one flagged line followed to the contract clause that disprices it,
guaranteed deliveries that were late and never credited, the action plan and
dispute files, a repeat audit that must not duplicate findings, how graphrag-rs
reads the same contracts as PDFs, and what this does not yet establish.

Each scene shows its question and the Cypher it is about to run, holds for two
seconds, then the answer appears underneath. Nothing is ever cleared, so the
question and its query stay on screen next to the answer, as in the sibling KG
demos.

Every number is read from the graph at run time. The graph is built in process
from the three public sources in `data/raw`, so no server and no LLM are
needed. The carriers, shippers, contracts and invoices are generated, and so is
every dollar amount.

```bash
python -m demo.demo                  # paced for recording and watching (about 95 s)
python -m demo.demo --no-pause       # same live run with no pacing, for a log or a test
python -m demo.demo --write-cypher   # write demo/queries.cypher from the scenes
```

The demo writes action plans, dispute CSVs and a machine-readable run summary to
`reports/demo/`. It fails if the seeded errors or their amounts do not match the
audit, or if a second audit duplicates findings or loses execution logs. Building
and auditing the 4,000-shipment quarter takes about 30 seconds before the first
scene.

[`queries.cypher`](queries.cypher) holds the seven queries in the order the demo
runs them, ready to paste into a query console against an audited graph.

## Driving it from the interface instead

The walk above is a terminal transcript. To show the same audit from the query
console of Samyama Graph Enterprise — Cypher and natural-language questions
against a running engine — use [`interface.sh`](interface.sh) and the talk track
in [`INTERFACE_DEMO.md`](INTERFACE_DEMO.md):

```bash
demo/interface.sh up        # engine + the snapshot graph, prints the console URL
demo/interface.sh hosted    # same on https, for https://graph.samyama.cloud
demo/interface.sh status
demo/interface.sh down      # stop; data kept
demo/interface.sh reset     # stop and wipe, for a clean run
```

It loads `snapshots/freight-audit.sgsnap` rather than rebuilding, so it is ready
in about fifteen seconds. `INTERFACE_DEMO.md` carries the scene order, the
verified NLQ questions, and the ones that come back wrong.

## Recording

```bash
demo/record.sh
```

asciinema captures the run and agg renders the GIF, the pipeline of
`samyama-graph/case_studies/_lib/record_gif.sh` used by the sibling KGs. The
script measures the transcript's height from an unpaced run first and records a
terminal that tall, so the whole walk stands in one image and no scene scrolls
away. `GIF_ROWS` overrides the measured height, `GIF_HOLD` the final hold
(14 s), `DEMO_PACE` the cadence of every pause, and `AGG` the renderer's path.

The result is [`freight-audit.gif`](freight-audit.gif): 1105 × 5468, about 87
seconds including the hold. The recording carries on-screen text only; it has no
audio. `freight-audit.cast` is replayable with `asciinema play` and is not
committed.

## What the last two scenes do and do not claim

The audit in scenes 1 to 8 runs live against the contract terms the generator
wrote. Scene 9 shows the checked-in benchmark of reading those same contracts
back from PDFs with graphrag-rs, which is a saved measurement rather than a call
made during the demo, and scene 10 states its two open defects: page citations
(graphrag-rs #38) and clause links across chunks (graphrag-rs #39). Extracted
PDF terms do not drive the audit yet, and no real carrier invoice has been
tested.

The media-kit PR adds a longer graphrag-rs insert for the 45-minute recording at
`src/media_kit/demo_video/question_sets/freightaudit/`.
