"""Checks for the parts that are easy to get wrong.

    python -m pytest

The database tests build a tiny made-up county in a separate database called icing_test and delete
it afterwards, so they never touch the real one. They use the same ICING_DB setting as the programs.
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import psycopg
import pytest
from psycopg.conninfo import make_conninfo

PROJECT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(PROJECT), str(PROJECT / "research")]

import api                 # noqa: E402
import between_stations    # noqa: E402
import crashes             # noqa: E402
import export_site         # noqa: E402
import load_map            # noqa: E402
import update              # noqa: E402
import weather             # noqa: E402

RULE, WHOLE_MAP, CRASHES = (json.loads((PROJECT / "research" / name).read_text(encoding="utf-8"))
                            for name in ("rule_results.json", "between_stations.json", "crashes.json"))
WHOLE_MAP = WHOLE_MAP["far"]
PAGE = (PROJECT / "tests" / "hourly_page.html").read_text(encoding="utf-8")
HOUR = datetime(2026, 1, 10, 12, tzinfo=timezone.utc)
CENTRE = (520000, 6520000)    # the middle of the made-up county, in metres


# READING THE WEATHER PAGE

def test_page_is_read_with_the_right_columns():
    shown, rows = weather.read_table(PAGE)
    station = {row[0]: row[1:] for row in rows}
    assert shown == "08.12.2026 23:00"
    assert station["Tartu-Tõravere"] == ["-0.4", "98", "3.2", "0.2", "nõrk lumi"]    # air, humidity, wind, rain, weather
    assert station["Tartu"] == ["0.2", "", "", "", ""]                               # this station has a thermometer only


def test_page_for_another_hour_is_refused(monkeypatch):
    monkeypatch.setattr(weather, "download", lambda url: PAGE.encode())
    assert len(weather.read_hour(datetime(2026, 12, 8, 21, tzinfo=timezone.utc))) == 5    # 23:00 in Estonia
    with pytest.raises(ValueError):
        weather.read_hour(datetime(2026, 12, 8, 23, tzinfo=timezone.utc))


def test_only_missing_hours_are_downloaded(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(weather, "FOLDER", tmp_path)
    monkeypatch.setattr(weather, "WAIT_SECONDS", 0)
    monkeypatch.setattr(weather, "save_stations", lambda: None)
    monkeypatch.setattr(weather, "read_hour", lambda hour: asked.append(hour) or [["Somewhere", "1.0", "", "", "", ""]])
    weather.collect(HOUR, HOUR + timedelta(hours=3))
    weather.collect(HOUR, HOUR + timedelta(hours=5))
    assert len(asked) == 6 and len(set(asked)) == 6
    # In October one local hour comes twice but has one page, so it is asked for once. The newest hour comes first.
    asked.clear()
    weather.collect(datetime(2025, 10, 26, 0, tzinfo=timezone.utc), datetime(2025, 10, 26, 2, tzinfo=timezone.utc))
    assert [hour.hour for hour in asked] == [2, 0]


def test_hours_that_were_read_too_early_are_read_again(monkeypatch, tmp_path):
    """Some stations report late, and nobody knows when the next run comes. It can be a whole night later."""
    asked = []
    monkeypatch.setattr(weather, "FOLDER", tmp_path)
    monkeypatch.setattr(weather, "WAIT_SECONDS", 0)
    monkeypatch.setattr(weather, "save_stations", lambda: None)
    monkeypatch.setattr(weather, "read_hour", lambda hour: asked.append(hour) or [["Somewhere", "1.0", "", "", "", ""]])
    weather.collect(HOUR, HOUR + timedelta(hours=5))    # 12:00 to 17:00
    saved = (HOUR + timedelta(hours=5, minutes=20)).timestamp()
    os.utime(weather.day_file(HOUR), (saved, saved))     # as if that had happened at 17:20
    asked.clear()
    weather.collect(HOUR, HOUR + timedelta(hours=6))
    assert [hour.hour for hour in asked] == [18, 17, 16, 15]
    asked.clear()
    weather.collect(HOUR, HOUR + timedelta(hours=6))
    assert not asked


def test_a_broken_weather_site_does_not_stop_the_update(monkeypatch, tmp_path):
    """The program runs unattended every hour. It must finish with the weather that it has and try again later."""
    asked = []

    def no_answer(url):
        asked.append(url)
        raise OSError("no answer")

    monkeypatch.setattr(weather, "FOLDER", tmp_path)
    monkeypatch.setattr(weather, "WAIT_SECONDS", 0)
    monkeypatch.setattr(weather, "download", no_answer)
    with pytest.raises(OSError):
        weather.collect(HOUR, HOUR + timedelta(hours=9))    # the very first run cannot do without the list of stations
    weather.write_csv(tmp_path / "stations.csv", ["station_name", "longitude", "latitude"], [["Jõhvi", "27.4", "59.3"]])
    asked.clear()
    weather.collect(HOUR, HOUR + timedelta(hours=9))
    assert len(asked) == 1 + weather.GIVE_UP_AFTER          # the list of stations and three hours, not all ten
    # A page that shows another hour is an answer too, so the program goes on to the older hours but saves nothing.
    asked.clear()
    monkeypatch.setattr(weather, "download", lambda url: asked.append(url) or PAGE.encode())
    weather.collect(HOUR, HOUR + timedelta(hours=9))
    assert len(asked) == 1 + 10
    assert [path.name for path in tmp_path.iterdir()] == ["stations.csv"]


def test_hours_are_chosen_by_days_or_dates():
    first, last = weather.chosen_hours(["31"])
    assert last - first == timedelta(days=31) and last <= datetime.now(timezone.utc) < last + timedelta(hours=2)
    first, last = weather.chosen_hours(["2026-12-05", "2026-12-09"])
    assert (first.isoformat(), last.isoformat()) == ("2026-12-05T00:00:00+00:00", "2026-12-09T23:00:00+00:00")


# THE MAP AND THE RULE

@pytest.fixture(scope="session")
def database():
    with psycopg.connect(load_map.DATABASE, autocommit=True) as server:
        server.execute("DROP DATABASE IF EXISTS icing_test")
        server.execute("CREATE DATABASE icing_test")
    with psycopg.connect(make_conninfo(load_map.DATABASE, dbname="icing_test")) as connection:
        load_map.run_sql(connection, "01_tables.sql")
        connection.execute("""
            INSERT INTO icing.county (county_name, geom)
            VALUES ('Test maakond', ST_Multi(ST_MakeEnvelope(500000, 6500000, 540000, 6540000, 3301)));
            INSERT INTO icing.road_class VALUES (5112, 'trunk');
            INSERT INTO icing.road_segment (osm_id, class_code, road_number, is_bridge, geom) VALUES
                (1, 5112, '1', FALSE, ST_GeomFromText('LINESTRING(505000 6520000, 535000 6520000)', 3301)),   -- inside
                (2, 5112, '2', FALSE, ST_GeomFromText('LINESTRING(530000 6510000, 560000 6510000)', 3301)),   -- leaves the county
                (3, 5112, '3', FALSE, ST_GeomFromText('LINESTRING(545000 6530000, 550000 6530000)', 3301)),   -- abroad
                (4, 5112, '4', TRUE,  ST_GeomFromText('LINESTRING(540010 6515000, 540030 6515000)', 3301))    -- bridge on the shore
        """)
        load_map.run_sql(connection, "02_grid.sql")
        load_map.run_sql(connection, "03_rule.sql")
        yield connection
        connection.rollback()
    with psycopg.connect(load_map.DATABASE, autocommit=True) as server:
        server.execute("DROP DATABASE icing_test")


def test_roads_are_cut_without_losing_length(database):
    length = dict(database.execute("SELECT osm_id, SUM(length_m) FROM icing.road_part GROUP BY osm_id").fetchall())
    assert length[1] == pytest.approx(30000)
    assert length[2] == pytest.approx(10000, abs=3000)    # only the parts whose midpoint is in the county
    assert length[4] == pytest.approx(20)
    assert 3 not in length
    assert database.execute("SELECT MAX(length_m) FROM icing.road_part").fetchone()[0] <= 6000    # a hexagon is 6 km across
    assert database.execute("SELECT COUNT(*) FROM icing.road_segment").fetchone()[0] == 3


def test_sql_uses_the_formula_from_the_research(database):
    formula = RULE["formula"]
    for air, mean in ((0, 0), (-1.5, 2), (1, -6), (30, 30), (-35, -30)):
        expected = 1 / (1 + 2.718281828459045 ** -(formula["constant"] + formula["air"] * air + formula["mean_72h"] * mean))
        assert database.execute("SELECT icing.road_freezing_chance(%s, %s)", (air, mean)).fetchone()[0] == pytest.approx(expected)


def add_stations(database, stations, known_hours=72):
    """Put stations around the centre and work out the hour.

    A station is (kilometres east, air temperature, rain in the last hours, newest first). More numbers
    can follow: how many hours ago its weather sensor reported freezing rain.
    """
    for i, (east_km, air, rain, *freezing) in enumerate(stations):
        station = database.execute("""
            INSERT INTO icing.weather_station (station_name, longitude, latitude)
            SELECT %s, ST_X(place), ST_Y(place)
            FROM ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 3301), 4326) AS place RETURNING station_id""",
            (f"Station {i}", CENTRE[0] + 1000 * east_km, CENTRE[1])).fetchone()[0]
        for hours_ago in range(known_hours + 1):
            database.execute("INSERT INTO icing.observation VALUES (%s, %s, %s, %s, %s)",
                             (station, HOUR - timedelta(hours=hours_ago), air, rain[hours_ago] if hours_ago < len(rain) else None,
                              hours_ago in freezing))
    database.execute("SELECT icing.calculate_hour(%s)", (HOUR,))


def estimate(database, stations, known_hours=72):
    """What the rule says about the centre when these are the only stations."""
    with database.transaction(force_rollback=True):
        add_stations(database, stations, known_hours)
        row = database.execute("""SELECT condition, air_temp_c, is_wet, thermometer_distance_m, gauge_distance_m
                                  FROM icing.estimate(ST_SetSRID(ST_MakePoint(%s, %s), 3301), %s)""", (*CENTRE, HOUR)).fetchone()
        saved = database.execute("SELECT COUNT(*), COUNT(DISTINCT cell_id) FROM icing.cell_condition").fetchone()
        assert saved == database.execute("SELECT COUNT(*), COUNT(*) FROM icing.grid_cell").fetchone()    # one row per hexagon
        return row


WET, DRY, NO_GAUGE = (0.2, 0, 0), (0, 0, 0), (None, None, None)
DRY_DAY, WET_LAST_NIGHT = (0,) * 24, (0,) * 10 + (0.2,) + (0,) * 13    # 24 hours without rain, and with rain ten hours ago


@pytest.mark.parametrize("air, rain, expected", [
    (-1, WET, "likely"), (-15, WET, "likely"), (0.8, WET, "possible"), (3, WET, "no sign"),
    (-5, DRY, "cold and dry"), (5, DRY, "no sign"),
    (-1, (0, None, 0), "no data"),        # two known hours without rain are not enough to say "dry"
    (-1, (None, 0.1, None), "likely"),    # one known hour with rain is enough to say "wet"
    (-5, WET_LAST_NIGHT, "old ice"), (5, WET_LAST_NIGHT, "no sign"), (-5, DRY_DAY, "cold and dry"),
    (-5, (*DRY_DAY, 0.2), "cold and dry"),    # rain 24 hours ago no longer counts
    (-5, (0,) * 23 + (0.2,), "old ice"),      # 23 hours ago it does
])
def test_conditions(database, air, rain, expected):
    assert estimate(database, [(1, air, rain)])[0] == expected


def test_reported_freezing_rain_counts_even_if_the_gauge_is_dry(database):
    assert estimate(database, [(1, -1, DRY, 2)])[0] == "likely"          # reported two hours ago
    assert estimate(database, [(1, -1, DRY, 3)])[0] == "old ice"         # reported three hours ago
    assert estimate(database, [(1, -1, DRY, 24)])[0] == "cold and dry"
    assert estimate(database, [(1, -1, NO_GAUGE)])[0] == "no data"       # a sensor without reports cannot replace the gauge


def test_near_thermometers_count_more(database):
    # Weights 1/10² and 1/20² are 4 to 1, so 0 °C and 3 °C give 0.6 °C.
    assert estimate(database, [(10, 0, DRY), (-20, 3, DRY)])[1] == pytest.approx(0.6, abs=0.001)


def test_only_five_thermometers_are_used(database):
    stations = [(km, 1, DRY) for km in (5, 6, 7, 8, 9)] + [(10, 30, DRY)]
    assert estimate(database, stations)[1] == pytest.approx(1)


def test_rain_gauges_vote(database):
    assert estimate(database, [(4, 0, WET), (10, 0, DRY), (-10, 0, DRY)])[2] is True      # 0.25 against 0.20
    assert estimate(database, [(12, 0, WET), (10, 0, DRY), (-10, 0, DRY)])[2] is False    # 0.08 against 0.20


def test_far_or_unknown_stations_give_no_data(database):
    assert estimate(database, [(1, -1, NO_GAUGE), (31, -1, WET)])[0] == "no data"
    assert estimate(database, [(1, -1, NO_GAUGE), (29, -1, WET)])[0] == "likely"
    assert estimate(database, [(1, -1, WET)], known_hours=53)[0] == "no data"    # the 72 hour mean needs 54 hours


def test_research_and_map_use_the_same_rule(database):
    """The scripts in research/ work out the rule in Python, the map in SQL. Random weather must give the same answers."""
    random = np.random.default_rng(2)
    east_km, air = random.uniform(-40, 40, 15), random.uniform(-4, 3, 15).round(1)
    kind = random.permutation([0, 1, 2, 3, 4] * 3)
    rain = (WET, DRY_DAY, WET_LAST_NIGHT, DRY, NO_GAUGE)
    wet = np.array([1, 0, 0, 0, np.nan])[kind][:, None]
    wet_day = np.array([1, 0, 1, np.nan, np.nan])[kind][:, None]    # three dry hours say nothing about the whole day
    places = CENTRE + random.uniform(-30000, 30000, (400, 2))
    with database.transaction(force_rollback=True):
        add_stations(database, [(*station, rain[i]) for *station, i in zip(east_km.tolist(), air.tolist(), kind)])
        map_says = [row[0] for row in database.execute("""
            SELECT condition FROM unnest(%s::FLOAT[], %s::FLOAT[]) WITH ORDINALITY AS place (x, y, number),
                                  LATERAL icing.estimate(ST_SetSRID(ST_MakePoint(x, y), 3301), %s)
            ORDER BY number""", (*places.T.tolist(), HOUR))]
    formula = [RULE["formula"][name] for name in ("constant", "air", "mean_72h")]
    for (x, y), condition in zip(places, map_says):
        km = np.hypot(CENTRE[0] + 1000 * east_km - x, CENTRE[1] - y) / 1000
        assert crashes.conditions(formula, km, air[:, None], air[:, None], wet, wet_day)[0] == [condition]
    assert len(set(map_says)) == 6    # every class came up


def test_research_counts_the_hours_like_the_map():
    rain, unknown = np.array([0, 0, 0.2, 0, 0, 0, np.nan, 0, 0, 0]), np.nan
    fell_in_3_hours = [unknown, unknown, 1, 1, 1, 0, unknown, unknown, unknown, 0]
    np.testing.assert_array_equal(between_stations.fell(rain, 3, 3), fell_in_3_hours)


def test_saved_weather_reaches_the_database(database, monkeypatch, tmp_path):
    monkeypatch.setattr(weather, "FOLDER", tmp_path)
    weather.write_csv(tmp_path / "stations.csv", ["station_name", "longitude", "latitude"], [["Jõhvi", "27.4", "59.3"], ["Narva", "28.1", "59.4"]])
    weather.write_csv(weather.day_file(HOUR), weather.COLUMNS, [
        ["2026-01-10T10:00Z", "Jõhvi", "-1.2", "97", "2.0", "0.0", "jäätuv vihm"],
        ["2026-01-10T11:00Z", "Jõhvi", "-1.0", "97", "2.0", "0.1", "jäätuv uduvihm"],
        ["2026-01-10T12:00Z", "Jõhvi", "-0.8", "97", "2.0", "0.4", "nõrk vihm"],
        ["2026-01-10T12:00Z", "Narva", "-0.3", "", "", "", ""],              # a thermometer only
        ["2026-01-10T12:00Z", "Somewhere", "5.0", "", "", "", ""]])         # its coordinates are not published
    with database.transaction(force_rollback=True):
        update.load(database, HOUR, HOUR)
        rows = database.execute("""SELECT station_name, air_temp_c::FLOAT, precipitation_mm::FLOAT, freezing_rain
                                   FROM icing.observation JOIN icing.weather_station USING (station_id)
                                   ORDER BY station_name, observed_at""").fetchall()
    assert rows == [("Jõhvi", -1.2, 0, True), ("Jõhvi", -1, 0.1, True), ("Jõhvi", -0.8, 0.4, False), ("Narva", -0.3, None, None)]


def test_newest_hour_waits_for_the_rain_gauges(database):
    """Right after the hour only some stations have reported. Nine of ten gauges are enough, eight are not."""
    for silent, newest in ((1, HOUR), (2, HOUR - timedelta(hours=1))):
        with database.transaction(force_rollback=True):
            add_stations(database, [(km, -1, WET) for km in range(10)])
            database.execute("DELETE FROM icing.cell_condition")
            database.execute("""UPDATE icing.observation SET precipitation_mm = NULL WHERE observed_at = %s AND station_id IN
                                (SELECT station_id FROM icing.weather_station ORDER BY station_id LIMIT %s)""", (HOUR, silent))
            update.calculate(database, HOUR - timedelta(hours=2), HOUR)
            hours = database.execute("SELECT DISTINCT observed_at FROM icing.cell_condition ORDER BY observed_at").fetchall()
            assert hours[0][0] == HOUR - timedelta(hours=2) and hours[-1][0] == newest


# THE WEBSITE AND THE API

def test_website_files_fit_together(database, monkeypatch, tmp_path):
    """The site finds hexagons and stations by their position in the files, so the files must agree."""
    monkeypatch.setattr(export_site, "DATA", tmp_path)
    (tmp_path / "days").mkdir()
    (tmp_path / "days" / "2025-01-01.json").write_text("[]")    # a day that is no longer on the site
    with database.transaction(force_rollback=True):
        add_stations(database, [(-14, -1, WET), (0, 1, NO_GAUGE), (14, 3, DRY, 1)])
        export_site.export(database)
        cells = database.execute("SELECT COUNT(*) FROM icing.grid_cell").fetchone()[0]
        database_km = dict(database.execute("SELECT condition, SUM(road_km) FROM icing.county_hour GROUP BY condition").fetchall())
    read = lambda name: json.loads((tmp_path / name).read_text(encoding="utf-8"))
    assert [path.name for path in (tmp_path / "days").iterdir()] == ["2026-01-10.json"]
    (time, conditions, air, chance, *station_values), = read("days/2026-01-10.json")
    assert [time] == [hour[0] for hour in read("hours.json")] == ["2026-01-10T12:00Z"]
    assert len(conditions) == len(air) == len(chance) == cells
    assert station_values == [[-10, 10, 30], [2, None, 0], [0, 0, 1]] and len(read("stations.json")) == 3
    site_km = {name: 0 for name in export_site.CONDITIONS}
    for position, _, road_km in read("cells.json"):
        site_km[export_site.CONDITIONS[int(conditions[position])]] += road_km
    assert len(database_km) > 1    # a warm and a cold side, so that a mix-up would show
    assert {name: road_km for name, road_km in site_km.items() if road_km} == pytest.approx(database_km, abs=0.01)
    assert {road[0] for road in read("roads.json")} == {cell[0] for cell in read("cells.json")}


def test_example_month_is_complete():
    """The website opens this month if the last 31 days had no ice or did not load, so its files must be there and agree."""
    page, app = ((PROJECT / "site" / name).read_text(encoding="utf-8") for name in ("index.html", "app.js"))
    name = re.search(r'EXAMPLE = "([^"]+)"', app)[1]
    assert f'href="?{name}" id="period-{name}"' in page
    read = lambda file: json.loads((PROJECT / "site" / name / file).read_text(encoding="utf-8"))
    assert len(read("counties.json")) == 15 and len(read("towns.json")) > 40 and read("rule.json") == RULE
    cells, hours, stations = read("cells.json"), read("hours.json"), read("stations.json")
    assert {road[0] for road in read("roads.json")} == {cell for cell, _, _ in cells}
    road_km = np.bincount([cell for cell, _, _ in cells], [km for _, _, km in cells])
    days = [hour for day in sorted((PROJECT / "site" / name / "days").iterdir()) for hour in read(f"days/{day.name}")]
    assert [hour[0] for hour in days] == [hour[0] for hour in hours]
    for (_, conditions, air, chance, *station_values), (_, *kilometres) in zip(days, hours):
        assert len(conditions) == len(air) == len(chance) == len(road_km)
        assert [len(values) for values in station_values] == [len(stations)] * 3
        assert np.bincount(np.array([*conditions], int), road_km, 6) == pytest.approx(kilometres, abs=0.6)
    assert max(likely for _, likely, *_ in hours) > 10000    # it is there to show a map full of ice


def test_workflows_start_each_other():
    """clock.yml waits for the next hour and starts website.yml, which starts the next clock. A wrong name would stop both."""
    website, clock = ((PROJECT / ".github" / "workflows" / name).read_text(encoding="utf-8") for name in ("website.yml", "clock.yml"))
    assert "gh workflow run website.yml" in clock and "gh workflow run clock.yml" in website
    assert "workflow_dispatch" in website and "workflow_dispatch" in clock
    environment = re.search(r"environment:\n +name: (\S+)", clock)[1]
    assert f'select(.name == "{environment}")' in website


def test_website_and_export_number_the_conditions_alike():
    names = re.findall(r'css: "\w+", name: "([^"]+)"', (PROJECT / "site" / "app.js").read_text(encoding="utf-8"))
    assert len(names) == len(export_site.CONDITIONS)
    assert all(condition in name.lower() for condition, name in zip(export_site.CONDITIONS, names))


def test_numbers_on_the_website_come_from_the_research():
    text = " ".join((PROJECT / "site" / "index.html").read_text(encoding="utf-8").split())
    readme = (PROJECT / "README.md").read_text(encoding="utf-8")
    percent = lambda value: f"{100 * value:.0f}%"
    assert f"frozen in {percent(WHOLE_MAP['classes']['likely']['road_frozen'])} of test hours" in text
    assert "{} to {} km away".format(*(round(km) for km in WHOLE_MAP["nearest_km"])) in text
    assert f"{WHOLE_MAP['hours']:,} hours" in text
    for title in ("Likely", "Possible", "Old ice", "Cold and dry", "No sign"):
        result = WHOLE_MAP["classes"][title.lower()]
        cells = [percent(result[column]) for column in ("road_frozen", "rain_or_snow_there", "both")]
        assert f"{title}</th><td>{'</td><td>'.join(cells)}</td>" in text and f" | {' | '.join(cells)} |" in readme
        crashes, icy = CRASHES[title.lower()]["crashes"], percent(CRASHES[title.lower()]["ice or snow"])
        assert f'<span>{title}</span><div><i style="width: {icy}"></i></div><b class="number">{icy}</b>' in text
        assert f" | {crashes:,} | {icy} |" in readme
    assert f"{CRASHES['all']['crashes']:,} winter crashes" in text
    assert f"{CRASHES['times_as_often_as_no_sign']['likely']['times']:.1f} times as frequent" in text
    day = percent(WHOLE_MAP["classes"]["old ice"]["rain_or_snow_in_24_hours_there"])
    assert f"within 24 hours in {day} of the cases" in text and f"within 24 hours in {day} of the cases" in readme
    for sentence, classes in (("it flagged {} of the crashes", "likely or possible"),
                              ("24 hours, it flags {}", "likely, possible or old ice"),
                              ("{} of the crashes on ice or snow happened in such hours", "cold and dry")):
        sentence = sentence.format(percent(CRASHES[classes]["share_of_icy_crashes"]))
        assert sentence in text and sentence in readme
    assert f"{RULE['wet_hours']:,} hours with rain or snow at {RULE['places']} Finnish places" in text
    for old, new in (("right_when_flagged", "right_when_flagged"), ("freezing_hours_caught", "freezing_hours_caught")):
        assert f"<td>{percent(RULE['old_rule'][old])}</td><td>{percent(RULE['new_rule'][new])}</td>" in text
    plain, cold = RULE["air_at_or_below_best_limit"], RULE["after_cold_spell"]
    for sentence in ("at or below +{}".format(RULE["best_limit"]),
                     "would reach {} and {}".format(*(percent(plain[key]) for key in ("right_when_flagged", "freezing_hours_caught"))),
                     "the plain limit caught {} of the frozen hours, and this rule {}".format(
                         *(percent(cold[rule]["freezing_hours_caught"]) for rule in ("air_at_or_below_best_limit", "new_rule")))):
        assert sentence in text and sentence in readme
    band = next(band for band in RULE["air_bands"] if band["from"] == 1)
    assert f"wrong in {100 * (1 - band['road_freezing']):.0f} of 100 hours" in text


def test_api_answers_agree_with_each_other():
    """Uses the real database, so it is skipped until update.py has run."""
    try:
        newest = api.find_hour(None)
    except (psycopg.Error, api.HTTPException):
        pytest.skip("no calculated hours yet")
    names = ("likely_km", "possible_km", "old_ice_km", "cold_and_dry_km", "no_sign_km", "no_data_km")
    last = api.hours(days=1)[-1]
    counties = api.counties(newest)["counties"]
    assert last["time"] == newest and len(counties) == 15
    for name in names:
        assert sum(county[name] for county in counties) == pytest.approx(last[name], abs=1)
    with pytest.raises(api.HTTPException):
        api.counties(datetime(2001, 1, 1))
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        api.read("DELETE FROM icing.observation")
