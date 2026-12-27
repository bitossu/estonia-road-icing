-- Icing conditions on Estonian main roads. Part 3: the rule.
-- This is the only place where the rule is written. The website and the API read its results.
-- After changing it, run this file again and then update.py for the hours you want.

-- STEP 1. The chance that a road is at or below 0 °C.
-- Fitted on 115,947 hours with rain or snow at 22 Finnish road sites (research/fit_rule.py).
-- The mean of the last three days is there because a road cools and warms slowly:
-- after a cold spell it can still be frozen when milder rain arrives.
CREATE OR REPLACE FUNCTION icing.road_freezing_chance(air_temp_c DOUBLE PRECISION, air_mean_72h_c DOUBLE PRECISION)
RETURNS DOUBLE PRECISION
LANGUAGE SQL IMMUTABLE AS $$
    SELECT 1 / (1 + EXP(-(0.8484 - 1.5246 * air_temp_c - 0.3258 * air_mean_72h_c)));
$$;

-- STEP 2. What the stations around a place say about one hour.
-- hidden_station leaves one station out, which is how research/hidden_stations.sql tests the map.
CREATE OR REPLACE FUNCTION icing.estimate(place GEOMETRY, map_hour TIMESTAMPTZ, hidden_station INTEGER DEFAULT NULL)
RETURNS TABLE (
    condition TEXT, air_temp_c DOUBLE PRECISION, air_mean_72h_c DOUBLE PRECISION, road_freezing_chance DOUBLE PRECISION,
    is_wet BOOLEAN, thermometer_distance_m DOUBLE PRECISION, gauge_distance_m DOUBLE PRECISION
)
LANGUAGE SQL STABLE AS $$
    WITH station AS MATERIALIZED (
        SELECT station_condition.air_temp_c, station_condition.air_mean_72h_c,
               station_condition.is_wet, station_condition.is_wet_24h,
               GREATEST(ST_Distance(weather_station.geom, place), 1) AS distance_m
        FROM icing.station_condition
        JOIN icing.weather_station USING (station_id)
        WHERE observed_at = map_hour AND station_id IS DISTINCT FROM hidden_station
    ), air AS (
        -- Temperature: the five nearest thermometers, weighted by 1 / distance squared.
        SELECT SUM(air_temp_c / distance_m ^ 2) / SUM(1 / distance_m ^ 2) AS temp_c,
               SUM(air_mean_72h_c / distance_m ^ 2) / SUM(1 / distance_m ^ 2) AS mean_72h_c,
               MIN(distance_m) AS nearest_m
        FROM (
            SELECT * FROM station
            WHERE air_temp_c IS NOT NULL AND air_mean_72h_c IS NOT NULL
            ORDER BY distance_m LIMIT 5
        ) AS thermometer
    ), rain AS (
        -- Rain or snow: the three nearest gauges vote, weighted by 1 / distance.
        SELECT SUM(is_wet::INTEGER / distance_m) / SUM(1 / distance_m) >= 0.5 AS is_wet,
               MIN(distance_m) AS nearest_m
        FROM (
            SELECT * FROM station
            WHERE station.is_wet IS NOT NULL
            ORDER BY distance_m LIMIT 3
        ) AS gauge
    ), older_rain AS (
        -- The same vote for the last 24 hours, because ice and snow stay on a cold road.
        SELECT SUM(is_wet_24h::INTEGER / distance_m) / SUM(1 / distance_m) >= 0.5 AS is_wet_24h
        FROM (
            SELECT * FROM station
            WHERE station.is_wet_24h IS NOT NULL
            ORDER BY distance_m LIMIT 3
        ) AS gauge
    ), combined AS (
        SELECT air.*, rain.is_wet, rain.nearest_m AS gauge_m, older_rain.is_wet_24h,
               icing.road_freezing_chance(air.temp_c, air.mean_72h_c) AS chance
        FROM air CROSS JOIN rain CROSS JOIN older_rain
    )
    SELECT CASE WHEN nearest_m IS NULL OR gauge_m IS NULL OR GREATEST(nearest_m, gauge_m) > 30000 THEN 'no data'
                WHEN combined.is_wet AND chance >= 0.7 THEN 'likely'        -- road frozen in 96% of test hours, or 91% when estimated from far stations
                WHEN combined.is_wet AND chance >= 0.3 THEN 'possible'      -- 52% and 35%
                WHEN NOT combined.is_wet AND chance >= 0.5 AND is_wet_24h THEN 'old ice'
                WHEN NOT combined.is_wet AND chance >= 0.5 THEN 'cold and dry'
                ELSE 'no sign' END,
           temp_c, mean_72h_c, chance, combined.is_wet, nearest_m, gauge_m
    FROM combined;
$$;

-- STEP 3. Work out one hour for every station and every hexagon, and save it.
CREATE OR REPLACE FUNCTION icing.calculate_hour(map_hour TIMESTAMPTZ)
RETURNS VOID
LANGUAGE SQL AS $$
    DELETE FROM icing.cell_condition WHERE observed_at = map_hour;
    DELETE FROM icing.station_condition WHERE observed_at = map_hour;

    INSERT INTO icing.station_condition
    SELECT map_hour, station_id, temp_c,
           CASE WHEN known_hours >= 54 THEN mean_72h_c END,    -- three quarters of the 72 hours before must be known
           rain_mm, freezing_rain,
           -- One hour with rain or snow is enough for "wet". "Not wet" needs all three hours, or 18 of 24.
           -- Freezing rain can be too light for the gauge, so a report by a weather sensor counts as well.
           CASE WHEN rain_mm > 0 OR freezing_rain THEN TRUE
                WHEN rain_hours = 3 THEN FALSE END,
           CASE WHEN rain_24h_mm > 0 OR freezing_rain_24h THEN TRUE
                WHEN rain_24h_hours >= 18 THEN FALSE END
    FROM (
        SELECT station_id,
               MAX(air_temp_c) FILTER (WHERE observed_at = map_hour) AS temp_c,
               AVG(air_temp_c) FILTER (WHERE observed_at < map_hour) AS mean_72h_c,
               COUNT(air_temp_c) FILTER (WHERE observed_at < map_hour) AS known_hours,
               SUM(precipitation_mm) FILTER (WHERE observed_at > map_hour - INTERVAL '3 hours') AS rain_mm,
               COUNT(precipitation_mm) FILTER (WHERE observed_at > map_hour - INTERVAL '3 hours') AS rain_hours,
               BOOL_OR(freezing_rain) FILTER (WHERE observed_at > map_hour - INTERVAL '3 hours') AS freezing_rain,
               SUM(precipitation_mm) FILTER (WHERE observed_at > map_hour - INTERVAL '24 hours') AS rain_24h_mm,
               COUNT(precipitation_mm) FILTER (WHERE observed_at > map_hour - INTERVAL '24 hours') AS rain_24h_hours,
               BOOL_OR(freezing_rain) FILTER (WHERE observed_at > map_hour - INTERVAL '24 hours') AS freezing_rain_24h
        FROM icing.observation
        WHERE observed_at BETWEEN map_hour - INTERVAL '72 hours' AND map_hour
        GROUP BY station_id
    ) AS station;

    INSERT INTO icing.cell_condition
    SELECT map_hour, grid_cell.cell_id, estimate.*
    FROM icing.grid_cell
    CROSS JOIN LATERAL icing.estimate(grid_cell.centre, map_hour) AS estimate;
$$;

-- LAYERS AND TABLES TO LOOK AT

-- Every road part at the newest calculated hour. Open it in QGIS with part_id as the feature ID.
CREATE OR REPLACE VIEW icing.road_now AS
SELECT road_part.part_id, road_segment.osm_id, road_segment.road_number, road_segment.road_name,
       road_class.class_name, road_segment.is_bridge, county.county_name, road_part.length_m,
       cell_condition.observed_at, cell_condition.condition, cell_condition.air_temp_c,
       cell_condition.road_freezing_chance, cell_condition.is_wet, road_part.geom
FROM icing.road_part
JOIN icing.road_segment USING (osm_id)
JOIN icing.road_class USING (class_code)
JOIN icing.county USING (county_id)
JOIN icing.cell_condition USING (cell_id)
WHERE cell_condition.observed_at = (SELECT MAX(observed_at) FROM icing.cell_condition);

-- Kilometres of road in each condition, by county and hour.
CREATE OR REPLACE VIEW icing.county_hour AS
WITH cell_road AS (
    SELECT cell_id, county_id, SUM(length_m) / 1000 AS road_km
    FROM icing.road_part
    GROUP BY cell_id, county_id
)
SELECT cell_condition.observed_at, county.county_name, cell_condition.condition, SUM(cell_road.road_km) AS road_km
FROM icing.cell_condition
JOIN cell_road USING (cell_id)
JOIN icing.county USING (county_id)
GROUP BY cell_condition.observed_at, county.county_name, cell_condition.condition;
