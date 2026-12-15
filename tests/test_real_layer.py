from datetime import date

from etl import real_layer
from tests import fixture_data

SAMPLE = (
    "GEOID\tALAND\tAWATER\tALAND_SQMI\tAWATER_SQMI\tINTPTLAT\tINTPTLONG                 \n"
    "10001\t1000\t0\t0.1\t0\t40.0\t-74.0\n"
    "10002\t3000\t0\t0.3\t0\t41.0\t-73.0\n"
    "60601\t0\t500\t0\t0.1\t41.9\t-87.6\n"
)


def test_parse_zcta_strips_padded_headers():
    rows = real_layer.parse_zcta(SAMPLE)
    assert [r["zcta"] for r in rows] == ["10001", "10002", "60601"]
    assert rows[1] == {"zcta": "10002", "land_m2": 3000, "lat": 41.0, "lon": -73.0}


def test_zip3_centroid_is_land_weighted_and_falls_back_for_water_only():
    areas = real_layer.zip3_areas(real_layer.parse_zcta(SAMPLE))
    assert areas["100"]["lat"] == 40.75 and areas["100"]["lon"] == -73.25
    assert areas["100"]["zcta_count"] == 2
    assert areas["606"]["lat"] == 41.9          # no land: unweighted mean


def test_zone_bands():
    assert real_layer.zone_for(0) == 2
    assert real_layer.zone_for(150) == 2
    assert real_layer.zone_for(151) == 3
    assert real_layer.zone_for(1800) == 7
    assert real_layer.zone_for(1801) == 8


def test_new_york_to_los_angeles_is_zone_8():
    ny, la = {"lat": 40.78, "lon": -73.97}, {"lat": 34.05, "lon": -118.25}
    assert 2400 < real_layer.miles(ny, la) < 2500
    assert real_layer.zone_for(real_layer.miles(ny, la)) == 8


def test_build_stamps_real_nodes_and_keeps_only_the_fuel_window():
    nodes, areas, weeks = real_layer.build(zcta_rows=fixture_data.zcta_rows(),
                                           diesel=fixture_data.diesel(),
                                           jet=fixture_data.jet())
    assert {n["provenance"] for n in nodes} == {"real"}
    assert len(areas) == len(fixture_data.ZIP3S)
    assert set(weeks) == {"diesel", "jet"}
    assert all(real_layer.FUEL_FROM <= d <= real_layer.FUEL_TO
               for series in weeks.values() for d, _ in series)
    fuel = [n for n in nodes if n["_label"] == "FuelWeek"]
    assert len(fuel) == sum(len(s) for s in weeks.values())
    assert all(isinstance(n["price_milli"], int) for n in fuel)
    assert all(date.fromisoformat(n["week_start"]).weekday() == 0 for n in fuel)
    assert {n["source"] for n in fuel if n["index"] == "jet"} == {real_layer.EIA_JET_URL}
    assert {n["source"] for n in fuel if n["index"] == "diesel"} == {real_layer.EIA_URL}


def test_noncontiguous_zip3s_are_flagged():
    nodes, _, _ = real_layer.build(zcta_rows=fixture_data.zcta_rows(),
                                   diesel=fixture_data.diesel(),
                                   jet=fixture_data.jet())
    flag = {n["zip3"]: n["contiguous"] for n in nodes if n["_label"] == "ZIP3"}
    assert flag["968"] is False and flag["995"] is False and flag["100"] is True


def test_jet_fuel_weeks_are_filed_under_their_monday(monkeypatch):
    # EIA dates the jet fuel spot week on the Friday it ends.
    monkeypatch.setattr(real_layer, "read_eia_weekly", lambda path: [(date(2025, 1, 10), 2.317)])
    assert real_layer.read_jet() == [(date(2025, 1, 6), 2.317)]
