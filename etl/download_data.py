"""Download the three public sources into data/raw/.

Both are US federal works in the public domain:

* US Census Bureau, 2023 Gazetteer, ZIP Code Tabulation Areas: every ZCTA with
  its land area and an interior point. Rolled up to 3-digit ZIP areas, it gives
  the geography that parcel zones are drawn on.
* US Energy Information Administration, weekly retail price of No. 2 diesel,
  US average: the index ground parcel and LTL fuel surcharges are pegged to.
* US Energy Information Administration, weekly US Gulf Coast kerosene-type jet
  fuel spot price: the index air (2DAY, OVERNIGHT) fuel surcharges are pegged to.

The SHA-256 of what was fetched is written to data/raw/SOURCES.json, so a later
run can tell when a source changed underneath it.

Usage:
    python -m etl.download_data            # fetch what is missing
    python -m etl.download_data --force    # fetch everything again
"""
from __future__ import annotations

import hashlib
import json
import urllib.request
from pathlib import Path

import click

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"

SOURCES = {
    "gaz_zcta.zip": {
        "url": "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/"
               "2023_Gazetteer/2023_Gaz_zcta_national.zip",
        "publisher": "US Census Bureau, 2023 Gazetteer Files (ZCTA)",
        "licence": "Public domain (US federal work)",
        "citation": "Source: U.S. Census Bureau, 2023 Gazetteer Files, ZIP Code "
                    "Tabulation Areas (ZIP3 aggregates are this repository's estimates)",
    },
    "eia_diesel_weekly.xls": {
        "url": "https://www.eia.gov/dnav/pet/hist_xls/EMD_EPD2D_PTE_NUS_DPGw.xls",
        "publisher": "US Energy Information Administration, Weekly U.S. No 2 "
                     "Diesel Retail Prices (series EMD_EPD2D_PTE_NUS_DPG)",
        "licence": "Public domain (US federal work)",
        "citation": "Source: U.S. Energy Information Administration, Weekly U.S. No 2 "
                    "Diesel Retail Prices (EMD_EPD2D_PTE_NUS_DPG)",
    },
    "eia_jet_weekly.xls": {
        "url": "https://www.eia.gov/dnav/pet/hist_xls/EER_EPJK_PF4_RGC_DPGw.xls",
        "publisher": "US Energy Information Administration, Weekly U.S. Gulf Coast "
                     "Kerosene-Type Jet Fuel Spot Price FOB (series EER_EPJK_PF4_RGC_DPG)",
        "licence": "Public domain (US federal work)",
        "citation": "Source: U.S. Energy Information Administration, Weekly U.S. Gulf Coast "
                    "Kerosene-Type Jet Fuel Spot Price FOB (EER_EPJK_PF4_RGC_DPG)",
    },
}

ZCTA_URL = SOURCES["gaz_zcta.zip"]["url"]
EIA_URL = SOURCES["eia_diesel_weekly.xls"]["url"]
EIA_JET_URL = SOURCES["eia_jet_weekly.xls"]["url"]


def missing(raw_dir: Path = RAW_DIR) -> list[str]:
    return [name for name in SOURCES if not (raw_dir / name).exists()]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "freight-audit-kg/0.1"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        body = resp.read()
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(body)
    tmp.replace(dest)


def download_all(force: bool = False, raw_dir: Path = RAW_DIR, echo=print) -> dict:
    raw_dir.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for name, meta in SOURCES.items():
        dest = raw_dir / name
        if force or not dest.exists():
            echo(f"[download] {name} <- {meta['url']}")
            fetch(meta["url"], dest)
        else:
            echo(f"[download] {name} present, kept")
        manifest[name] = {**meta, "sha256": sha256(dest), "bytes": dest.stat().st_size}
    (raw_dir / "SOURCES.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


@click.command()
@click.option("--force", is_flag=True, help="Fetch every source again.")
def main(force):
    download_all(force, echo=click.echo)
    click.echo(f"[download] sources in {RAW_DIR}, checksums in SOURCES.json")


if __name__ == "__main__":
    main()
