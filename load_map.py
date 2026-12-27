"""Build the database: tables, counties, towns, roads, hexagons and the icing rule. Run once.

    python load_map.py              the first time
    python load_map.py --rebuild    delete the schema "icing" and build it again with newer roads

The files are downloaded once into downloads/ (about 240 MB). Delete them there to get newer ones.
Roads and towns: OpenStreetMap, prepared by Geofabrik. Counties: Estonian Land and Spatial
Development Board. Set the environment variable ICING_DB if the database is not "dbname=icing".
"""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

import psycopg
import shapefile

HERE = Path(__file__).resolve().parent
DATABASE = os.environ.get("ICING_DB", "dbname=icing")
ROADS = "https://download.geofabrik.de/europe/estonia/estonia-latest-free.gpkg.zip"
COUNTIES = "https://s3.pilw.io/rp-kemit-kataster/EHAK/maakond_shp.zip"
KINDS = ("motorway", "trunk", "primary", "secondary", "tertiary")


def fetch(url):
    path = HERE / "downloads" / url.rsplit("/", 1)[1]
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        print("Downloading", url)
        unfinished = path.with_suffix(".part")
        request = urllib.request.Request(url, headers={"User-Agent": "estonia-icing-map/1.0"})
        with urllib.request.urlopen(request, timeout=60) as answer, open(unfinished, "wb") as file:
            shutil.copyfileobj(answer, file)
        unfinished.replace(path)
    return path


def run_sql(database, name):
    database.execute((HERE / "sql" / name).read_text(encoding="utf-8"))


def load_counties(database, path):
    # The county names in this file use the Baltic Windows alphabet, not UTF-8.
    for county in shapefile.Reader(str(path), encoding="cp1257").iterShapeRecords():
        database.execute(
            """INSERT INTO icing.county (county_name, geom)
               VALUES (%s, ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%s), 3301)))""",
            (county.record["MNIMI"], json.dumps(county.shape.__geo_interface__)))


def without_header(shape):
    """A GeoPackage shape is standard WKB after a header, and a flag gives the header's length."""
    return shape[8 + (0, 32, 48, 48, 64)[shape[3] >> 1 & 7]:]


def load_roads_and_towns(database, path):
    with tempfile.TemporaryDirectory() as folder:
        with zipfile.ZipFile(path) as archive:
            file = archive.extract(next(n for n in archive.namelist() if n.endswith(".gpkg")), folder)
        source = sqlite3.connect(file)
        wanted = [kind + ending for kind in KINDS for ending in ("", "_link")]
        roads = source.execute(
            f"""SELECT osm_id, code, fclass, NULLIF(ref, ''), NULLIF(name, ''), bridge = 'T', geom
                FROM gis_osm_roads_free WHERE fclass IN ({",".join("?" * len(wanted))})""", wanted)
        database.execute("""CREATE TEMP TABLE new_road (osm_id BIGINT, class_code INTEGER, class_name TEXT,
                            road_number TEXT, road_name TEXT, is_bridge BOOLEAN, shape BYTEA)""")
        with database.cursor().copy("COPY new_road FROM STDIN") as copy:
            for *values, is_bridge, shape in roads:
                copy.write_row((*values, bool(is_bridge), without_header(shape)))
        towns = source.execute("""SELECT name, population, geom FROM gis_osm_places_free
                                  WHERE fclass IN ('national_capital', 'city', 'town') AND population > 0""").fetchall()
        source.close()
    database.execute("""INSERT INTO icing.road_class SELECT DISTINCT class_code, class_name FROM new_road""")
    database.execute("""INSERT INTO icing.road_segment (osm_id, class_code, road_number, road_name, is_bridge, geom)
                        SELECT osm_id, class_code, road_number, road_name, is_bridge,
                               ST_Transform(ST_GeomFromWKB(shape, 4326), 3301)
                        FROM new_road""")
    for name, population, shape in towns:
        database.execute("""INSERT INTO icing.town (town_name, population, geom)
                            VALUES (%s, %s, ST_Transform(ST_GeomFromWKB(%s, 4326), 3301))""",
                         (name, population, without_header(shape)))


def main():
    counties, roads = fetch(COUNTIES), fetch(ROADS)
    start = time.time()
    # Everything happens in one transaction: if a step fails, the old database stays as it was.
    with psycopg.connect(DATABASE) as database:
        if "--rebuild" in sys.argv:
            database.execute("DROP SCHEMA IF EXISTS icing CASCADE")
        elif database.execute("SELECT to_regnamespace('icing')").fetchone()[0]:
            sys.exit('The schema "icing" already exists. Use --rebuild to delete it and build it again.')
        run_sql(database, "01_tables.sql")
        load_counties(database, counties)
        load_roads_and_towns(database, roads)
        run_sql(database, "02_grid.sql")
        run_sql(database, "03_rule.sql")
        totals = database.execute("""SELECT COUNT(DISTINCT osm_id), SUM(length_m) / 1000, COUNT(*), COUNT(DISTINCT cell_id),
                                            COUNT(DISTINCT county_id) FROM icing.road_part""").fetchone()
    print("{} roads, {:,.0f} km, cut into {} parts by {} hexagons, in {} counties".format(*totals),
          f"({time.time() - start:.0f} seconds)")


if __name__ == "__main__":
    main()
