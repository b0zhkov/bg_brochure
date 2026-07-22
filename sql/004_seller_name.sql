-- Persist chain/seller name for city-wide promos (inbox + broshura)
-- so ranking can show Lidl/Kaufland/Billa instead of "unknown".

ALTER TABLE promotions
    ADD COLUMN IF NOT EXISTS seller_name TEXT;

CREATE INDEX IF NOT EXISTS promotions_seller_name_ci_idx
    ON promotions (lower(seller_name))
    WHERE seller_name IS NOT NULL;
