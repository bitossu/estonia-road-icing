-- Icing conditions on Estonian main roads. Part 2: connect roads, counties and hexagons.
-- Runs once, after the counties and roads are loaded.

-- Hexagons with 3 km sides over the whole country. Keep those that touch a road.
INSERT INTO icing.grid_cell (geom)
SELECT hexagon.geom
FROM ST_HexagonGrid(3000, (SELECT ST_SetSRID(ST_Extent(geom)::GEOMETRY, 3301) FROM icing.road_segment)) AS hexagon
WHERE EXISTS (SELECT 1 FROM icing.road_segment WHERE ST_Intersects(hexagon.geom, road_segment.geom))
ORDER BY hexagon.j DESC, hexagon.i;

ANALYZE icing.road_segment;
ANALYZE icing.grid_cell;

-- Intersects finds the hexagons of a road. Intersection cuts it at their edges.
-- Dump gives separate rows to a road that leaves a hexagon and comes back.
INSERT INTO icing.road_part (osm_id, cell_id, geom)
SELECT road_segment.osm_id, grid_cell.cell_id, piece.geom
FROM icing.road_segment
JOIN icing.grid_cell ON ST_Intersects(road_segment.geom, grid_cell.geom)
CROSS JOIN LATERAL ST_Dump(ST_CollectionExtract(ST_Intersection(road_segment.geom, grid_cell.geom), 2)) AS piece;

ANALYZE icing.road_part;

-- A road part belongs to the county that holds its midpoint.
UPDATE icing.road_part
SET county_id = county.county_id
FROM icing.county
WHERE ST_Intersects(county.geom, road_part.midpoint);

-- The middle of a bridge can lie just outside the official coastline. Give it the nearest county.
UPDATE icing.road_part
SET county_id = (
    SELECT county.county_id
    FROM icing.county
    WHERE ST_DWithin(county.geom, road_part.midpoint, 100)
    ORDER BY ST_Distance(county.geom, road_part.midpoint)
    LIMIT 1
)
FROM icing.road_segment
WHERE road_segment.osm_id = road_part.osm_id AND road_part.county_id IS NULL AND road_segment.is_bridge;

-- The road file reaches a little over the border. Leave out what lies in Latvia and Russia.
DELETE FROM icing.road_part WHERE county_id IS NULL;
DELETE FROM icing.road_segment WHERE osm_id NOT IN (SELECT osm_id FROM icing.road_part);
DELETE FROM icing.grid_cell WHERE cell_id NOT IN (SELECT cell_id FROM icing.road_part);
