-- How good is the map between weather stations?
-- Hide one station at a time, estimate its place from the other stations only,
-- and compare the estimate with what the hidden station measured itself.
-- Uses every calculated hour in the database. A month takes about 15 seconds.

DROP TABLE IF EXISTS pg_temp.hidden_test;
CREATE TEMP TABLE hidden_test AS
SELECT weather_station.station_name, station_condition.observed_at,
       station_condition.air_temp_c AS measured_air, estimate.air_temp_c AS estimated_air,
       station_condition.is_wet AS measured_wet, estimate.is_wet AS estimated_wet,
       own.condition AS measured_condition, estimate.condition AS estimated_condition,
       own.road_freezing_chance,
       estimate.thermometer_distance_m / 1000 AS thermometer_km, estimate.gauge_distance_m / 1000 AS gauge_km
FROM icing.station_condition
JOIN icing.weather_station USING (station_id)
CROSS JOIN LATERAL icing.estimate(weather_station.geom, observed_at, station_id) AS estimate
-- Without a hidden station the nearest one is 1 m away and decides alone, so this is its own condition.
CROSS JOIN LATERAL icing.estimate(weather_station.geom, observed_at) AS own;

-- 1. Air temperature, for all hours and for the hours near zero that matter most.
SELECT CASE WHEN ABS(measured_air) <= 3 THEN 'between -3 and +3' ELSE 'other' END AS measured_temperature,
       COUNT(*) AS hours, COUNT(DISTINCT station_name) AS stations,
       ROUND(AVG(ABS(estimated_air - measured_air))::NUMERIC, 2) AS typical_error_c,
       ROUND(AVG(estimated_air - measured_air)::NUMERIC, 2) AS mean_difference_c,
       ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY thermometer_km)::NUMERIC, 1) AS median_distance_km
FROM hidden_test
WHERE measured_air IS NOT NULL AND estimated_air IS NOT NULL
GROUP BY ROLLUP (1)
ORDER BY 1;

-- 2. Rain or snow in the last three hours.
SELECT CASE WHEN gauge_km <= 30 THEN 'gauge within 30 km' ELSE 'farther' END AS nearest_gauge,
       COUNT(*) AS hours, COUNT(DISTINCT station_name) AS stations,
       ROUND(100.0 * AVG((estimated_wet = measured_wet)::INTEGER), 1) AS right_percent,
       ROUND(100.0 * AVG(measured_wet::INTEGER) FILTER (WHERE estimated_wet), 1) AS right_when_wet_percent,
       ROUND(100.0 * AVG(estimated_wet::INTEGER) FILTER (WHERE measured_wet), 1) AS wet_hours_caught_percent
FROM hidden_test
WHERE measured_wet IS NOT NULL AND estimated_wet IS NOT NULL
GROUP BY ROLLUP (1)
ORDER BY 1;

-- 3. The map class against the station's own class. The map shows no class beyond 30 km.
SELECT estimated_condition AS map_says, COUNT(*) AS hours,
       ROUND(100.0 * AVG((measured_condition = 'likely')::INTEGER), 1) AS likely_percent,
       ROUND(100.0 * AVG((measured_condition = 'possible')::INTEGER), 1) AS possible_percent,
       ROUND(100.0 * AVG((measured_condition = 'old ice')::INTEGER), 1) AS old_ice_percent,
       ROUND(100.0 * AVG((measured_condition = 'cold and dry')::INTEGER), 1) AS cold_and_dry_percent,
       ROUND(100.0 * AVG((measured_condition = 'no sign')::INTEGER), 1) AS no_sign_percent
FROM hidden_test
WHERE measured_wet IS NOT NULL AND measured_condition <> 'no data' AND estimated_condition <> 'no data'
GROUP BY ROLLUP (1)
ORDER BY 1;

-- 4. Of the hours when the station itself found icing likely, what did the map say?
SELECT estimated_condition AS map_said, COUNT(*) AS hours,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS percent
FROM hidden_test
WHERE measured_wet IS NOT NULL AND measured_condition = 'likely' AND estimated_condition <> 'no data'
GROUP BY 1
ORDER BY 2 DESC;

-- 5. A weather sensor at the hidden station reported freezing rain. What did the map say there without it?
SELECT estimated_condition AS map_said, COUNT(*) AS reports,
       COUNT(*) FILTER (WHERE precipitation_3h_mm = 0) AS own_gauge_was_dry
FROM hidden_test
JOIN icing.weather_station USING (station_name)
JOIN icing.observation USING (station_id, observed_at)
JOIN icing.station_condition USING (station_id, observed_at)
WHERE freezing_rain
GROUP BY ROLLUP (1)
ORDER BY 1;
