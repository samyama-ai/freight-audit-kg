"""The real layer: 3-digit ZIP areas and the weekly diesel and jet fuel prices.

ZIP3 areas come from the Census ZCTA gazetteer. Each ZCTA carries an interior
point and a land area; a ZIP3's centroid is the land-area-weighted mean of its
ZCTAs' points. Parcel carriers draw zones on the distance between origin and
destination ZIP3, so that centroid is what zones are computed from.

The diesel price is the EIA weekly US retail average, dated on the Monday of each
week. The jet fuel price is the EIA weekly US Gulf Coast spot price, dated on the
Friday the week ends; it is filed under that week's Monday so both indexes share
one calendar.
"""
from __future__ import annotations

import csv
import io
import math
import zipfile
from datetime import date, timedelta
from pathlib import Path

from etl.download_data import EIA_JET_URL, EIA_URL, RAW_DIR, ZCTA_URL
from etl.helpers import REAL, node

# Diesel weeks loaded into the graph. The generated quarter sits inside this.
FUEL_FROM = date(2024, 12, 1)
FUEL_TO = date(2025, 6, 30)


def read_zcta_rows(raw_dir: Path = RAW_DIR) -> list[dict]:
    with zipfile.ZipFile(raw_dir / "gaz_zcta.zip") as zf:
        name = next(n for n in zf.namelist() if n.endswith(".txt"))
        text = zf.read(name).decode("utf-8")
    return parse_zcta(text)


def parse_zcta(text: str) -> list[dict]:
    """Rows of the gazetteer as dicts. Header names carry trailing spaces."""
    reader = csv.reader(io.StringIO(text), delimiter="\t")
    header = [h.strip() for h in next(reader)]
    rows = []
    for raw in reader:
        if not raw:
            continue
        row = dict(zip(header, (v.strip() for v in raw), strict=False))
        rows.append({
            "zcta": row["GEOID"],
            "land_m2": int(row["ALAND"]),
            "lat": float(row["INTPTLAT"]),
            "lon": float(row["INTPTLONG"]),
        })
    return rows


def zip3_areas(zcta_rows: list[dict]) -> dict[str, dict]:
    """ZIP3 -> centroid, ZCTA count and land area.

    A ZCTA with no land area (some water-only ones) still counts but carries
    no weight; a ZIP3 made only of those falls back to an unweighted mean.
    """
    acc: dict[str, dict] = {}
    for r in zcta_rows:
        z3 = r["zcta"][:3]
        a = acc.setdefault(z3, {"w": 0, "lat": 0.0, "lon": 0.0, "n": 0,
                                "lat_u": 0.0, "lon_u": 0.0})
        a["w"] += r["land_m2"]
        a["lat"] += r["lat"] * r["land_m2"]
        a["lon"] += r["lon"] * r["land_m2"]
        a["lat_u"] += r["lat"]
        a["lon_u"] += r["lon"]
        a["n"] += 1
    out = {}
    for z3, a in sorted(acc.items()):
        if a["w"] > 0:
            lat, lon = a["lat"] / a["w"], a["lon"] / a["w"]
        else:
            lat, lon = a["lat_u"] / a["n"], a["lon_u"] / a["n"]
        out[z3] = {"lat": round(lat, 5), "lon": round(lon, 5), "zcta_count": a["n"],
                   "land_km2": round(a["w"] / 1e6, 1)}
    return out


FUEL_SOURCES = {"diesel": EIA_URL, "jet": EIA_JET_URL}


def read_diesel(raw_dir: Path = RAW_DIR) -> list[tuple[date, float]]:
    return read_eia_weekly(raw_dir / "eia_diesel_weekly.xls")


def read_jet(raw_dir: Path = RAW_DIR) -> list[tuple[date, float]]:
    """Jet fuel weeks, moved from the Friday they end on to their Monday."""
    return [(d - timedelta(days=d.weekday()), p)
            for d, p in read_eia_weekly(raw_dir / "eia_jet_weekly.xls")]


def read_eia_weekly(path: Path) -> list[tuple[date, float]]:
    import xlrd

    book = xlrd.open_workbook(str(path))
    sheet = book.sheet_by_name("Data 1")
    out = []
    for i in range(sheet.nrows):
        when, price = sheet.row_values(i)[:2]
        if isinstance(when, float) and isinstance(price, float):
            out.append((xlrd.xldate_as_datetime(when, book.datemode).date(), price))
    return out


def miles(a: dict, b: dict) -> float:
    """Great-circle distance in statute miles."""
    lat1, lon1, lat2, lon2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 3958.8 * 2 * math.asin(math.sqrt(h))


# ZIP3 prefixes outside the contiguous US: Puerto Rico and the Virgin Islands
# (006-009), Hawaii (967-968), Guam (969), Alaska (995-999). Carriers price these
# on separate zone charts, often with no ground service, so distance bands do
# not apply. They stay in the graph as real areas but never host a facility or
# receive a shipment.
NONCONTIGUOUS_ZIP3 = frozenset({"006", "007", "008", "009", "967", "968", "969",
                                "995", "996", "997", "998", "999"})


def is_contiguous(zip3: str) -> bool:
    return zip3 not in NONCONTIGUOUS_ZIP3


# Upper bound (miles) of each zone. Parcel zone charts band the distance between
# origin and destination ZIP3 the same way; the cut points here are this repo's,
# not any carrier's.
ZONE_BANDS = [(150, 2), (300, 3), (600, 4), (1000, 5), (1400, 6), (1800, 7)]


def zone_for(distance_miles: float) -> int:
    for upper, zone in ZONE_BANDS:
        if distance_miles <= upper:
            return zone
    return 8


def build(raw_dir: Path = RAW_DIR, zcta_rows=None, diesel=None, jet=None):
    """Real nodes. Returns (nodes, areas, weeks).

    `areas` is ZIP3 -> centroid dict, `weeks` maps each fuel index ("diesel",
    "jet") to a sorted list of (monday, price) inside FUEL_FROM..FUEL_TO; both
    are handed to the generator.
    """
    zcta_rows = zcta_rows if zcta_rows is not None else read_zcta_rows(raw_dir)
    diesel = diesel if diesel is not None else read_diesel(raw_dir)
    jet = jet if jet is not None else read_jet(raw_dir)
    areas = zip3_areas(zcta_rows)
    nodes = [
        node("ZIP3", f"zip3:{z3}", REAL, ZCTA_URL, zip3=z3, lat=a["lat"], lon=a["lon"],
             zcta_count=a["zcta_count"], land_km2=a["land_km2"],
             contiguous=is_contiguous(z3))
        for z3, a in areas.items()
    ]
    weeks = {index: sorted((d, p) for d, p in series if FUEL_FROM <= d <= FUEL_TO)
             for index, series in (("diesel", diesel), ("jet", jet))}
    for index, series in weeks.items():
        for monday, price in series:
            nodes.append(node(
                "FuelWeek", f"fuel:{index}:{monday.isoformat()}", REAL, FUEL_SOURCES[index],
                index=index,
                week_start=monday.isoformat(),
                week_end=(monday + timedelta(days=6)).isoformat(),
                usd_per_gal=price,
                price_milli=int(round(price * 1000)),
            ))
    return nodes, areas, weeks
