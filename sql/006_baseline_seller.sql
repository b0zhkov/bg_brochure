-- Give baseline_prices real per-chain identity so a store with only a
-- regular (non-discounted) price can still be ranked as a valid option,
-- instead of the previous "store-agnostic" model that silently dropped
-- chains with no active promo from results entirely.
ALTER TABLE baseline_prices
    ADD COLUMN IF NOT EXISTS seller_name TEXT;

CREATE INDEX IF NOT EXISTS baseline_seller_name_ci_idx
    ON baseline_prices (lower(seller_name))
    WHERE seller_name IS NOT NULL;
