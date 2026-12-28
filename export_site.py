"""Write the results as small files that the website reads, so the site can run without a database.

    python export_site.py                  writes the folder site/data again, up to 31 days
    python export_site.py december-2026    the same into site/december-2026, the example that stays on the site

    counties.json    name and outline of each county
    towns.json       name, population and place of each town
    stations.json    name and place of each weather station
    roads.json       hexagon, class, number, name and line of each road
    cells.json       hexagon, county and road kilometres
    hours.json       kilometres of road in each condition, hour by hour
    rule.json        a copy of research/rule_results.json
    days/DATE.json   everything about one day, loaded when a visitor opens that day
"""
import json
import shutil
import sys
from datetime import datetime, time, timedelta
from pathlib import Path

import psycopg

from load_map import DATABASE
from weather import TALLINN

HERE = Path(__file__).resolve().parent
DATA = HERE / "site" / "data"
DAYS_ON_SITE = 31
CONDITIONS = ("likely", "possible", "old ice", "cold and dry", "no sign", "no data")    # written as 0 to 5


def save(name, records):
    """One record per line keeps the files easy to read and compare."""
    path = DATA / name
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(record, ensure_ascii=False, separators=(",", ":")) for record in records]
    path.write_text("[\n" + ",\n".join(lines) + "\n]\n", encoding="utf-8", newline="\n")


def export_map(database):
    # Simplify the counties together, so that neighbours keep the same border. Tiny islands are left out.
    save("counties.json", database.execute("""
        WITH county AS (
            SELECT county_name, ST_Collect(island.geom) AS geom
            FROM icing.county CROSS JOIN LATERAL ST_Dump(geom) AS island
            WHERE ST_Area(island.geom) > 400000
            GROUP BY county_name
        ), simple AS (
            SELECT county_name, ST_SetSRID(ST_CoverageSimplify(geom, 250) OVER (), 3301) AS geom FROM county
        )
        SELECT county_name, ST_AsGeoJSON(ST_Transform(geom, 4326), 4)::JSON FROM simple ORDER BY county_name"""))
    save("towns.json", database.execute("""
        SELECT town_name, population, ROUND(ST_X(ST_Transform(geom, 4326))::NUMERIC, 4)::DOUBLE PRECISION,
               ROUND(ST_Y(ST_Transform(geom, 4326))::NUMERIC, 4)::DOUBLE PRECISION
        FROM icing.town ORDER BY population DESC"""))
    save("cells.json", database.execute("""
        WITH cell AS (SELECT cell_id, ROW_NUMBER() OVER (ORDER BY cell_id) - 1 AS position FROM icing.grid_cell)
        SELECT position, county_name, ROUND((SUM(length_m) / 1000)::NUMERIC, 3)::DOUBLE PRECISION
        FROM icing.road_part JOIN cell USING (cell_id) JOIN icing.county USING (county_id)
        GROUP BY position, county_name ORDER BY position, county_name"""))
    save("roads.json", database.execute("""
        WITH cell AS (
            SELECT cell_id, ROW_NUMBER() OVER (ORDER BY cell_id) - 1 AS position FROM icing.grid_cell
        ), line AS (
            SELECT position, REPLACE(class_name, '_link', '') AS class_name, road_number, road_name,
                   ST_LineMerge(ST_Collect(road_part.geom)) AS geom
            FROM icing.road_part JOIN cell USING (cell_id)
            JOIN icing.road_segment USING (osm_id) JOIN icing.road_class USING (class_code)
            GROUP BY 1, 2, 3, 4
        )
        SELECT position, class_name, road_number, road_name,
               ST_AsGeoJSON(ST_Transform(ST_SimplifyPreserveTopology(geom, 20), 4326), 5)::JSON
        FROM line ORDER BY position, class_name, road_number, road_name"""))
    shutil.copyfile(HERE / "research" / "rule_results.json", DATA / "rule.json")


def export_weather(database):
    hours = [hour for (hour,) in database.execute("""
        SELECT DISTINCT observed_at FROM icing.cell_condition
        WHERE observed_at > (SELECT MAX(observed_at) FROM icing.cell_condition) - %s""", (timedelta(days=DAYS_ON_SITE),))]
    save("stations.json", database.execute("""
        SELECT station_name, ROUND(longitude::NUMERIC, 4)::DOUBLE PRECISION, ROUND(latitude::NUMERIC, 4)::DOUBLE PRECISION
        FROM icing.weather_station WHERE station_id IN (SELECT station_id FROM icing.station_condition)
        ORDER BY station_id"""))
    kilometres = ", ".join(f"ROUND(COALESCE(SUM(road_km) FILTER (WHERE condition = '{name}'), 0))::INTEGER" for name in CONDITIONS)
    save("hours.json", database.execute(f"""
        SELECT TO_CHAR(observed_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI"Z"'), {kilometres}
        FROM icing.county_hour
        WHERE observed_at >= %s
        GROUP BY observed_at ORDER BY observed_at""", (min(hours),)))

    days = {hour.astimezone(TALLINN).date() for hour in hours}
    for day in days:
        start, end = (datetime.combine(date, time(), TALLINN) for date in (day, day + timedelta(days=1)))
        save(f"days/{day}.json", database.execute("""
            WITH cell_hour AS (
                SELECT observed_at,
                       STRING_AGG((ARRAY_POSITION(%s::TEXT[], condition) - 1)::TEXT, '' ORDER BY cell_id) AS conditions,
                       ARRAY_AGG(ROUND(air_temp_c * 10)::INTEGER ORDER BY cell_id) AS air,
                       ARRAY_AGG(ROUND(road_freezing_chance * 100)::INTEGER ORDER BY cell_id) AS chance
                FROM icing.cell_condition
                WHERE observed_at >= %s AND observed_at < %s
                GROUP BY observed_at
            ), station_hour AS (
                SELECT cell_hour.observed_at,
                       ARRAY_AGG(ROUND(air_temp_c * 10)::INTEGER ORDER BY station_id) AS air,
                       ARRAY_AGG(ROUND(precipitation_3h_mm * 10)::INTEGER ORDER BY station_id) AS rain,
                       ARRAY_AGG((freezing_rain_3h IS TRUE)::INTEGER ORDER BY station_id) AS freezing
                FROM cell_hour
                CROSS JOIN (SELECT DISTINCT station_id FROM icing.station_condition) AS station
                LEFT JOIN icing.station_condition USING (observed_at, station_id)
                GROUP BY cell_hour.observed_at
            )
            SELECT TO_CHAR(observed_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI"Z"'),
                   conditions, cell_hour.air, chance, station_hour.air, rain, freezing
            FROM cell_hour JOIN station_hour USING (observed_at) ORDER BY observed_at""", (list(CONDITIONS), start, end)))
    for path in (DATA / "days").iterdir():
        if path.stem not in map(str, days):
            path.unlink()    # this day is no longer on the site


def export(database):
    """Always write every file. Hexagons and stations are listed by position, so files of different age would not fit."""
    export_map(database)
    export_weather(database)
    files = list(DATA.rglob("*.json"))
    print(f"Website files: {len(files)}, together {sum(file.stat().st_size for file in files) / 1e6:.1f} MB")


if __name__ == "__main__":
    if sys.argv[1:]:
        DATA = HERE / "site" / sys.argv[1]
    with psycopg.connect(DATABASE) as connection:
        export(connection)
