# Action plan: Harbor Home Goods

> Example output of `python -m audit.report` (seed 20250106, scale 1.0). The dispute files it names are written to `reports/`, which is not committed.

Generated from the freight-audit-kg graph after an audit run. The carriers, contracts and invoices in this repository are synthetic; see DATASET_CARD.md.

## Summary

| | |
|---|---:|
| Invoice lines audited | 4,888 |
| Lines approved | 4,686 |
| Lines flagged | 191 |
| Credits already received | 11 |
| Billed (net of credits) | $83,825.35 |
| **Recoverable** | **$3,366.20** (4.0% of billed) |

## 1. Recoverable now

Every finding below is a claim with its evidence: the line, the amount the contract supports, and the clause and page. Dispute files, one per carrier, next to this report:

- `claims-harbor-kestrel-parcel.csv`
- `claims-harbor-meridian-express.csv`

| Carrier | Claims | Recoverable |
|---|---:|---:|
| Meridian Express | 87 | $1,811.83 |
| Kestrel Parcel | 104 | $1,554.37 |

Largest five:

| Carrier | Tracking | Rule | Billed | Contract supports | Recoverable | Clause |
|---|---|---|---:|---:|---:|---|
| Meridian Express | MX000002568 | Guaranteed shipment delivered late and not refunded | $197.02 | $0.00 | $197.02 | 6.1 (p. 7) |
| Meridian Express | MX000003313 | Shipment billed more than once | $192.44 | $0.00 | $192.44 | none in contract |
| Meridian Express | MX000003019 | Guaranteed shipment delivered late and not refunded | $187.33 | $0.00 | $187.33 | 6.1 (p. 7) |
| Kestrel Parcel | KP000001379 | Guaranteed shipment delivered late and not refunded | $182.01 | $0.00 | $182.01 | 6.1 (p. 7) |
| Meridian Express | MX000001302 | Guaranteed shipment delivered late and not refunded | $128.35 | $0.00 | $128.35 | 6.1 (p. 7) |

## 2. Contract issues

- **Contract discount not applied**: 19 lines, $188.01 (Kestrel Parcel 11, Meridian Express 8). Ask the carrier to confirm the discount is loaded against every account number and service.
- **Accessorial the contract does not provide for**: 19 lines, $118.55 (Kestrel Parcel 11, Meridian Express 8). Have the carrier remove them from the account, and name them as excluded at renewal.
- **Billed zone differs from the shipment's zone**: 22 lines, $102.65 (Kestrel Parcel 13, Meridian Express 9). Ask for the zone chart used and the origin it was applied from.
- **Base rate differs from the contract**: 22 lines, $47.45 (Kestrel Parcel 11, Meridian Express 11). Ask the carrier to confirm the rate card and effective date loaded for this account.
- **Accessorial billed above the contract price**: 12 lines, $31.47 (Meridian Express 7, Kestrel Parcel 5). Ask the carrier to load the contract accessorial table.
- **Fuel surcharge above the contract table**: 22 lines, $18.32 (Kestrel Parcel 13, Meridian Express 9). Ask which fuel index week and table the carrier applies.

## 3. Process issues

- **Guaranteed shipment delivered late and not refunded**: 20 lines, $1,638.84 (Meridian Express 11, Kestrel Parcel 9). Claim them within the carrier's window; the tracking scans are the evidence.
- **Shipment billed more than once**: 22 lines, $802.18 (Kestrel Parcel 13, Meridian Express 9). Block payment of a tracking number already paid.
- **Billed weight above the billable weight**: 20 lines, $362.02 (Kestrel Parcel 12, Meridian Express 8). Capture weight and dimensions at packing so carrier adjustments can be disputed with evidence.
- **Accessorial billed without the condition that triggers it**: 13 lines, $56.71 (Meridian Express 7, Kestrel Parcel 6). Keep address type and signature requests on the order and pass them to the label, so a residential or signature fee can be checked against it.

