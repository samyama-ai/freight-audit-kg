"""A small real-shaped stand-in for data/raw/, so tests run without a download.

Real ZIP3 prefixes at roughly their real coordinates; ZCTA counts are made up.
Four contiguous ones are dense enough (>= 40 ZCTAs) to host a facility;
Honolulu and Anchorage are too but are outside the contiguous US. Diesel and jet
fuel prices are plausible weekly series, not EIA's.
"""
from datetime import date, timedelta

ZIP3S = [  # zip3, lat, lon, zcta count
    ("100", 40.78, -73.97, 45), ("606", 41.85, -87.65, 48), ("900", 34.05, -118.25, 52),
    ("770", 29.76, -95.37, 44), ("303", 33.75, -84.39, 30), ("021", 42.36, -71.06, 25),
    ("981", 47.61, -122.33, 22), ("802", 39.74, -104.99, 18), ("331", 25.76, -80.19, 20),
    ("554", 44.98, -93.27, 15), ("850", 33.45, -112.07, 19), ("631", 38.63, -90.20, 12),
    ("972", 45.52, -122.68, 14), ("841", 40.76, -111.89, 9), ("282", 35.23, -80.84, 16),
    ("968", 21.31, -157.86, 41), ("995", 61.22, -149.90, 41),  # never used by shipments
]


def zcta_rows() -> list[dict]:
    rows = []
    for z3, lat, lon, n in ZIP3S:
        for i in range(n):
            rows.append({"zcta": f"{z3}{i:02d}", "land_m2": 1_000_000 + 37_000 * i,
                         "lat": lat + 0.01 * (i % 5), "lon": lon - 0.01 * (i % 7)})
    return rows


def jet() -> list[tuple[date, float]]:
    """Monday-dated, as real_layer.read_jet returns them."""
    out, d, i = [], date(2024, 11, 4), 0
    while d <= date(2025, 7, 28):
        out.append((d, round(2.10 + 0.04 * ((i * 5) % 7) - 0.03 * (i % 3), 3)))
        d += timedelta(days=7)
        i += 1
    return out


def diesel() -> list[tuple[date, float]]:
    out, d, i = [], date(2024, 11, 4), 0
    while d <= date(2025, 7, 28):
        out.append((d, round(3.52 + 0.035 * ((i * 7) % 9) - 0.02 * (i % 4), 3)))
        d += timedelta(days=7)
        i += 1
    return out
