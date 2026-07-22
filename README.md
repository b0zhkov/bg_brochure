# bg-brochure

Bulgarian grocery-deal engine for OpenClaw: multi-city PostGIS stores, hybrid search (keyword + **embeddings**), deterministic ranking, nightly GC.

## Supported cities

| City | Status |
|---|---|
| Sofia | Fixture + Overpass |
| Plovdiv | Fixture + Overpass |
| Varna | Fixture + Overpass |
| Burgas | Fixture + Overpass |

## Supported retail (all domains)

The agent ranks **food + tech + DIY + home + other** chains that appear in the catalog — not groceries only.

**Geo rules (edit these):**
- Wide research matrix: `data/fixtures/stores_by_city_broshura_bg.csv` (your Yes/No sheet)
- Long form used at runtime: `data/fixtures/chain_city_availability.csv` (`brand,city,category`)

When the shopper city is known, ranking **drops chains that do not operate there** (e.g. no Fantastico in Varna).

| Category | Examples |
|---|---|
| food | Lidl, Kaufland, Billa, Fantastico, T-Market, HIT, CBA, … |
| electronics | Technopolis, Zora, Technomarket, Techmart, Technomix, Maxxmart, TeMax, Interserviz Uzunovi |
| diy | Praktiker, Praktis, Masterhaus, Rila, GStroy |
| home | JYSK, IKEA, COMO, Aiko, InHouse |
| other | TEDi, Lili Drogerie, BENU, Decathlon, Office 1 |

Ingest default is **all retail** (`--no-grocery-only`). Use `--grocery-only` for food-only catalog fills.

Demo food staples stay city-wide in the DB; the **CSV filter applies at rank time**. Maps links use free Google Maps URLs.

## Quick start (free tier)

```bash
cd ~/bg-brochure
source .venv/bin/activate
pip install -r requirements.txt
pip install -e .

# One-shot free bootstrap (seed staples + stores + optional broshura + embed)
~/bg-brochure/deploy/bootstrap-free.sh
~/bg-brochure/deploy/smoke-shop.sh
```

Manual equivalent:

```bash
docker compose up -d
export PATH="$HOME/.local/bin:$PATH"
export DATABASE_URL=postgresql://bgbrochure:…@127.0.0.1:5432/bgbrochure

bg-brochure-migrate --format json
bg-brochure-seed --format json          # city-wide Lidl/Kaufland/Billa staples
bg-brochure-stores-seed --from-json data/fixtures/sample_store_locations_multi_city.json --format json
bg-brochure-embed --missing-only --backend local --format json
# merge staples without wiping live broshura:
# bg-brochure-seed --no-clear --format json
```

Live store refresh (OSM Overpass — not a deal scraper):

```bash
bg-brochure-stores-seed --cities Sofia,Plovdiv,Varna,Burgas --format json
```

## Embeddings (`product_vector` 768-d)

| Backend | Model | When |
|---|---|---|
| `ollama` | `nomic-embed-text` | PC Ollama embeddings API healthy |
| `local` | `paraphrase-multilingual-mpnet-base-v2` | Default fallback on VM |
| `auto` | tries ollama then local | Default |

```bash
bg-brochure-embed --missing-only --backend auto --format json
```

Search: exact name first (default, fast). Vector neighbors optional (`BG_BROCHURE_USE_VECTOR=1` or `--use-vector`).

Warm embed server (avoids reloading sentence-transformers on every CLI process):

```bash
systemctl --user enable --now bg-brochure-embed-server   # unit in deploy/
curl http://127.0.0.1:8765/health
# clients auto-use BG_BROCHURE_EMBED_URL=http://127.0.0.1:8765 when healthy
```

Telegram primary CLI: `bg-brochure-shop --user-id <peer> --message "…"` (city chips + confirm + rank).

**Multi-user (v0.2+):** always pass `--user-id` (Telegram chat/sender id). Sessions and cities are isolated under `~/.openclaw/workspace/memory/grocery-sessions/` and `grocery-profiles/`. The OpenClaw `grocery-shop-guard` plugin injects `--user-id` automatically.

On the Ollama host:

```bash
ollama pull nomic-embed-text
curl http://127.0.0.1:11435/api/embeddings -d '{"model":"nomic-embed-text","prompt":"мляко"}'
```

## Agent CLIs

| CLI | Purpose |
|---|---|
| `bg-brochure-quote` | Search + rank (+ optional `--lat/--lon`) |
| `bg-brochure-search` | Hybrid catalog lookup |
| `bg-brochure-nearby` | Nearest stores (PostGIS) |
| `bg-brochure-embed` | Fill `product_vector` |
| `bg-brochure-split` | Single-store vs 2-store split (cost + travel) |
| `bg-brochure-stores-seed` | Multi-city store coords |
| `bg-brochure-gc` | Delete expired promos |
| `bg-brochure-status` | Catalog health (promos, baselines, last ingest) |
| `bg-brochure-ingest` | Broshura / inbox load |

### Split-list example

```bash
bg-brochure-split --shopping-list-json \
  '[{"name":"мляко","quantity":2,"preferred_unit":"l"},{"name":"ориз","quantity":1,"preferred_unit":"kg"}]' \
  --lat 42.6977 --lon 23.3219 --format text
```

## OpenClaw skills

`grocery-rank`, `grocery-search`, `grocery-geo`, `grocery-split`, `grocery-gc` under `~/.openclaw/workspace/skills/`.

## Dependencies (`requirements.txt`)

- `psycopg[binary]` — Postgres
- `sentence-transformers` — local multilingual embeddings (pulls torch)
- `pytest` — tests

## Shopping flow (LangGraph)

```bash
# 1) Parse + confirm (JSON includes ui_hints for Telegram buttons)
bg-brochure-run --message "2 л мляко, 10 яйца, 1 кг ориз" --format json --pretty

# 2) After confirm
bg-brochure-run --message "2 л мляко, 10 яйца, 1 кг ориз" --confirm --city Plovdiv --format text

# Single-product price Q (skip confirm)
bg-brochure-run --message "къде мога да намеря най-евтиното мляко тази седмица?" \
  --auto-confirm-simple --city Plovdiv --format text

# No city saved → city chips only (do not invent city)
bg-brochure-run --message "мляко" --auto-confirm-simple --require-city --format json --pretty

# Split
bg-brochure-run --message "раздели: 2 л мляко и 1 кг ориз" --confirm --mode split --format text
```

Skills: `grocery-flow`, `grocery-ui` (Telegram presentation callbacks).

### Telegram UI callbacks

| value | Meaning |
|-------|---------|
| `grocery:confirm` / `edit` / `cancel` | List confirmation |
| `grocery:city:Sofia` … | Set city |
| `grocery:split` / `directions` | Post-rank actions |

## Ingest (VM-safe: HTTP + JSON-LD, no browsers)

**Pipeline:** discover (hubs → RSS → sitemap, oversampled ×4) → fetch until grocery budget met → extract + baselines → UPSERT → optional embed → `data/raw/ingest-last.json`.

Default **`--grocery-only`** keeps supermarket sellers; skips electronics hubs (`home`). Search seeds are **off** by default (noisy).

```bash
# Production weekly (what cron runs): all retail + grocery seeds + electronics
~/bg-brochure/deploy/run-broshura-ingest.sh

# Electronics-only refresh (Technopolis / Zora / Technomarket / …)
bg-brochure-ingest --source broshura --electronics-only --use-search-seeds \
  --max-products 120 --embed --format json

# Offline single file
bg-brochure-ingest --from-json data/fixtures/sample_ingest_offers.json --format json

# Drain data/inbox/*.json (moves successes to data/inbox/processed/)
~/bg-brochure/deploy/run-inbox-ingest.sh
# or: bg-brochure-ingest --from-inbox-dir --format json

# Live interactive
bg-brochure-ingest --source broshura --max-products 120 --delay-ms 800 --embed --format json --pretty

# Coverage only
bg-brochure-ingest --source broshura --discover-only --max-products 200 --format json --pretty
```

Skill: `grocery-ingest`. Cron: `grocery-ingest-broshura` → `deploy/run-broshura-ingest.sh` (Sun 04:00 Europe/Sofia).

If live `extracted=0`, broshura may only have image flyers that week — drop JSON into `data/inbox/` and run inbox ingest.

## Operator refresh (free tier)

```bash
~/bg-brochure/deploy/complete-refresh.sh   # dual broshura + status + smoke
bg-brochure-status --format text --strict # fails if fixture-only catalog
```

Cron (`deploy/run-broshura-ingest.sh`): (1) all retail (2) grocery-only + staple search seeds.

## Deferred Bar B (hardware / budget)

VM is Azure **B2s_v2** (2 vCPU / 8 GB, no GPU). Keep heavy ML on the PC Ollama host.

- PDF/Docling brochure path (only if JSON-LD coverage is too thin; not on this VM)
- Commercial deal APIs (Piloterr / Real Data) when keys exist
- eBag/Wolt browser scrapers (unfit for B2s; prefer JSON APIs)
- Native Telegram `request_location` keyboard (OpenClaw limitation; use 📍 pin)
- Optional vision model on PC: `ollama pull moondream` if photo OCR is weak (qwen/gemma already image-capable)

Baselines: broshura “вместо” list prices + inbox `baselines[]` / `list_price_bgn`.

## Tests

```bash
pytest -q
```
