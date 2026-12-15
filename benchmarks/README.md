# Benchmarks

`audit-eval-seed<seed>-scale<scale>.json` is written by `python -m audit.evaluate`:
per-rule true positives, false positives, false negatives, precision, recall,
and the seeded and found overcharge, for one generated dataset.

| File | Shipments | Seeded errors | Precision | Recall |
|---|---:|---:|---:|---:|
| `audit-eval-seed20250106-scale1.json` | 4,000 | 404 | 100% | 100% |

`contract-extraction-seed<seed>.json` is written by `python -m etl.extract_contracts`:
the contract PDFs read back with graphrag-rs and scored against `contracts.json`,
the record of what each PDF says. The seed and scale come from that record.

| File | Documents | Values correct | Right page | Linked |
|---|---:|---:|---:|---:|
| `contract-extraction-seed20250106.json` | 6 | 174 / 174 | 12 / 60 | 48 / 54 |

The checked-in result was run with graphrag-rs `85ce6e9`, `--provider claude-cli --model claude-haiku-4-5`,
default chunking (2,000 characters, 200 overlap). Four runs gave the same scores.
To run the same contracts using the local Codex CLI and keep a separate result,
use `python -m etl.extract_contracts --provider codex-cli`; this writes a
provider-specific benchmark file and does not replace the Claude baseline.

The opening GraphRAG recording uses `contract-extraction-seed20250106-codex-recording.json`,
a fresh run with the local Codex CLI provider. Codex ran from the system temp
directory so it could not read this repository's answer key. It found 60 of 60
expected entities with none invented, matched 174 / 174 scored values, cited the
correct page for 12 / 60 entities, and linked 48 / 54 clauses. This matches the
checked-in Claude result above; the Codex output remains in its own file.

- **Values** are every figure and code the contracts state: discounts, prices,
  the five numbers of each fuel table, which services a fuel table or the
  guarantee covers, parties and dates. The guarantee's remedy is free text and
  is not scored (`not_scored`).
- **Right page: 12 / 60 is a systematic defect, not noise.** graphrag-rs cites
  the first page of the chunk a clause came from. Each contract is two chunks,
  pages 1-6 and 6-8, so only clauses on page 1 or page 6 can be cited correctly.
  Filed as graphrag-rs #38.
- **Linked: 48 / 54.** The guarantee (page 7) is unlinked in every contract. In
  the second chunk graphrag-rs rejects the agreement's mention (its dates are
  on page 1, not in this chunk) and then every link to it, although the
  agreement is already in the graph (graphrag-rs #39). Clause 5.2's link is
  rejected the same way, but page 6 is in both chunks, so its link survives
  from the first. An agreement whose mention is rejected in chunk 2 still counts
  as found: it was extracted, complete, from chunk 1.

`mismatches` lists every failed check in one shape (`entity`, `check`, `got`,
`want`); `ingest_warnings` keeps graphrag-rs's own rejection messages.

These are LLM runs, so a rerun can differ. The audit files measure the rules
against errors the generator seeded; the extraction file measures one
extractor on six synthetic, clean, text-layer PDFs. Neither is an estimate of
accuracy on real carrier invoices or scanned contracts.
