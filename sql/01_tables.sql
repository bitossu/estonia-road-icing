-- Icing conditions on Estonian main roads. Part 1: the tables.
-- Needs PostgreSQL 14 with PostGIS 3.4 and GEOS 3.12, or newer versions.
-- All shapes use EPSG:3301, the Estonian national grid, so distances are in metres.
-- load_map.py runs the three SQL files in order and fills the map tables between them.

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE SCHEMA icing;

-- THE MAP. Loaded once.

CREATE TABLE icing.county (
    county_id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    county_name TEXT NOT NULL UNIQUE,
    geom GEOMETRY(MultiPolygon, 3301) NOT NULL
);

CREATE TABLE icing.town (
    town_id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    town_name TEXT NOT NULL,
    population INTEGER NOT NULL,
    geom GEOMETRY(Point, 3301) NOT NULL
);

CREATE TABLE icing.road_class (
    class_code INTEGER PRIMARY KEY,
    class_name TEXT NOT NULL UNIQUE
);

CREATE TABLE icing.road_segment (
    osm_id BIGINT PRIMARY KEY,
    class_code INTEGER NOT NULL REFERENCES icing.road_class (class_code),
    road_number TEXT,
    road_name TEXT,
    is_bridge BOOLEAN NOT NULL,
    geom GEOMETRY(LineString, 3301) NOT NULL
);

-- Weather stations are many kilometres apart, so working out the weather separately for each
-- of 34,000 roads would only look exact. Hexagons about 5 km wide are used instead.
CREATE TABLE icing.grid_cell (
    cell_id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    geom GEOMETRY(Polygon, 3301) NOT NULL,
    centre GEOMETRY(Point, 3301) GENERATED ALWAYS AS (ST_Centroid(geom)) STORED
);

-- Some roads are over 20 km long, so roads are cut at the hexagon edges.
-- Each part takes the values of its own hexagon.
CREATE TABLE icing.road_part (
    part_id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    osm_id BIGINT NOT NULL REFERENCES icing.road_segment (osm_id),
    cell_id INTEGER NOT NULL REFERENCES icing.grid_cell (cell_id),
    county_id INTEGER REFERENCES icing.county (county_id),
    geom GEOMETRY(LineString, 3301) NOT NULL,
    length_m DOUBLE PRECISION GENERATED ALWAYS AS (ST_Length(geom)) STORED,
    midpoint GEOMETRY(Point, 3301) GENERATED ALWAYS AS (ST_LineInterpolatePoint(geom, 0.5)) STORED
);

-- THE WEATHER. New rows every hour.

CREATE TABLE icing.weather_station (
    station_id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    station_name TEXT NOT NULL UNIQUE,
    longitude DOUBLE PRECISION NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    latitude DOUBLE PRECISION NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    geom GEOMETRY(Point, 3301) GENERATED ALWAYS AS (
        ST_Transform(ST_SetSRID(ST_MakePoint(longitude, latitude), 4326), 3301)
    ) STORED
);

CREATE TABLE icing.observation (
    station_id INTEGER NOT NULL REFERENCES icing.weather_station (station_id),
    observed_at TIMESTAMPTZ NOT NULL,
    air_temp_c NUMERIC,
    precipitation_mm NUMERIC CHECK (precipitation_mm >= 0),   -- fell during the hour before observed_at
    freezing_rain BOOLEAN,                                    -- reported by a weather sensor, NULL without a sensor
    PRIMARY KEY (station_id, observed_at)
);

-- THE RESULTS. Written by icing.calculate_hour() in 03_rule.sql, so they can always be made again.

CREATE TABLE icing.station_condition (
    observed_at TIMESTAMPTZ NOT NULL,
    station_id INTEGER NOT NULL REFERENCES icing.weather_station (station_id),
    air_temp_c DOUBLE PRECISION,
    air_mean_72h_c DOUBLE PRECISION,      -- mean of the 72 hours before observed_at
    precipitation_3h_mm DOUBLE PRECISION,
    freezing_rain_3h BOOLEAN,             -- freezing rain was reported in the last three hours
    is_wet BOOLEAN,                       -- something fell in the last three hours. NULL means the station cannot tell
    is_wet_24h BOOLEAN,                   -- the same for the last 24 hours
    PRIMARY KEY (observed_at, station_id)
);

CREATE TABLE icing.cell_condition (
    observed_at TIMESTAMPTZ NOT NULL,
    cell_id INTEGER NOT NULL REFERENCES icing.grid_cell (cell_id),
    condition TEXT NOT NULL CHECK (condition IN ('likely', 'possible', 'old ice', 'cold and dry', 'no sign', 'no data')),
    air_temp_c DOUBLE PRECISION,
    air_mean_72h_c DOUBLE PRECISION,
    road_freezing_chance DOUBLE PRECISION CHECK (road_freezing_chance BETWEEN 0 AND 1),
    is_wet BOOLEAN,
    thermometer_distance_m DOUBLE PRECISION,
    gauge_distance_m DOUBLE PRECISION,
    PRIMARY KEY (observed_at, cell_id)
);

CREATE INDEX ON icing.county USING GIST (geom);
CREATE INDEX ON icing.grid_cell USING GIST (geom);
CREATE INDEX ON icing.road_segment USING GIST (geom);
CREATE INDEX ON icing.road_part USING GIST (geom);
CREATE INDEX ON icing.road_part USING GIST (midpoint);
CREATE INDEX ON icing.road_part (osm_id);
CREATE INDEX ON icing.road_part (cell_id);
CREATE INDEX ON icing.weather_station USING GIST (geom);
CREATE INDEX ON icing.observation (observed_at);
