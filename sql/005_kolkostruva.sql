-- Support for kolkostruva.bg official daily price feed (КЗП чл. 55б).
-- promotions had no per-row freshness signal after the first insert
-- (created_at only ever set once); add updated_at so daily-refresh
-- sources like kolkostruva can express "still confirmed as of".
ALTER TABLE promotions
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

-- More sources now write into these tables (kolkostruva_baseline,
-- kolkostruva_promo); index source for per-source status/debug queries.
CREATE INDEX IF NOT EXISTS promotions_source_idx
    ON promotions (source);

CREATE INDEX IF NOT EXISTS baseline_source_idx
    ON baseline_prices (source);
