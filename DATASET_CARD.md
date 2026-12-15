# Dataset card: freight-audit-kg

## Summary

A parcel invoice audit graph for one generated quarter (6 January to 28 March
2025) of shipping by three shippers with three carriers, on real US geography
and the real weekly diesel and jet fuel prices. Built to develop and score invoice audit rules
against a known answer key.

| | |
|---|---|
| Nodes | 24,284 (958 real, 23,326 synthetic) before the audit; the runner adds 10 rules, 404 findings and 10 log entries per run |
| Edges | 49,960 before the audit |
| Seed / scale | 20250106 / 1.0 (4,000 shipments) |
| Licence | Apache-2.0 for the code; sources below are public domain |

## Sources

| Source | Publisher | Licence | Used for |
|---|---|---|---|
| [2023 Gazetteer, ZCTA](https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2023_Gazetteer/2023_Gaz_zcta_national.zip) | US Census Bureau | Public domain | `ZIP3` nodes: 896 three-digit ZIP areas, land-weighted centroids; shipment zones (contiguous US only) |
| [Weekly U.S. No 2 Diesel Retail Prices](https://www.eia.gov/dnav/pet/hist_xls/EMD_EPD2D_PTE_NUS_DPGw.xls) (EMD_EPD2D_PTE_NUS_DPG) | US Energy Information Administration | Public domain | `FuelWeek` nodes with `index: diesel`, December 2024 to June 2025; ground fuel surcharges |
| [Weekly U.S. Gulf Coast Kerosene-Type Jet Fuel Spot Price FOB](https://www.eia.gov/dnav/pet/hist_xls/EER_EPJK_PF4_RGC_DPGw.xls) (EER_EPJK_PF4_RGC_DPG) | US Energy Information Administration | Public domain | `FuelWeek` nodes with `index: jet`, same weeks; air (2DAY, OVERNIGHT) fuel surcharges. EIA dates each week on the Friday it ends; it is filed under that week's Monday |

Checksums of what was fetched are written to `data/raw/SOURCES.json`.

### Licence and attribution

All three sources are works of the US federal government and are in the public
domain (17 U.S.C. §105). No licence or permission is needed to use or
redistribute them. Each publisher asks for a citation, given here:

> Source: U.S. Energy Information Administration, Weekly U.S. No 2 Diesel
> Retail Prices (series EMD_EPD2D_PTE_NUS_DPG), retrieved October 2026.

> Source: U.S. Energy Information Administration, Weekly U.S. Gulf Coast
> Kerosene-Type Jet Fuel Spot Price FOB (series EER_EPJK_PF4_RGC_DPG), retrieved
> October 2026.

> Source: U.S. Census Bureau, 2023 Gazetteer Files, ZIP Code Tabulation Areas.
> ZIP3 centroids, land areas and shipping zones are this repository's own
> estimates derived from it, not Census Bureau figures.

Neither publisher endorses this repository. The EIA logo is a registered
trademark and is not used here. Conclusions drawn from this graph are the
responsibility of whoever draws them.

## What is generated

Everything else: carriers, services, rate cards, shippers, facilities,
contracts and their terms, shipments, tracking events, invoices and invoice
lines. Names are coined. Rates follow the shape of parcel rate cards (zone by
weight band, a multiple per service), discounts and accessorial prices are drawn
from plausible ranges, and the fuel tables follow the usual form (a base
percentage at a base fuel price plus a step per $0.10), one on diesel for
ground and one on jet fuel for air. None of it describes
a real carrier, shipper or contract.

## Seeded errors

About 9% of shipments carry exactly one error, cycling through nine types;
separately, 6% of shipments are delivered late and, for guaranteed services, 60%
of those are not refunded. Every error is in `data/generated/answer_key.csv`
with the rule that should catch it and the overcharge.

| Error | Count (seed 20250106) |
|---|---:|
| Base rate wrong | 47 |
| Discount missed | 48 |
| Zone wrong | 39 |
| Weight above billable | 44 |
| Accessorial not in contract | 47 |
| Accessorial above contract price | 28 |
| Accessorial without cause | 25 |
| Duplicate billing | 47 |
| Fuel percentage above table | 47 |
| Late guaranteed delivery not refunded | 32 |

## Simplifications

- Parcel only; LTL freight bills are issue #8.
- Contiguous US only. The 12 ZIP3 areas in Alaska, Hawaii, Puerto Rico, the
  Virgin Islands and Guam are in the graph with `contiguous: false` but host no
  facility and receive no shipment: carriers price them on separate zone
  charts, often with no ground service, so distance bands would misprice them.
- ZIP3 areas are built from Census ZCTAs, which approximate ZIP codes; PO-box-only
  and single-organisation ZIP codes have no ZCTA and are not represented.
- Fuel surcharge uses the index price of the shipment's own week (carriers
  often lag it by one or two weeks) and applies to the base charge only. Both
  tables step 0.25 points per $0.10; real air tables often step differently.
- Air fuel uses the Gulf Coast jet fuel spot price, the index carriers commonly
  cite; a carrier may use another jet fuel series.
- Zones are distance bands chosen for this repo, not any carrier's chart.
- An overcharge counts the flagged line only; fuel charged on an inflated base
  is not added to it.
- One error per shipment, so every finding has one cause.

## Intended use

Developing and testing audit rules, demonstrating graph-based invoice audit,
and as a template for loading a client's real invoices, contracts and shipment
data. Not for estimating real carrier billing error rates.
