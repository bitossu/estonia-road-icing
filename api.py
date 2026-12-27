"""The website and its API at one address.

    python -m uvicorn api:app    then open http://127.0.0.1:8000 and http://127.0.0.1:8000/docs

The API only reads what update.py has calculated. Times are Estonian unless they carry an offset.
"""
from datetime import datetime
from typing import Annotated

import psycopg
from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row

from export_site import CONDITIONS
from load_map import DATABASE, HERE

READ_ONLY = "-c default_transaction_read_only=on -c timezone=Europe/Tallinn"
# One column for each condition: likely_km, possible_km, old_ice_km and so on.
KILOMETRES = ", ".join(f"""ROUND(COALESCE(SUM(road_km) FILTER (WHERE condition = '{name}'), 0)::NUMERIC, 1)::DOUBLE PRECISION
                           AS {name.replace(" ", "_")}_km""" for name in CONDITIONS)
Time = Annotated[datetime | None, Query(description="For example 2026-12-08T23:00. Leave empty for the newest hour.")]

app = FastAPI(title="Estonia road icing", version="1.0", description=(
    "Icing conditions on Estonia's main roads, hour by hour. A study project, not a road warning. "
    "Weather: Keskkonnaagentuur, ilmateenistus.ee. Roads: OpenStreetMap contributors, ODbL."))


def read(query, *values):
    with psycopg.connect(DATABASE, row_factory=dict_row, options=READ_ONLY) as database:
        return database.execute(query, values).fetchall()


def find_hour(time):
    """The calculated hour that was asked for, or the newest one."""
    found = read("""SELECT observed_at FROM icing.station_condition
                    WHERE %s::TIMESTAMPTZ IS NULL OR observed_at = DATE_TRUNC('hour', %s::TIMESTAMPTZ)
                    ORDER BY observed_at DESC LIMIT 1""", time, time)
    if not found:
        raise HTTPException(404, "This hour has not been calculated. /api/hours lists the hours that have.")
    return found[0]["observed_at"]


@app.get("/api/hours")
def hours(days: Annotated[int, Query(ge=1, le=31, description="How many days back from the newest hour")] = 2):
    """Kilometres of main road in each condition, hour by hour."""
    return read(f"""SELECT observed_at AS time, {KILOMETRES} FROM icing.county_hour
                    WHERE observed_at > %s - MAKE_INTERVAL(days => %s)
                    GROUP BY observed_at ORDER BY observed_at""", find_hour(None), days)


@app.get("/api/counties")
def counties(time: Time = None):
    """Kilometres of main road in each condition, by county, at one hour."""
    hour = find_hour(time)
    return {"time": hour, "counties": read(
        f"""SELECT county_name AS county, {KILOMETRES} FROM icing.county_hour
            WHERE observed_at = %s GROUP BY county_name ORDER BY likely_km DESC, possible_km DESC, county_name""", hour)}


@app.get("/api/roads/{number}")
def road(number: str, time: Time = None):
    """One numbered road, for example 2 for Tallinn to Tartu, by county."""
    hour = find_hour(time)
    parts = read(f"""SELECT county_name AS county, {KILOMETRES}
                     FROM (SELECT *, length_m / 1000 AS road_km FROM icing.road_part) AS road_part
                     JOIN icing.road_segment USING (osm_id) JOIN icing.county USING (county_id)
                     JOIN icing.cell_condition USING (cell_id)
                     WHERE road_number = %s AND observed_at = %s
                     GROUP BY county_name ORDER BY county_name""", number, hour)
    if not parts:
        raise HTTPException(404, f"There is no main road with the number {number}.")
    return {"road": number, "time": hour, "counties": parts}


@app.get("/api/point")
def point(lon: Annotated[float, Query(ge=21, le=29)], lat: Annotated[float, Query(ge=57, le=60)], time: Time = None):
    """What the stations around one place say, for example lon=26.72 and lat=58.38 for Tartu."""
    hour = find_hour(time)
    result = read("""SELECT condition, ROUND(air_temp_c::NUMERIC, 1)::DOUBLE PRECISION AS air_temp_c,
                            ROUND(road_freezing_chance::NUMERIC, 2)::DOUBLE PRECISION AS road_freezing_chance,
                            is_wet AS rain_or_snow_in_3_hours,
                            ROUND(thermometer_distance_m / 1000)::INTEGER AS nearest_thermometer_km,
                            ROUND(gauge_distance_m / 1000)::INTEGER AS nearest_rain_gauge_km
                     FROM icing.estimate(ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 4326), 3301), %s)""", lon, lat, hour)
    return {"time": hour, **result[0]}


@app.get("/api/stations")
def stations(time: Time = None):
    """What every weather station measured at one hour."""
    hour = find_hour(time)
    return {"time": hour, "stations": read(
        """SELECT station_name AS station, longitude AS lon, latitude AS lat, air_temp_c,
                  ROUND(precipitation_3h_mm::NUMERIC, 1)::DOUBLE PRECISION AS precipitation_3h_mm, freezing_rain_3h
           FROM icing.station_condition JOIN icing.weather_station USING (station_id)
           WHERE observed_at = %s ORDER BY station_name""", hour)}


@app.get("/api/counties/{county}/roads.geojson")
def county_roads(county: str, time: Time = None):
    """The roads of one county as a map layer, for example Tartu. QGIS can open this address."""
    hour = find_hour(time)
    layer = read("""SELECT JSON_BUILD_OBJECT('type', 'FeatureCollection', 'features', JSON_AGG(JSON_BUILD_OBJECT(
                               'type', 'Feature', 'id', part_id, 'geometry', ST_AsGeoJSON(ST_Transform(road_part.geom, 4326), 5)::JSON,
                               'properties', JSON_BUILD_OBJECT('osm_id', osm_id, 'number', road_number, 'name', road_name,
                                   'condition', condition, 'air_temp_c', ROUND(air_temp_c::NUMERIC, 1),
                                   'road_freezing_chance', ROUND(road_freezing_chance::NUMERIC, 2))))) AS layer, COUNT(*) AS parts
                    FROM icing.road_part JOIN icing.road_segment USING (osm_id) JOIN icing.county USING (county_id)
                    JOIN icing.cell_condition USING (cell_id)
                    WHERE county_name = %s || ' maakond' AND observed_at = %s""", county.removesuffix(" maakond"), hour)[0]
    if not layer["parts"]:
        raise HTTPException(404, f"There is no county called {county}.")
    return layer["layer"]


app.mount("/", StaticFiles(directory=HERE / "site", html=True))
