-- Does the map agree with official warnings? It does not use them, so the two can be compared.
-- "Flagged" means icing conditions likely, icing conditions possible, or old ice. All times are Estonian.
-- The database must hold 1 to 27 December 2026. Takes a few seconds.

SET client_encoding = 'UTF8';    -- the county names below are not plain English letters
SET timezone = 'Europe/Tallinn';

-- PART 1. The ice and snow warnings of the Weather Service for 1 to 27 December 2026, by county and hour.
-- They are quoted in daily weather news. No article was found for 20, 24 and 25 December, when the air stayed above 0 °C.
--  2 December: https://www.pistik.net/uudis/8584/tana-2-detsembril-2026-on-eestis-pilves-uksikute-selgimistega-sajab-vihma-ja-lortsi
-- 10 December: https://www.pistik.net/uudis/8610/tana-10-detsembril-2026-on-eestis-enamasti-pilves-ilm-sajab-lund-ja-lortsi
-- 12 December: https://www.pistik.net/uudis/8616/tana-12-detsembril-2026-on-eestis-pilves-ilm-sajab-lund-lortsi-ja-vihma
-- 15 December: https://www.pistik.net/uudis/8627/tana-15-detsembril-2026-on-eestis-pilves-uksikute-selgimistega-ilm-sajab-lund

DROP TABLE IF EXISTS pg_temp.warning;
CREATE TEMP TABLE warning AS
SELECT kind, county || ' maakond' AS county_name, starts::TIMESTAMPTZ AS starts, ends::TIMESTAMPTZ AS ends
FROM (VALUES
    ('ice', ARRAY['Jõgeva', 'Põlva', 'Tartu', 'Valga', 'Võru'], '2026-12-02 00:00', '2026-12-02 13:00'),    -- only the end was published
    ('ice', ARRAY['Hiiu', 'Saare'], '2026-12-10 08:00', '2026-12-10 14:00'),
    ('ice', ARRAY['Hiiu', 'Saare'], '2026-12-15 15:00', '2026-12-16 08:00'),
    ('ice', ARRAY['Harju', 'Lääne', 'Pärnu', 'Rapla'], '2026-12-15 16:00', '2026-12-16 08:00'),
    ('ice', ARRAY['Järva', 'Lääne-Viru', 'Valga', 'Viljandi'], '2026-12-15 18:00', '2026-12-16 12:00'),
    ('ice', ARRAY['Ida-Viru', 'Jõgeva', 'Põlva', 'Tartu', 'Võru'], '2026-12-15 20:00', '2026-12-16 15:00'),
    ('snow', ARRAY['Harju', 'Järva', 'Lääne', 'Pärnu', 'Rapla', 'Viljandi'], '2026-12-10 12:00', '2026-12-11 08:00'),
    ('snow', ARRAY['Hiiu', 'Saare'], '2026-12-10 14:00', '2026-12-11 11:00'),
    ('snow', ARRAY['Ida-Viru', 'Jõgeva', 'Lääne-Viru', 'Põlva', 'Tartu', 'Valga', 'Võru'], '2026-12-10 20:00', '2026-12-11 10:00'),
    ('snow', ARRAY['Hiiu'], '2026-12-12 06:00', '2026-12-13 07:00')
    -- The snow warnings of 15 and 16 December are left out, because the ice warnings cover the same hours.
) AS published (kind, counties, starts, ends)
CROSS JOIN UNNEST(counties) AS county;

DROP TABLE IF EXISTS pg_temp.warned_hour;
CREATE TEMP TABLE warned_hour AS
SELECT county_name, observed_at, condition, road_km, condition IN ('likely', 'possible', 'old ice') AS is_flagged,
       COALESCE((SELECT MIN(kind) FROM warning    -- if both apply, ice comes first in the alphabet
                 WHERE warning.county_name = county_hour.county_name AND observed_at BETWEEN starts AND ends), 'none') AS official
FROM icing.county_hour;

-- 1. The whole month: percent of main road kilometres in each class, with an ice warning and in all other hours.
SELECT condition,
       ROUND(100 * SUM(road_km * (official = 'ice')::INTEGER) / SUM(SUM(road_km * (official = 'ice')::INTEGER)) OVER ()) AS with_ice_warning,
       ROUND(100 * SUM(road_km * (official <> 'ice')::INTEGER) / SUM(SUM(road_km * (official <> 'ice')::INTEGER)) OVER ()) AS all_other_hours
FROM warned_hour
GROUP BY condition
ORDER BY 2 DESC;

-- 2. Every ice warning on its own.
SELECT starts, ends, STRING_AGG(DISTINCT REPLACE(county_name, ' maakond', ''), ', ') AS counties,
       ROUND(100 * SUM(road_km * is_flagged::INTEGER) / SUM(road_km)) AS flagged,
       ROUND(100 * SUM(road_km * (condition = 'no sign')::INTEGER) / SUM(road_km)) AS no_sign
FROM warning
JOIN warned_hour USING (county_name)
WHERE kind = 'ice' AND observed_at BETWEEN starts AND ends
GROUP BY starts, ends
ORDER BY starts, ends;

-- 3. The other way round: which warning was in force where the map said "likely"?
SELECT official, ROUND(100 * SUM(road_km) / SUM(SUM(road_km)) OVER ()) AS percent_of_likely_kilometres,
       ROUND(100 * SUM(road_km * (observed_at >= '2026-12-11' AND observed_at < '2026-12-15')::INTEGER) / SUM(road_km)) AS of_these_11_to_14_december
FROM warned_hour
WHERE condition = 'likely'
GROUP BY official
ORDER BY 2 DESC;

-- PART 2. Notices about slippery roads that a news search found for 30 November to 27 December.
-- The first five come from the Transport Administration, the last two from newspapers.
-- 30 November, 18:10: https://virumaateataja.postimees.ee/8592878/kesk-ja-ida-eesti-teedel-on-jaiteoht
--  3 December, 23:16: https://www.postimees.ee/8595275/transpordiamet-teedel-on-libeduseoht
--  6 December,  8:38: https://virumaateataja.postimees.ee/8596300/transpordiamet-hoiatab-teed-on-libedad
--  9 December,  7:44: https://lounapostimees.postimees.ee/8598119/lahipaevil-on-oodata-keerulisi-teeolusid
-- 10 December,  9:23: https://jarvateataja.postimees.ee/8598924/transpordiamet-hoiatab-keskpaevane-lumi-ja-tuisk-muudavad-teeolud-keeruliseks
-- 11 December, 18:09: https://tartu.postimees.ee/8600061/pildid-ettevaatust-tihe-lumesadu-muutis-maanteed-ja-tanavad-libedaks
-- 12 December:        https://lounaeestlane.ee/ettevaatust-tallinn-tartu-tee-on-lumine/

-- 4. What did the map show at the place and time of each notice? Percent of main road kilometres.
WITH notice (number, map_hour, notice, counties, road) AS (
    VALUES
        (1, '2026-12-01 02:00', 'risk of ice in central and eastern Estonia, also at night',
         ARRAY['Ida-Viru', 'Jõgeva', 'Järva', 'Lääne-Viru', 'Põlva', 'Tartu', 'Valga', 'Viljandi', 'Võru'], NULL),
        (2, '2026-12-04 07:00', 'the road cools below 0 °C overnight and wet roads freeze in places',
         (SELECT ARRAY_AGG(REPLACE(county_name, ' maakond', '')) FROM icing.county), NULL),
        (3, '2026-12-06 08:00', 'frost, the road is close to 0 °C in the east', ARRAY['Ida-Viru', 'Jõgeva', 'Põlva', 'Tartu', 'Võru'], NULL),
        (4, '2026-12-09 07:00', 'slippery in places: the west and north, damp and salted',
         ARRAY['Harju', 'Hiiu', 'Lääne', 'Pärnu', 'Rapla', 'Saare'], NULL),
        (5, '2026-12-09 07:00', 'slippery in places: elsewhere, wet and salted or snowy',
         ARRAY['Ida-Viru', 'Jõgeva', 'Järva', 'Lääne-Viru', 'Põlva', 'Tartu', 'Valga', 'Viljandi', 'Võru'], NULL),
        (6, '2026-12-10 10:00', 'rain and sleet, first on the islands', ARRAY['Hiiu', 'Saare'], NULL),
        (7, '2026-12-10 15:00', 'the same, five hours later', ARRAY['Hiiu', 'Saare'], NULL),
        (8, '2026-12-10 23:00', 'rain and sleet, by late evening at the eastern edge', ARRAY['Ida-Viru', 'Põlva', 'Võru'], NULL),
        (9, '2026-12-11 18:00', 'heavy snowfall in Tartu, the Tallinn-Tartu road is slippery', ARRAY['Tartu'], '2'),
        (10, '2026-12-12 12:00', 'the Tallinn-Tartu road is snowy and very slippery', ARRAY['Harju', 'Järva', 'Jõgeva', 'Tartu'], '2')
)
SELECT number, map_hour, notice,
       ROUND(100 * SUM(length_m * (condition IN ('likely', 'possible'))::INTEGER) / SUM(length_m)) AS likely_or_possible,
       ROUND(100 * SUM(length_m * (condition = 'old ice')::INTEGER) / SUM(length_m)) AS old_ice,
       ROUND(100 * SUM(length_m * (condition = 'cold and dry')::INTEGER) / SUM(length_m)) AS cold_and_dry,
       ROUND(100 * SUM(length_m * (condition = 'no sign')::INTEGER) / SUM(length_m)) AS no_sign
FROM notice
JOIN icing.county ON REPLACE(county_name, ' maakond', '') = ANY (counties)
JOIN icing.road_part USING (county_id)
JOIN icing.road_segment USING (osm_id)
JOIN icing.cell_condition ON cell_condition.cell_id = road_part.cell_id AND observed_at = map_hour::TIMESTAMPTZ
WHERE road IS NULL OR road_number = road
GROUP BY number, map_hour, notice
ORDER BY number;
