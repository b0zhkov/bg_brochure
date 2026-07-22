-- Ingest identity for external catalog sources (broshura.bg, APIs, inbox JSON)
ALTER TABLE promotions
    ADD COLUMN IF NOT EXISTS external_id TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS promotions_source_external_id_uidx
    ON promotions (source, external_id)
    WHERE external_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS promotions_external_id_idx
    ON promotions (external_id)
    WHERE external_id IS NOT NULL;
