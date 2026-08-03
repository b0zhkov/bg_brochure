-- Trigram index support for substring product-name search.
-- fetch_active_offers_substring / fetch_baselines_substring in db/search.py
-- do `lower(product_name) LIKE '%needle%'`, which the existing btree index
-- on lower(product_name) cannot accelerate (btree only helps prefix/equality
-- lookups). Without this, every substring query is a sequential scan over
-- the full promotions/baseline_prices tables.
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE INDEX IF NOT EXISTS promotions_product_name_trgm_idx
    ON promotions USING GIN (lower(product_name) gin_trgm_ops);

CREATE INDEX IF NOT EXISTS baseline_product_name_trgm_idx
    ON baseline_prices USING GIN (lower(product_name) gin_trgm_ops);
