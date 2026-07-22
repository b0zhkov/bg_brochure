-- bg-brochure catalog schema (plan §2.B)
-- Keyword search first; product_vector reserved for future embeddings.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS stores (
    id              TEXT PRIMARY KEY,
    brand           TEXT NOT NULL,
    city            TEXT NOT NULL,
    google_maps_url TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS promotions (
    id                 BIGSERIAL PRIMARY KEY,
    product_name       TEXT NOT NULL,
    product_vector     vector(768),
    price_bgn          NUMERIC(12, 4) NOT NULL,
    unit_metric        TEXT NOT NULL,
    valid_until        TIMESTAMPTZ NOT NULL,
    city_label         TEXT,
    specific_store_id  TEXT REFERENCES stores (id) ON DELETE SET NULL,
    source             TEXT NOT NULL DEFAULT 'unknown',
    confidence         REAL NOT NULL DEFAULT 0.0,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS baseline_prices (
    id                 BIGSERIAL PRIMARY KEY,
    product_name       TEXT NOT NULL,
    product_vector     vector(768),
    price_bgn          NUMERIC(12, 4) NOT NULL,
    unit_metric        TEXT NOT NULL,
    city_label         TEXT,
    source             TEXT NOT NULL DEFAULT 'unknown',
    confidence         REAL NOT NULL DEFAULT 0.0,
    last_seen_price    NUMERIC(12, 4),
    last_updated       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS promotions_valid_until_idx
    ON promotions (valid_until);

CREATE INDEX IF NOT EXISTS promotions_product_name_ci_idx
    ON promotions (lower(product_name));

CREATE INDEX IF NOT EXISTS baseline_product_name_ci_idx
    ON baseline_prices (lower(product_name));

CREATE INDEX IF NOT EXISTS promotions_store_id_idx
    ON promotions (specific_store_id);

CREATE INDEX IF NOT EXISTS promotions_city_label_idx
    ON promotions (city_label);
