"""Named constants for ranking and unit conversion.

Keep every numeric or string default here so call sites stay free of magic values.
"""

# --- Unit conversion factors ---
GRAMS_PER_KILOGRAM: float = 1000.0
MILLILITRES_PER_LITRE: float = 1000.0

# --- Canonical base unit labels ---
BASE_UNIT_GRAM: str = "g"
BASE_UNIT_MILLILITRE: str = "ml"
BASE_UNIT_PIECE: str = "pcs"

# --- Recognized unit tokens (normalized lowercase) ---
UNIT_TOKEN_GRAM: str = "g"
UNIT_TOKEN_KILOGRAM: str = "kg"
UNIT_TOKEN_MILLILITRE: str = "ml"
UNIT_TOKEN_LITRE: str = "l"
UNIT_TOKEN_PIECE: str = "pcs"
UNIT_TOKEN_PIECE_BG: str = "бр"
UNIT_TOKEN_PACK: str = "pack"

# Map aliases → canonical unit token used in parsing
UNIT_TOKEN_ALIASES: dict[str, str] = {
    "g": UNIT_TOKEN_GRAM,
    "гр": UNIT_TOKEN_GRAM,
    "gram": UNIT_TOKEN_GRAM,
    "grams": UNIT_TOKEN_GRAM,
    "kg": UNIT_TOKEN_KILOGRAM,
    "кг": UNIT_TOKEN_KILOGRAM,
    "ml": UNIT_TOKEN_MILLILITRE,
    "мл": UNIT_TOKEN_MILLILITRE,
    "l": UNIT_TOKEN_LITRE,
    "л": UNIT_TOKEN_LITRE,
    "lt": UNIT_TOKEN_LITRE,
    "liter": UNIT_TOKEN_LITRE,
    "litre": UNIT_TOKEN_LITRE,
    "pcs": UNIT_TOKEN_PIECE,
    "pc": UNIT_TOKEN_PIECE,
    "piece": UNIT_TOKEN_PIECE,
    "pieces": UNIT_TOKEN_PIECE,
    UNIT_TOKEN_PIECE_BG: UNIT_TOKEN_PIECE,
    "бр.": UNIT_TOKEN_PIECE,
    "pack": UNIT_TOKEN_PACK,
    "packs": UNIT_TOKEN_PACK,
    "package": UNIT_TOKEN_PACK,
}

# Tokens that convert into each base dimension
MASS_UNIT_TOKENS: frozenset[str] = frozenset({UNIT_TOKEN_GRAM, UNIT_TOKEN_KILOGRAM})
VOLUME_UNIT_TOKENS: frozenset[str] = frozenset(
    {UNIT_TOKEN_MILLILITRE, UNIT_TOKEN_LITRE}
)
COUNT_UNIT_TOKENS: frozenset[str] = frozenset({UNIT_TOKEN_PIECE, UNIT_TOKEN_PACK})

# --- Ranking defaults ---
# How many store options to rank/show (Lidl + Kaufland + Billa + …)
DEFAULT_TOP_N: int = 5
DEFAULT_CURRENCY_CODE: str = "BGN"
# Display currency for agent replies — EUR primary (Bulgaria eurozone)
DEFAULT_DISPLAY_CURRENCY: str = "EUR"
# Official fixed rate for Bulgaria euro changeover (1 EUR = this many BGN)
OFFICIAL_EUR_TO_BGN: float = 1.95583
CURRENCY_EUR: str = "EUR"
CURRENCY_BGN: str = "BGN"
INGEST_CONFIDENCE_EUR_CONVERTED: float = 0.75
MIN_CONFIDENCE_DEFAULT: float = 0.0
MONEY_DECIMAL_PLACES: int = 2
UNIT_PRICE_DECIMAL_PLACES: int = 6

# --- Quantity defaults ---
DEFAULT_OFFER_AMOUNT: float = 1.0
DEFAULT_ITEM_QUANTITY: float = 1.0
ZERO_PRICE_BGN: float = 0.0
ZERO_QUANTITY: float = 0.0

# --- Matching / display ---
EMPTY_STRING: str = ""
SOURCE_UNKNOWN: str = "unknown"
SOURCE_BASELINE: str = "baseline"
SOURCE_PROMO: str = "promo"

# --- Source trust ranking (lower number = more trusted, wins dedup ties) ---
# kolkostruva.bg is a government-mandated daily feed (КЗП чл. 55б) — the most
# comprehensive and legally-backed price source we have, so it wins over any
# other source for the same store/product. Real scraped/PDF sources rank
# next; anything else (demo/fixture/inbox/admin/unknown) ranks last.
SOURCE_PRIORITY_KOLKOSTRUVA: int = 0
SOURCE_PRIORITY_SCRAPED: int = 1
SOURCE_PRIORITY_OTHER: int = 2
SOURCE_PRIORITY_PREFIXES: tuple[tuple[str, int], ...] = (
    ("kolkostruva", SOURCE_PRIORITY_KOLKOSTRUVA),
    ("broshura", SOURCE_PRIORITY_SCRAPED),
    ("brochure_pdf", SOURCE_PRIORITY_SCRAPED),
)

# Preferred unit value meaning "buy N packages as listed on the shelf"
PREFERRED_UNIT_PACKAGE: str = "pack"

# --- Database / catalog ---
ENV_DATABASE_URL: str = "DATABASE_URL"
DEFAULT_DATABASE_URL: str = (
    "postgresql://bgbrochure:bgbrochure_dev_change_me@127.0.0.1:5432/bgbrochure"
)
DB_CONNECT_TIMEOUT_SECONDS: int = 10
DEFAULT_CITY_LABEL: str = "Sofia"
DEFAULT_PROMO_VALID_DAYS: int = 7
EXPIRED_PROMO_DAYS_AGO: int = 2
EMBEDDING_DIMENSIONS: int = 768
SCHEMA_SQL_RELATIVE_PATH: str = "sql/001_schema.sql"
SQL_DIRECTORY_RELATIVE_PATH: str = "sql"
DEFAULT_MIN_CONFIDENCE: float = 0.0

# CLI shared
EXIT_OK: int = 0
EXIT_USAGE_ERROR: int = 2
EXIT_RUNTIME_ERROR: int = 1
FORMAT_JSON: str = "json"
FORMAT_TEXT: str = "text"
STDIN_PATH_TOKEN: str = "-"

# --- Geo / PostGIS / travel ---
# ~15 km/h urban mixed walking+transit/car ≈ 250 m per minute
AVERAGE_URBAN_SPEED_M_PER_MIN: float = 250.0
METERS_PER_KILOMETER: float = 1000.0
DEFAULT_NEARBY_RADIUS_KM: float = 5.0
DEFAULT_NEARBY_LIMIT: int = 10
DISTANCE_DECIMAL_PLACES: int = 1
ETA_DECIMAL_PLACES: int = 1
WGS84_SRID: int = 4326

# City bounding boxes (south, west, north, east) for Overpass
SOFIA_BBOX_SOUTH: float = 42.60
SOFIA_BBOX_WEST: float = 23.20
SOFIA_BBOX_NORTH: float = 42.80
SOFIA_BBOX_EAST: float = 23.50

PLOVDIV_BBOX_SOUTH: float = 42.08
PLOVDIV_BBOX_WEST: float = 24.68
PLOVDIV_BBOX_NORTH: float = 42.20
PLOVDIV_BBOX_EAST: float = 24.85

VARNA_BBOX_SOUTH: float = 43.15
VARNA_BBOX_WEST: float = 27.80
VARNA_BBOX_NORTH: float = 43.28
VARNA_BBOX_EAST: float = 27.99

BURGAS_BBOX_SOUTH: float = 42.45
BURGAS_BBOX_WEST: float = 27.38
BURGAS_BBOX_NORTH: float = 42.55
BURGAS_BBOX_EAST: float = 27.55

# City centers for demos / nearby smoke tests
SOFIA_CENTER_LAT: float = 42.6977
SOFIA_CENTER_LON: float = 23.3219
PLOVDIV_CENTER_LAT: float = 42.1354
PLOVDIV_CENTER_LON: float = 24.7453
VARNA_CENTER_LAT: float = 43.2141
VARNA_CENTER_LON: float = 27.9147
BURGAS_CENTER_LAT: float = 42.5048
BURGAS_CENTER_LON: float = 27.4626

SUPPORTED_CITIES: tuple[str, ...] = ("Sofia", "Plovdiv", "Varna", "Burgas")

CITY_BBOXES: dict[str, tuple[float, float, float, float]] = {
    "sofia": (SOFIA_BBOX_SOUTH, SOFIA_BBOX_WEST, SOFIA_BBOX_NORTH, SOFIA_BBOX_EAST),
    "plovdiv": (
        PLOVDIV_BBOX_SOUTH,
        PLOVDIV_BBOX_WEST,
        PLOVDIV_BBOX_NORTH,
        PLOVDIV_BBOX_EAST,
    ),
    "varna": (VARNA_BBOX_SOUTH, VARNA_BBOX_WEST, VARNA_BBOX_NORTH, VARNA_BBOX_EAST),
    "burgas": (
        BURGAS_BBOX_SOUTH,
        BURGAS_BBOX_WEST,
        BURGAS_BBOX_NORTH,
        BURGAS_BBOX_EAST,
    ),
}

CITY_CENTERS: dict[str, tuple[float, float]] = {
    "sofia": (SOFIA_CENTER_LAT, SOFIA_CENTER_LON),
    "plovdiv": (PLOVDIV_CENTER_LAT, PLOVDIV_CENTER_LON),
    "varna": (VARNA_CENTER_LAT, VARNA_CENTER_LON),
    "burgas": (BURGAS_CENTER_LAT, BURGAS_CENTER_LON),
}

OVERPASS_API_URL: str = "https://overpass-api.de/api/interpreter"
OVERPASS_TIMEOUT_SECONDS: int = 90
OVERPASS_INTER_CITY_DELAY_SECONDS: float = 2.0
OVERPASS_USER_AGENT: str = "bg-brochure/0.1 (grocery agent; local openclaw)"
GOOGLE_MAPS_DIR_URL_TEMPLATE: str = (
    "https://www.google.com/maps/dir/?api=1&destination={lat},{lon}"
)
# Brand+city search when coords are demo/approximate (avoids random streets)
GOOGLE_MAPS_SEARCH_URL_TEMPLATE: str = (
    "https://www.google.com/maps/search/?api=1&query={query}"
)

# All retail brands the agent may rank (food, tech, DIY, home, …)
KNOWN_RETAIL_BRANDS: tuple[str, ...] = (
    # food / hypermarket
    "Lidl",
    "Kaufland",
    "Billa",
    "Fantastico",
    "T-Market",
    "HIT",
    "CBA",
    "Metro",
    "ProMarket",
    "Stop4eto",
    "InterMarket",
    "Zhanet",
    "Slanchevi Lachi",
    # electronics / appliance specialists
    "Technopolis",
    "Zora",
    "Technomarket",
    "Techmart",
    "Technomix",
    "Maxxmart",
    "TeMax",
    "Interserviz Uzunovi",
    # diy / garden
    "Praktiker",
    "Praktis",
    "Masterhaus",
    "GStroy",
    "BORO Teracol",
    "Rila",
    # home / furniture
    "JYSK",
    "IKEA",
    "Aiko",
    "COMO",
    "InHouse",
    # other
    "Lili Drogerie",
    "TEDi",
    "BENU",
    "Office 1",
    "Decathlon",
)
# Back-compat alias (older code / Overpass supermarket filter)
KNOWN_GROCERY_BRANDS: tuple[str, ...] = KNOWN_RETAIL_BRANDS

# Categories used in chain_city_availability.csv
RETAIL_CATEGORY_FOOD: str = "food"
RETAIL_CATEGORY_ELECTRONICS: str = "electronics"
RETAIL_CATEGORY_DIY: str = "diy"
RETAIL_CATEGORY_HOME: str = "home"
FOOD_CATEGORIES: frozenset[str] = frozenset({RETAIL_CATEGORY_FOOD})

SAMPLE_STORE_LOCATIONS_RELATIVE_PATH: str = (
    "data/fixtures/sample_store_locations.json"
)
SAMPLE_STORE_LOCATIONS_MULTI_CITY_RELATIVE_PATH: str = (
    "data/fixtures/sample_store_locations_multi_city.json"
)
# brand,city[,category] — which chains operate where (edit freely)
CHAIN_CITY_AVAILABILITY_RELATIVE_PATH: str = (
    "data/fixtures/chain_city_availability.csv"
)
# Wide Yes/No matrix from broshura research (master; convertible to long form)
STORES_BY_CITY_WIDE_RELATIVE_PATH: str = (
    "data/fixtures/stores_by_city_broshura_bg.csv"
)

# --- Embeddings ---
ENV_OLLAMA_BASE_URL: str = "OLLAMA_BASE_URL"
ENV_EMBED_BACKEND: str = "BG_BROCHURE_EMBED_BACKEND"
ENV_EMBED_MODEL: str = "BG_BROCHURE_EMBED_MODEL"
DEFAULT_OLLAMA_BASE_URL: str = "http://127.0.0.1:11435"
DEFAULT_OLLAMA_EMBED_MODEL: str = "nomic-embed-text"
DEFAULT_LOCAL_EMBED_MODEL: str = (
    "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"
)
DEFAULT_EMBED_BACKEND: str = "auto"
EMBED_BACKEND_AUTO: str = "auto"
EMBED_BACKEND_OLLAMA: str = "ollama"
EMBED_BACKEND_LOCAL: str = "local"
EMBED_BATCH_SIZE: int = 16
OLLAMA_EMBED_TIMEOUT_SECONDS: int = 120
VECTOR_SEARCH_LIMIT: int = 8
VECTOR_MAX_DISTANCE: float = 0.55

# --- Split-list optimizer (1–2 stores) ---
MAX_STORES_IN_SPLIT: int = 2
DEFAULT_SPLIT_CANDIDATE_LIMIT: int = 6
DEFAULT_SPLIT_TOP_PLANS: int = 3
# Below this BGN-saved-per-extra-minute rate, a second stop isn't worth the trip.
MIN_SPLIT_SAVINGS_PER_MINUTE_BGN: float = 0.15

# --- Ingest (broshura.bg HTTP + JSON-LD; VM-safe) ---
INGEST_SOURCE_BROSHURA: str = "broshura_bg"
INGEST_SOURCE_INBOX: str = "inbox_json"
INGEST_SOURCE_BROSHURA_LIST: str = "broshura_list_price"
INGEST_SOURCE_INBOX_BASELINE: str = "inbox_baseline"
INGEST_USER_AGENT: str = "bg-brochure-ingest/0.1 (+local openclaw; educational)"
INGEST_HTTP_TIMEOUT_SECONDS: float = 20.0
INGEST_DEFAULT_DELAY_MS: int = 800
# Default max products for weekly full grocery refresh
INGEST_DEFAULT_MAX_PRODUCTS: int = 120
INGEST_CONFIDENCE_JSONLD: float = 0.80
INGEST_CONFIDENCE_BGN_REGEX: float = 0.65
INGEST_CONFIDENCE_LIST_PRICE: float = 0.70
INGEST_DEFAULT_UNIT_METRIC: str = "1 pcs"
# Confidence below this is called out in formatted answers (honest UX)
LOW_MATCH_CONFIDENCE_THRESHOLD: float = 0.5
APP_EXCLUSIVE_DISCLAIMER_BG: str = (
    "⚠️ Някои оферти може да важат само в приложението на веригата "
    "или с карта за лоялност — провери в магазина."
)
# Electronics is a secondary category: kolkostruva's mandate (чл. 55б) covers
# only food/drink/tobacco/non-food consumables/medicines by law, so tech
# prices never have the same official backing as grocery prices do.
ELECTRONICS_SECONDARY_DISCLAIMER_BG: str = (
    "ℹ️ Тази цена не е от официалния фийд на kolkostruva (той обхваща само "
    "хранителни и дрогерийни стоки) — по-малко сигурна, провери в магазина."
)
BROSHURA_BASE_URL: str = "https://www.broshura.bg"
# Product sitemap + fresh RSS (primary discovery; hub HTML is sparse)
BROSHURA_PRODUCT_SITEMAP_INDEX: str = "/p-product-detail-sitemap-index.xml"
BROSHURA_UPDATE_RSS_PATH: str = "/update.rss"
BROSHURA_OFFER_LIST_SITEMAP_INDEX: str = "/h-offer-list-sitemap-index.xml"
# When JSON-LD has no priceValidUntil, assume a short promo window
INGEST_DEFAULT_VALID_DAYS_WHEN_MISSING: int = 7
INGEST_CONFIDENCE_NO_EXPIRY: float = 0.55
INGEST_HTTP_RETRIES: int = 3
INGEST_HTTP_RETRY_BACKOFF_MS: int = 500
# Soft grace: keep offers expired within this many hours (flyer rollover lag)
INGEST_EXPIRED_GRACE_HOURS: int = 36
# When grocery_only, discover this many × max_products IDs before fetch filter
INGEST_DISCOVER_OVERSAMPLE: int = 4
# Last run report (relative to project root)
INGEST_REPORT_RELATIVE_PATH: str = "data/raw/ingest-last.json"
INGEST_INBOX_RELATIVE_PATH: str = "data/inbox"
INGEST_INBOX_PROCESSED_RELATIVE_PATH: str = "data/inbox/processed"
# Hub keys skipped only when food-only ingest is requested
BROSHURA_NON_FOOD_HUB_CHAINS: frozenset[str] = frozenset({"home"})
# Back-compat name
BROSHURA_NON_GROCERY_HUB_CHAINS: frozenset[str] = BROSHURA_NON_FOOD_HUB_CHAINS
# Chain hub pages (HTML product tiles when present)
BROSHURA_CHAIN_START_PATHS: dict[str, tuple[str, ...]] = {
    "kaufland": (
        "/kaufland",
        "/h/80550-kaufland",
        "/h/80550-kaufland-hipermarket",
    ),
    "lidl": (
        "/lidl",
        "/h/80669-lidl",
    ),
    "billa": (
        "/billa",
        "/h/80531-billa",
    ),
    "fantastico": (
        "/h/80524-fantastico",
    ),
    "tmarket": (
        "/h/80630-t-market",
    ),
    "hit": (
        "/h/80711-hit",
    ),
    "cba": (
        "/h/80701-cba-bolero",
    ),
    "technopolis": (
        "/h/80603-technopolis",
        "/h/80603-tehnopolis",
        "/technopolis",
    ),
    "zora": (
        "/h/80564-zora",
        "/zora",
    ),
    "praktiker": (
        "/h/80710-praktiker",
    ),
    "jysk": (
        "/h/80648-jysk",
    ),
    "technomarket": (
        "/h/80613-tehnomarket",
        "/h/80613-technomarket",
    ),
    "maxxmart": (
        "/h/81112-maxxmart",
        "/h/80690-maxxmart",
    ),
    "temax": (
        "/h/80518-temax",
        "/h/80700-temax",
    ),
    "interserviz": (
        "/h/80733-interserviz-uzunovi",
    ),
    # Industry hubs (aggregate electronics / home listings)
    "tech_industry": (
        "/i/5",  # Техника
    ),
    "ikea": (
        "/h/80534-ikea",
    ),
    "como": (
        "/h/80730-como",
    ),
    "tedi": (
        "/h/82533-tedi",
    ),
    "home": (
        "/",
        "/i/3",  # Супермаркети
        "/i/5",  # Техника
        "/i/6",  # Дом и градина
        "/i/28",  # Мебели
    ),
}

# --- Brochure PDF auto-download (direct-link chains only) ---
# One entry per chain landing page. `chain` matches the folder names in
# brochure_pdf.CHAIN_FOLDER_MAP. `mode` "direct_pdf" scrapes a static
# <a href="*.pdf"> link with `pdf_link_pattern`; "poll_generate" chains are
# async on-demand PDF generators and are not implemented yet (always
# skipped). Disabled entries are kept here (not deleted) so current
# per-chain coverage/gaps stay visible in one place — see
# data/brochures/README.md.
BROCHURE_DOWNLOAD_STATE_RELATIVE_PATH: str = "data/raw/brochure-download-state.json"
BROCHURE_DOWNLOAD_REPORT_RELATIVE_PATH: str = "data/raw/brochure-download-last.json"
BROCHURE_DOWNLOAD_SOURCES: tuple[dict[str, object], ...] = (
    {
        "chain": "temax",
        "page_url": "https://temax.bg/broshura",
        "mode": "direct_pdf",
        "pdf_link_pattern": r'href="([^"]+\.pdf)"',
        "enabled": True,
        "note": "",
    },
    {
        "chain": "technomarket",
        "page_url": (
            "https://www.broshura.bg/brochure/whitelabel"
            "?whitelabel-client=tehnomarket-1"
        ),
        "mode": "poll_generate",
        "pdf_link_pattern": r'href="([^"]+\.pdf)"',
        "enabled": False,
        "note": "dynamic PDF generation, endpoint not yet captured",
    },
    {
        "chain": "technopolis",
        "page_url": "https://ad.technopolis.bg/broshura/",
        "mode": "poll_generate",
        "pdf_link_pattern": r'href="([^"]+\.pdf)"',
        "enabled": False,
        "note": "dynamic PDF generation, endpoint not yet captured",
    },
    {
        "chain": "lidl",
        "page_url": "https://www.lidl.bg/c/broshura/s10020060",
        "mode": "direct_pdf",
        "pdf_link_pattern": r'href="([^"]+\.pdf)"',
        "enabled": False,
        "note": "leaflets.schwarz SPA, no static PDF",
    },
    {
        "chain": "kaufland",
        "page_url": "https://www.kaufland.bg/broshuri.html",
        "mode": "direct_pdf",
        "pdf_link_pattern": r'href="([^"]+\.pdf)"',
        "enabled": False,
        "note": "leaflets.schwarz SPA, no static PDF",
    },
    {
        "chain": "billa",
        "page_url": "https://www.billa.bg/promocii/sedmichna-broshura",
        "mode": "direct_pdf",
        "pdf_link_pattern": r'href="([^"]+\.pdf)"',
        "enabled": False,
        "note": "client-rendered, no static PDF found",
    },
    {
        "chain": "fantastico",
        "page_url": "https://www.fantastico.bg/special-offers",
        "mode": "direct_pdf",
        "pdf_link_pattern": r'href="([^"]+\.pdf)"',
        "enabled": False,
        "note": "sub-page is a thin JS shell, unconfirmed",
    },
    {
        "chain": "t-market",
        "page_url": "https://tmarket.bg/page/active-brochures",
        "mode": "direct_pdf",
        "pdf_link_pattern": r'href="([^"]+\.pdf)"',
        "enabled": False,
        "note": "HTTP 403, bot-protected",
    },
    {
        "chain": "zora",
        "page_url": "https://zora.bg/page/broshura-2",
        "mode": "direct_pdf",
        "pdf_link_pattern": r'href="([^"]+\.pdf)"',
        "enabled": False,
        "note": "HTTP 403, bot-protected",
    },
)

# Electronics specialist hubs for dedicated tech ingest pass
BROSHURA_ELECTRONICS_CHAINS: tuple[str, ...] = (
    "technopolis",
    "zora",
    "technomarket",
    "maxxmart",
    "temax",
    "interserviz",
    "tech_industry",
)
# Default hubs for full multi-domain weekly ingest
BROSHURA_DEFAULT_CHAINS: tuple[str, ...] = (
    "kaufland",
    "lidl",
    "billa",
    "fantastico",
    "tmarket",
    "hit",
    "cba",
    "technopolis",
    "zora",
    "technomarket",
    "maxxmart",
    "temax",
    "interserviz",
    "praktiker",
    "jysk",
    "ikea",
    "como",
    "tedi",
    "home",
)
# Seller-name markers for known retailers (all domains)
BROSHURA_RETAIL_SELLER_MARKERS: tuple[str, ...] = (
    "lidl",
    "kaufland",
    "billa",
    "fantastico",
    "t-market",
    "t market",
    "tmarket",
    "hit",
    "cba",
    "metro",
    "promarket",
    "technopolis",
    "технополис",
    "tehnopolis",
    "zora",
    "зора",
    "praktiker",
    "практикер",
    "praktis",
    "masterhaus",
    "jysk",
    "technomarket",
    "техномаркет",
    "tehnomarket",
    "techmart",
    "техмарт",
    "technomix",
    "техномикс",
    "maxxmart",
    "максамарт",
    "temax",
    "темакс",
    "interserviz",
    "интерсервиз",
    "uzunovi",
    "узунови",
    "ikea",
    "икеа",
    "como",
    "tedi",
    "decathlon",
    "office 1",
    "benu",
    "lili",
    "stop4eto",
    "intermarket",
    "кауфланд",
    "билла",
    "фантастико",
    "т-маркет",
    "хит",
)
# Sellers treated as electronics specialists (tech ingest filter)
BROSHURA_ELECTRONICS_SELLER_MARKERS: tuple[str, ...] = (
    "technopolis",
    "технополис",
    "tehnopolis",
    "zora",
    "зора",
    "technomarket",
    "техномаркет",
    "tehnomarket",
    "techmart",
    "техмарт",
    "technomix",
    "техномикс",
    "maxxmart",
    "temax",
    "темакс",
    "interserviz",
    "интерсервиз",
    "uzunovi",
    "узунови",
)
# Back-compat
BROSHURA_GROCERY_SELLER_MARKERS: tuple[str, ...] = BROSHURA_RETAIL_SELLER_MARKERS
# Bulgarian staple queries (secondary discovery; results filtered by seller)
# Include major-chain + product seeds so Kaufland/Billa/Lidl fill, not only hubs.
BROSHURA_GROCERY_SEED_QUERIES: tuple[str, ...] = (
    "мляко",
    "прясно мляко",
    "кисело мляко",
    "яйца",
    "хляб",
    "сирене",
    "кашкавал",
    "пиле",
    "кайма",
    "ориз",
    "олио",
    "захар",
    "брашно",
    "масло",
    "салам",
    "вода",
    "бира",
    "кафе",
    "домати",
    "банани",
    "паста",
    "kaufland мляко",
    "billa мляко",
    "lidl мляко",
    "kaufland яйца",
    "billa яйца",
    "lidl яйца",
    "fantastico мляко",
    "t-market мляко",
)
# Tech / appliance search seeds (electronics ingest pass)
# Broad + size/brand variants so Technopolis/Zora/Technomarket fill denser.
BROSHURA_ELECTRONICS_SEED_QUERIES: tuple[str, ...] = (
    "телевизор",
    "телевизор 32",
    "телевизор 43",
    "телевизор 50",
    "телевизор 55",
    "телевизор 65",
    "smart tv",
    "qled",
    "oled",
    "лаптоп",
    "лаптоп 15",
    "notebook",
    "смартфон",
    "телефон",
    "iphone",
    "samsung galaxy",
    "xiaomi",
    "слушалки",
    "earbuds",
    "таблет",
    "ipad",
    "хладилник",
    "пералня",
    "съдомиялна",
    "климатик",
    "монитор",
    "playstation",
    "xbox",
    "nintendo",
    "прахосмукачка",
    "робот прахосмукачка",
    "кафемашина",
    "фурна",
    "котлон",
    "микровълнова",
    "бойлер",
    "сешоар",
    "бот",
    "принтер",
    "клавиатура",
    "мишка",
    "ssd",
    "рутер",
    # Chain-targeted searches (broshura search mixes brand + product)
    "technopolis",
    "технополис",
    "technomarket",
    "техномаркет",
    "maxxmart",
    "temax",
    "zora телевизор",
    "technopolis телевизор",
    "technomarket телевизор",
    "technopolis лаптоп",
    "technomarket лаптоп",
    "zora лаптоп",
    # Extra chain × category seeds (denser Technopolis / Technomarket fill)
    "technopolis смартфон",
    "technomarket смартфон",
    "zora смартфон",
    "technopolis слушалки",
    "technomarket слушалки",
    "technopolis таблет",
    "technomarket таблет",
    "technopolis хладилник",
    "technomarket хладилник",
    "technopolis пералня",
    "technomarket пералня",
    "technopolis монитор",
    "technomarket монитор",
    "technopolis playstation",
    "technomarket playstation",
    "maxxmart телевизор",
    "temax телевизор",
    "maxxmart лаптоп",
    "temax лаптоп",
    "технополис телевизор",
    "техномаркет телевизор",
    "технополис лаптоп",
    "техномаркет лаптоп",
    "зора телевизор",
    "зора лаптоп",
)
# Confidence after EUR-as-BGN reinterpret (lower trust)
INGEST_CONFIDENCE_EUR_AS_BGN_FIXED: float = 0.45
# Max credible promo depth vs list price (electronics); deeper → reject
PRICE_SANITY_MAX_ELECTRONICS_DISCOUNT: float = 0.75  # allow up to 75% off
# Absolute package-price floors/ceilings (BGN) by coarse category
# Refined further in price_sanity for size/panel (TV OLED/QLED, …)
PRICE_SANITY_BOUNDS_BGN: dict[str, tuple[float, float]] = {
    "tv": (120.0, 20_000.0),
    "laptop": (250.0, 12_000.0),
    "phone": (40.0, 5_000.0),
    "tablet": (50.0, 4_500.0),
    "headphones": (8.0, 2_500.0),
    "fridge": (180.0, 10_000.0),
    "washer": (180.0, 6_000.0),
    "dishwasher": (180.0, 5_500.0),
    "ac": (150.0, 6_000.0),
    "monitor": (70.0, 6_000.0),
    "vacuum": (25.0, 4_000.0),
    "coffee_machine": (25.0, 4_500.0),
    "console": (80.0, 2_500.0),
    "appliance_other": (15.0, 12_000.0),
    "milk": (0.35, 25.0),
    "eggs": (0.40, 45.0),
    "bread": (0.25, 18.0),
    "cheese": (0.80, 90.0),
    "meat": (0.80, 120.0),
    "oil": (0.80, 60.0),
    "staple": (0.15, 80.0),
    "beverage": (0.20, 80.0),
    "grocery_other": (0.10, 250.0),
    "unknown": (0.05, 50_000.0),
}
# TV panel / size minimums (package BGN) layered on top of "tv" floor
PRICE_SANITY_TV_OLED_MIN_BGN: float = 1_200.0
PRICE_SANITY_TV_QLED_MIN_BGN: float = 450.0
PRICE_SANITY_TV_MINI_LED_MIN_BGN: float = 700.0
PRICE_SANITY_TV_INCH_FLOOR: tuple[tuple[int, float], ...] = (
    (85, 1_100.0),
    (75, 900.0),
    (65, 700.0),
    (55, 450.0),
    (50, 350.0),
    (43, 250.0),
    (40, 200.0),
    (32, 120.0),
)
SAMPLE_INGEST_OFFERS_RELATIVE_PATH: str = "data/fixtures/sample_ingest_offers.json"
SAMPLE_PRODUCT_HTML_RELATIVE_PATH: str = (
    "data/fixtures/sample_broshura_product.html"
)

# --- kolkostruva.bg open data (КЗП чл. 55б daily per-store price feed) ---
# Official government feed: Lidl/Kaufland/Billa (and 200+ other chains) submit
# daily per-store retail + promo prices for the 101 monitored basket groups.
# One ZIP per day at a predictable URL; archive window is ~14 rolling days.
KOLKOSTRUVA_BASE_URL: str = "https://kolkostruva.bg/opendata_files"
KOLKOSTRUVA_RAW_RELATIVE_PATH: str = "data/raw/kolkostruva"
KOLKOSTRUVA_STATE_RELATIVE_PATH: str = "data/raw/kolkostruva-state.json"
KOLKOSTRUVA_REPORT_RELATIVE_PATH: str = "data/raw/kolkostruva-last.json"
# Archive page only exposes ~2 weeks; every day missed is gone permanently.
KOLKOSTRUVA_BACKFILL_DAYS: int = 14
KOLKOSTRUVA_USER_AGENT: str = (
    "bg-brochure-ingest/0.1 (+local openclaw; educational; "
    "contact gogobozhkov@gmail.com)"
)
INGEST_SOURCE_KOLKOSTRUVA_BASELINE: str = "kolkostruva_baseline"
INGEST_SOURCE_KOLKOSTRUVA_PROMO: str = "kolkostruva_promo"
# Official government-mandated data — higher trust than scraped flyers
INGEST_CONFIDENCE_KOLKOSTRUVA_BASELINE: float = 0.95
INGEST_CONFIDENCE_KOLKOSTRUVA_PROMO: float = 0.90
# Daily snapshot: keep a promo "alive" this many days past the last confirmed
# observation so a missed cron run doesn't instantly drop it as expired.
KOLKOSTRUVA_PROMO_VALID_DAYS: int = 2
# Chain zip-entry filename → canonical seller_name (substring match, since
# the bulstat suffix in each filename can change; see brochure_supply_fix.md)
KOLKOSTRUVA_CHAIN_MATCHERS: dict[str, tuple[str, ...]] = {
    "Lidl": ("Лидл",),
    "Kaufland": ("Кауфланд",),
    "Billa": ("Билла",),
}
# EKATTE settlement code → our supported city label (v1: city-level only,
# no per-store matching onto the OSM-seeded `stores` table yet)
KOLKOSTRUVA_EKATTE_TO_CITY: dict[str, str] = {
    "68134": "Sofia",
    "56784": "Plovdiv",
    "10135": "Varna",
    "07079": "Burgas",
}

# bg-brochure-watch-check: nightly scan of every peer's price watches
# (session/store.py grocery-watches/). "Auto mode" watches (no user-set
# max_price_bgn) alert on a genuine new low vs this trailing window, read
# from the price_history ledger (sql/008_price_history.sql).
WATCH_HISTORY_WINDOW_DAYS: int = 90
# A new low must clear the last-notified price by at least this fraction to
# trigger a repeat alert — avoids re-notifying on rounding-level noise.
WATCH_MIN_DROP_FRACTION: float = 0.01
# Last run report (relative to project root)
WATCH_CHECK_REPORT_RELATIVE_PATH: str = "data/raw/watch-check-last.json"
