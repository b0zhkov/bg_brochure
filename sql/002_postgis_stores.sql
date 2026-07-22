-- PostGIS store geography (plan §2.B / Node E distance)
CREATE EXTENSION IF NOT EXISTS postgis;

ALTER TABLE stores
    ADD COLUMN IF NOT EXISTS location geography(Point, 4326);

ALTER TABLE stores
    ADD COLUMN IF NOT EXISTS osm_id BIGINT;

ALTER TABLE stores
    ADD COLUMN IF NOT EXISTS latitude DOUBLE PRECISION;

ALTER TABLE stores
    ADD COLUMN IF NOT EXISTS longitude DOUBLE PRECISION;

CREATE INDEX IF NOT EXISTS stores_location_gix
    ON stores USING GIST (location);

CREATE INDEX IF NOT EXISTS stores_brand_ci_idx
    ON stores (lower(brand));

CREATE UNIQUE INDEX IF NOT EXISTS stores_osm_id_uidx
    ON stores (osm_id)
    WHERE osm_id IS NOT NULL;
