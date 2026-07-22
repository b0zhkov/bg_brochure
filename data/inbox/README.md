# Inbox — offline / admin deal packs

Drop JSON files here to load offers without broshura.  
**Only `data/inbox/*.json` is auto-ingested** (not subfolders).

## Formats

### Full pack (same as fixtures)

```json
{
  "offers": [
    {
      "external_id": "inbox:demo:milk",
      "product_name": "мляко",
      "price_bgn": 1.99,
      "list_price_bgn": 2.49,
      "unit_metric": "1 l",
      "valid_until": "2026-12-31T23:59:59+02:00",
      "source": "inbox_json",
      "confidence": 0.95,
      "seller_name": "Lidl"
    }
  ],
  "baselines": []
}
```

### Admin paste (easiest)

CLI:

```bash
bg-brochure-admin-prices --ingest --text 'Lidl | мляко 1л | 2.19 | 2.49
Kaufland | яйца 10бр | 3.59'
```

Telegram (operator only — your id in `BG_BROCHURE_ADMIN_USER_IDS`):

```
цени:
Lidl | мляко 1л | 2.19 | 2.49
Technopolis | Samsung UE43DU7172 | 489 | 599
```

Line format: `Seller | product | price_bgn [| list_price]`

## Drafts from unmatched queries

```bash
bg-brochure-seeds          # writes data/raw/extra-search-seeds.txt
                           # + data/inbox/drafts/unmatched-drafts-*.json
```

1. Open a draft file  
2. Set `price_bgn` + `seller_name` (remove `TODO` rows)  
3. Move the file to `data/inbox/`  
4. Run `~/bg-brochure/deploy/run-inbox-ingest.sh` or wait for catalog-boost cron  

## Load

```bash
~/bg-brochure/deploy/run-inbox-ingest.sh
# or full free-tier growth:
~/bg-brochure/deploy/run-catalog-boost.sh
```

Successful inbox files move to `processed/`.
