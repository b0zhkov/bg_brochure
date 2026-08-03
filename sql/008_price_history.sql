-- Append-only price-change ledger. Before this table existed, ingest upserted
-- promotions/baselines in place and db/gc.py hard-DELETEd expired promotions,
-- so no price trend data was ever retained. One unified table (not one per
-- entity_type) so "every price change for this product" doesn't need a join;
-- entity_id has no FK/ON DELETE — rows must outlive their source row's own
-- deletion (that's the whole point of an expire_delete record).
CREATE TABLE IF NOT EXISTS price_history (
    id                 BIGSERIAL PRIMARY KEY,
    entity_type        TEXT NOT NULL CHECK (entity_type IN ('promotion', 'baseline')),
    entity_id          BIGINT,
    product_name       TEXT NOT NULL,
    city_label         TEXT,
    seller_name        TEXT,
    specific_store_id  TEXT,
    source             TEXT NOT NULL,
    external_id        TEXT,
    unit_metric        TEXT NOT NULL,
    old_price_bgn      NUMERIC(12, 4),
    new_price_bgn      NUMERIC(12, 4) NOT NULL,
    old_valid_until    TIMESTAMPTZ,
    new_valid_until    TIMESTAMPTZ,
    change_kind        TEXT NOT NULL CHECK (
                           change_kind IN (
                               'insert', 'price_update', 'expire_delete',
                               'quarantine_soft_expire'
                           )
                       ),
    recorded_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS price_history_product_name_ci_idx
    ON price_history (lower(product_name));
CREATE INDEX IF NOT EXISTS price_history_source_external_id_idx
    ON price_history (source, external_id) WHERE external_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS price_history_recorded_at_idx
    ON price_history (recorded_at);
CREATE INDEX IF NOT EXISTS price_history_entity_idx
    ON price_history (entity_type, entity_id);
