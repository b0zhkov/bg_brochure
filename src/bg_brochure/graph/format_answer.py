"""Node F: format final answer (template-based, no LLM required).

Replies are deliberately simple: EUR-first prices, short product lines,
Maps link, optional savings + friendly FOMO reminder.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from bg_brochure.constants import (
    APP_EXCLUSIVE_DISCLAIMER_BG,
    DEFAULT_CURRENCY_CODE,
    DEFAULT_DISPLAY_CURRENCY,
    LOW_MATCH_CONFIDENCE_THRESHOLD,
)
from bg_brochure.geo.maps_url import google_maps_search_url
from bg_brochure.graph.state import ShoppingGraphState
from bg_brochure.ingest.normalize import bgn_to_display_eur
from bg_brochure.ranking.brands import is_unknown_brand
from bg_brochure.ranking.units import shorten_product_display_name

_APP_EXCLUSIVE_MARKERS = (
    "app",
    "приложение",
    "loyalty",
    "лоялност",
    "карта",
    "only in app",
    "само в app",
    "само в приложение",
    "kaufland app",
    "lidl plus",
    "lidlplus",
    "billa bonus",
)

# Friendly FOMO lines — plain Bulgarian, no jargon
_FOMO_TEMPLATES: tuple[str, ...] = (
    "Ако си харесал офертата за {product} в {store}, най-добре намини "
    "по-скоро, за да си сигурен, че все още я има.",
    "Офертите са доста добри – ако си планирал такава покупка, "
    "не отлагай прекалено.",
    "Добрите намаления свършват бързо. Ако ти трябва {product} от {store}, "
    "по-добре провери още днес.",
)

# Common product brands / makers seen on BG shelves (for short labels)
_PRODUCT_BRAND_HINTS: tuple[str, ...] = (
    "Samsung",
    "LG",
    "Philips",
    "Sony",
    "Xiaomi",
    "Hisense",
    "Toshiba",
    "Crown",
    "TCL",
    "Metz",
    "Daewoo",
    "Apple",
    "Lenovo",
    "HP",
    "Dell",
    "Asus",
    "Acer",
    "Bosch",
    "Siemens",
    "Whirlpool",
    "Beko",
    "Indesit",
    "Gorenje",
    "Vivacom",
    "A1",
    "Yettel",
)


def format_money(
    amount_bgn: float,
    display_currency: str = DEFAULT_DISPLAY_CURRENCY,
) -> str:
    """Format internal BGN amount for people — EUR primary, simple."""
    eur = bgn_to_display_eur(amount_bgn)
    if display_currency.upper() == "EUR":
        return f"{eur:.2f} €"
    # Legacy BGN-primary (rarely used)
    return f"{amount_bgn:.2f} {DEFAULT_CURRENCY_CODE} (~{eur:.2f} €)"


def format_money_eur(amount_bgn: float) -> str:
    """Always EUR with euro sign (user-facing answers)."""
    return f"{bgn_to_display_eur(amount_bgn):.2f} €"


_SOURCE_DISPLAY: dict[str, str] = {
    "broshura_bg": "broshura",
    "broshura_list_price": "list",
    "inbox_json": "inbox",
    "baseline": "baseline",
    "fixture": "demo",
    "seed": "demo",
}


def format_source_tag(source: str | None) -> str | None:
    """Short trust tag for a price source (internal / detailed views)."""
    if not source:
        return None
    low = source.casefold()
    for key, label in _SOURCE_DISPLAY.items():
        if key in low:
            return label
    if "promo" in low:
        return "promo"
    return source[:18]


def extract_product_brand(product_name: str | None) -> str | None:
    """Best-effort manufacturer brand from a catalog title."""
    if not product_name:
        return None
    text = " ".join(str(product_name).split())
    low = text.casefold()
    for brand in _PRODUCT_BRAND_HINTS:
        if brand.casefold() in low:
            return brand
    # First Capitalized Latin token after optional "Телевизор/Мляко…"
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9\-]+", text)
    for token in tokens:
        if len(token) >= 2 and not token.isupper():
            return token
        if len(token) >= 3 and token.isupper() and token.isalpha():
            return token.title()
    # Cyrillic brand-ish first word (Здравец, Верея, ВЕДРАРЕ…)
    cyr = re.findall(r"[А-Яа-яЁёІі][А-Яа-яЁёІі\-]{2,}", text)
    skip = {
        "телевизор",
        "лаптоп",
        "мляко",
        "кисело",
        "прясно",
        "яйца",
        "хляб",
        "сирене",
        "кашкавал",
        "олио",
        "ориз",
        "брашно",
        "захар",
        "пиле",
        "кайма",
        "вода",
        "бира",
        "кафе",
        "смартфон",
        "слушалки",
        "таблет",
        "хладилник",
        "пералня",
        "промо",
        "оферта",
        "намаление",
    }
    for word in cyr:
        if word.casefold() in skip:
            continue
        # Prefer title-ish tokens (mixed case or all-caps brand codes)
        return word
    return None


def catalog_title_is_specific(chosen: str, item_type: str) -> bool:
    """True when catalog name is more than the bare shopping query."""
    c = " ".join(chosen.split()).casefold()
    i = " ".join(item_type.split()).casefold()
    if not c:
        return False
    if not i:
        return True
    if c == i:
        return False
    # "кисело мляко" vs query "мляко" counts as specific enough
    if i in c and len(c) > len(i) + 1:
        return True
    return c != i


# Friendly labels when catalog only has a bare type word (no brand in DB)
_FRIENDLY_PRODUCT_TYPE: dict[str, str] = {
    "мляко": "Прясно мляко",
    "кисело мляко": "Кисело мляко",
    "яйца": "Яйца",
    "ориз": "Ориз",
    "хляб": "Хляб",
    "олио": "Олио",
    "брашно": "Брашно",
    "масло": "Масло",
    "телевизор": "Телевизор",
    "лаптоп": "Лаптоп",
}


def format_simple_product_line(line: dict[str, Any]) -> str:
    """Show the real catalog title (brand + product) when we have one.

    Never invent «Lidl мляко» — store name is already on the price line.
    Bare DB rows fall back to a plain product type (Прясно мляко).
    """
    item_type = str(line.get("item_name") or "").strip()
    chosen = str(line.get("chosen_product_name") or "").strip()

    if chosen and catalog_title_is_specific(chosen, item_type):
        # Real offer name: Pilos / Crown / Samsung / …
        return shorten_product_display_name(chosen, max_len=56)

    brand = extract_product_brand(chosen) if chosen else None
    if brand and item_type and brand.casefold() not in item_type.casefold():
        return f"{brand} {item_type}"

    # No usable brand in catalog — plain product type only (not store name)
    key = item_type.casefold()
    if key in _FRIENDLY_PRODUCT_TYPE:
        return _FRIENDLY_PRODUCT_TYPE[key]
    if item_type:
        return item_type
    if chosen:
        return shorten_product_display_name(chosen, max_len=56)
    return "продукт"


def format_store_price_line(
    store: str,
    promo_bgn: float,
    baseline_bgn: float | None,
    *,
    incomplete: bool = False,
    dist_note: str = "",
) -> str:
    """«Lidl: от 1.27 € на 1.02 €» when we know the regular price."""
    promo = format_money_eur(promo_bgn)
    flag = " (не всички продукти)" if incomplete else ""
    if baseline_bgn is not None and baseline_bgn > promo_bgn + 0.009:
        base = format_money_eur(baseline_bgn)
        return f"{store}: от {base} на {promo}{dist_note}{flag}"
    return f"{store}: {promo}{dist_note}{flag}"


def basket_promo_and_baseline(basket: dict[str, Any]) -> tuple[float, float | None]:
    """Sum matched line promo totals and baseline totals for one store option."""
    promo = 0.0
    baseline = 0.0
    has_baseline = False
    for line in basket.get("line_items") or []:
        if not line.get("is_matched"):
            continue
        try:
            promo += float(line.get("line_total_bgn") or 0)
        except (TypeError, ValueError):
            pass
        try:
            base_line = float(line.get("baseline_line_total_bgn") or 0)
        except (TypeError, ValueError):
            base_line = 0.0
        if base_line > 0:
            baseline += base_line
            has_baseline = True
    if not has_baseline:
        # Fall back to basket total only
        try:
            return float(basket.get("total_bgn") or promo), None
        except (TypeError, ValueError):
            return promo, None
    return promo, baseline


def format_matched_line_label(line: dict[str, Any]) -> str:
    """Detailed label kept for tests / multi-item edge cases."""
    return format_simple_product_line(line)


def primary_product_label(ranking: dict[str, Any]) -> str:
    """Product label for FOMO — prefer real catalog title when specific.

    Avoids «Lidl мляко в Lidl» when the row was only a bare staple.
    """
    for basket in ranking.get("ranked_baskets") or []:
        store = str(basket.get("store_brand") or "").strip()
        for line in basket.get("line_items") or []:
            if not line.get("is_matched"):
                continue
            chosen = str(line.get("chosen_product_name") or "").strip()
            item_type = str(line.get("item_name") or "").strip()
            if chosen and catalog_title_is_specific(chosen, item_type):
                return shorten_product_display_name(chosen, max_len=40)
            brand = extract_product_brand(chosen) if chosen else None
            if brand and item_type:
                return f"{brand} {item_type}"
            # Bare staple — just the product type for FOMO wording
            if item_type:
                return item_type
            if store and not is_unknown_brand(store):
                return f"офертата в {store}"
    unmatched = ranking.get("unmatched_names") or []
    if unmatched:
        return str(unmatched[0])
    return "продукта"


def pick_fomo_message(store: str, product: str, savings_bgn: float) -> str:
    """Friendly reminder that good deals go fast."""
    # Prefer product-specific FOMO when we have a clear name
    if savings_bgn > 0:
        template = _FOMO_TEMPLATES[0]
    else:
        template = _FOMO_TEMPLATES[1]
    # Light hash for variety without randomness (stable per store+product)
    key = f"{store}:{product}"
    if abs(hash(key)) % 3 == 2 and savings_bgn > 0:
        template = _FOMO_TEMPLATES[2]
    return template.format(store=store, product=product)


def format_why_best_store(ranking: dict[str, Any]) -> str | None:
    """Legacy helper — kept for imports; plain answers no longer show this."""
    baskets = ranking.get("ranked_baskets") or []
    if not baskets:
        return None
    brand = baskets[0].get("store_brand") or "магазинът"
    if is_unknown_brand(str(brand)):
        brand = "магазинът"
    savings = float(ranking.get("savings_bgn") or 0)
    if savings > 0:
        return (
            f"Ако пазаруваш в {brand} днес, ще спестиш "
            f"{format_money_eur(savings)}."
        )
    return None


def looks_app_exclusive(text: str | None) -> bool:
    """Heuristic: source/seller strings that suggest app- or card-only deals."""
    if not text:
        return False
    low = text.casefold()
    return any(marker in low for marker in _APP_EXCLUSIVE_MARKERS)


def ranking_has_app_exclusive(ranking: dict[str, Any] | None) -> bool:
    """True when any ranked line/source hints at app-exclusive pricing."""
    if not ranking:
        return False
    for basket in ranking.get("ranked_baskets") or []:
        for line in basket.get("line_items") or []:
            if looks_app_exclusive(str(line.get("source") or "")):
                return True
            if looks_app_exclusive(str(line.get("chosen_product_name") or "")):
                return True
    return False


_DEMO_SOURCE_MARKERS = (
    "fixture",
    "seed",
    "inbox_json",
    "sample",
    "demo",
)


def ranking_uses_demo_catalog(ranking: dict[str, Any] | None) -> bool:
    """True when top basket lines look like fixture/inbox demo sources."""
    if not ranking:
        return False
    sources: list[str] = []
    for basket in (ranking.get("ranked_baskets") or [])[:1]:
        for line in basket.get("line_items") or []:
            src = str(line.get("source") or "")
            if src:
                sources.append(src.casefold())
    if not sources:
        return False
    demo_hits = sum(
        1
        for src in sources
        if any(marker in src for marker in _DEMO_SOURCE_MARKERS)
    )
    return demo_hits >= max(1, len(sources) // 2)


_ELECTRONICS_HINTS = (
    "телевизор",
    "лаптоп",
    "смартфон",
    "телефон",
    "слушалки",
    "таблет",
    "хладилник",
    "пералня",
    "монитор",
    "tv",
    "laptop",
    "phone",
)


def ranking_electronics_skewed(ranking: dict[str, Any] | None) -> bool:
    """True when answer looks tech-heavy and only one electronics chain dominates."""
    if not ranking:
        return False
    baskets = ranking.get("ranked_baskets") or []
    if not baskets:
        return False
    # Detect electronics-ish shopping list / product names
    names: list[str] = []
    for basket in baskets[:3]:
        for line in basket.get("line_items") or []:
            names.append(str(line.get("item_name") or "").casefold())
            names.append(str(line.get("chosen_product_name") or "").casefold())
    blob = " ".join(names)
    if not any(hint in blob for hint in _ELECTRONICS_HINTS):
        return False
    brands = [
        str(b.get("store_brand") or b.get("store_id") or "").casefold()
        for b in baskets[:5]
    ]
    electronics_brands = {
        "zora",
        "technopolis",
        "technomarket",
        "maxxmart",
        "temax",
        "techmart",
        "technomix",
    }
    present = {b for b in brands if any(e in b for e in electronics_brands)}
    # Skewed if Zora is present and no second specialist chain in top results
    has_zora = any("zora" in b for b in brands)
    others = {b for b in present if "zora" not in b}
    return has_zora and len(others) == 0 and len(present) <= 1


def format_validity_note(ranking: dict[str, Any] | None) -> str | None:
    """Short 'valid until' note from best-basket line items when available."""
    if not ranking:
        return None
    baskets = ranking.get("ranked_baskets") or []
    if not baskets:
        return None
    dates: list[datetime] = []
    for line in baskets[0].get("line_items") or []:
        raw = line.get("valid_until")
        if not raw:
            continue
        try:
            if isinstance(raw, datetime):
                dt = raw
            else:
                dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            dates.append(dt)
        except (TypeError, ValueError):
            continue
    if not dates:
        return None
    # Earliest expiry among matched lines — conservative
    earliest = min(dates)
    try:
        label = earliest.astimezone().strftime("%d.%m")
    except Exception:
        label = earliest.strftime("%d.%m")
    sources = []
    for line in baskets[0].get("line_items") or []:
        tag = format_source_tag(str(line.get("source") or "") or None)
        if tag and tag not in sources:
            sources.append(tag)
    src_part = f" · източник: {', '.join(sources[:2])}" if sources else ""
    return f"Оферти валидни приблизително до {label}{src_part}."


def collect_low_confidence_names(ranking: dict[str, Any] | None) -> list[str]:
    """Product names whose chosen line confidence is below threshold."""
    if not ranking:
        return []
    names: list[str] = []
    seen: set[str] = set()
    for basket in (ranking.get("ranked_baskets") or [])[:1]:
        for line in basket.get("line_items") or []:
            if not line.get("is_matched"):
                continue
            conf = line.get("confidence")
            if conf is None:
                continue
            try:
                conf_f = float(conf)
            except (TypeError, ValueError):
                continue
            if conf_f >= LOW_MATCH_CONFIDENCE_THRESHOLD:
                continue
            name = str(line.get("item_name") or line.get("chosen_product_name") or "")
            if name and name not in seen:
                seen.add(name)
                names.append(name)
    return names


def _basket_product_blurb(basket: dict[str, Any]) -> str:
    """One short product line for a store option (single or multi-item)."""
    parts: list[str] = []
    for line in basket.get("line_items") or []:
        if not line.get("is_matched"):
            continue
        parts.append(format_simple_product_line(line))
        if len(parts) >= 3:
            break
    if not parts:
        return "продукт"
    return ", ".join(parts)


def format_ranking_answer(ranking: dict[str, Any] | None) -> str:
    """Simple EUR-first answer: options list, savings, FOMO."""
    if not ranking:
        return (
            "Не намерих цени в момента. "
            "Опитай с друго име (напр. „мляко“) или пиши пак след малко."
        )

    baskets = ranking.get("ranked_baskets") or []
    unmatched = ranking.get("unmatched_names") or []
    best_brand = ranking.get("best_store_brand") or ranking.get("best_store_id")
    savings = float(ranking.get("savings_bgn") or 0)
    best_total = ranking.get("best_total_bgn")
    baseline = ranking.get("baseline_cart_total_bgn")
    city_label = ranking.get("city_filter")

    if not baskets or best_total is None:
        if unmatched:
            names = ", ".join(unmatched)
            return (
                f"Не намерих оферти за: {names}.\n"
                "Опитай по-кратко име (напр. „мляко“ вместо марка)."
            )
        return "Не намерих подходящи оферти за този списък."

    if is_unknown_brand(str(best_brand) if best_brand else None):
        best_brand = "магазина"

    lines: list[str] = ["Най-евтини опции:"]

    # Show all ranked baskets (DEFAULT_TOP_N=5) so major chains appear
    show_n = len(baskets)
    for index, basket in enumerate(baskets[:show_n], start=1):
        brand = basket.get("store_brand") or basket.get("store_id") or "?"
        if is_unknown_brand(str(brand)):
            brand = "магазин"
        maps = google_maps_search_url(
            str(brand), str(city_label) if city_label else None
        )
        product_blurb = _basket_product_blurb(basket)
        promo_total, base_total = basket_promo_and_baseline(basket)

        dist_note = ""
        if (
            ranking.get("origin") is not None
            and not basket.get("geo_is_demo")
            and basket.get("eta_minutes") is not None
        ):
            dist_note = f" (~{basket.get('eta_minutes')} мин)"

        incomplete = basket.get("is_complete") is False
        lines.append(
            f"{index}. "
            + format_store_price_line(
                str(brand),
                promo_total,
                base_total,
                incomplete=incomplete,
                dist_note=dist_note,
            )
        )
        lines.append(product_blurb)
        if maps:
            lines.append(maps)
        if index < show_n:
            lines.append("")  # blank line between options

    # Savings — only when best basket has an aligned regular price
    product_label = primary_product_label(ranking)
    best_promo, best_base = (0.0, None)
    if baskets:
        best_promo, best_base = basket_promo_and_baseline(baskets[0])
    lines.append("")
    if best_base is not None and best_base > best_promo + 0.009:
        save = best_base - best_promo
        lines.append(
            f"Ако пазаруваш в {best_brand} днес, ще спестиш "
            f"{format_money_eur(save)} "
            f"(от {format_money_eur(best_base)} на "
            f"{format_money_eur(best_promo)})."
        )
    else:
        lines.append(
            f"Най-добрата цена в момента е в {best_brand} — "
            f"{format_money_eur(float(best_total))}."
        )

    lines.append(
        pick_fomo_message(
            str(best_brand),
            product_label,
            float(best_base - best_promo)
            if best_base is not None and best_base > best_promo
            else 0.0,
        )
    )

    # Soft extras — only when they matter, still plain language
    if unmatched:
        lines.append("")
        lines.append(
            "Не намерих: " + ", ".join(unmatched) + ". Опитай с по-общо име."
        )

    low_conf = collect_low_confidence_names(ranking)
    if low_conf:
        lines.append(
            "Цената за "
            + ", ".join(low_conf)
            + " може да не е точна — провери в магазина."
        )

    if ranking_has_app_exclusive(ranking):
        lines.append("")
        lines.append(APP_EXCLUSIVE_DISCLAIMER_BG)

    # Trust / validity honesty
    validity_note = format_validity_note(ranking)
    if validity_note:
        lines.append("")
        lines.append(validity_note)

    if ranking_uses_demo_catalog(ranking):
        lines.append("")
        lines.append(
            "ℹ️ Част от цените са demo/fixture (не пълна седмична брошура). "
            "Провери в магазина преди покупка."
        )

    if ranking_electronics_skewed(ranking):
        lines.append("")
        lines.append(
            "ℹ️ Техника: каталогът може да е по-пълен за някои вериги "
            "(напр. Zora) отколкото за Technopolis/Technomarket — "
            "сравни и там ако купуваш голям уред."
        )

    if ranking.get("origin") is None:
        lines.append("")
        lines.append(
            "📍 Прати локация (скрепката → Location), "
            "за да ти покажа кой клон е най-близо."
        )

    return "\n".join(lines)


def format_split_answer(split_result: dict[str, Any] | None) -> str:
    """Single vs split comparison — keep short and EUR-first."""
    if not split_result:
        return "Няма сравнение за един или два магазина."
    lines = [
        f"Препоръка: {split_result.get('recommendation')}",
    ]
    saved = split_result.get("money_saved_by_split_bgn")
    if saved is not None and float(saved) > 0.009:
        lines.append(f"С два магазина спестяваш още {format_money_eur(float(saved))}.")
    extra = split_result.get("extra_travel_minutes")
    if extra is not None:
        lines.append(f"Допълнително пътуване: около {extra} мин.")

    single = split_result.get("single_best")
    if single:
        brands = " + ".join(single.get("store_brands") or [])
        lines.append(
            f"Един магазин: {brands} — "
            f"{format_money_eur(float(single.get('total_bgn') or 0))}"
        )
    split_best = split_result.get("split_best")
    if split_best:
        brands = " + ".join(split_best.get("store_brands") or [])
        lines.append(
            f"Два магазина: {brands} — "
            f"{format_money_eur(float(split_best.get('total_bgn') or 0))}"
        )
        for assignment in split_best.get("assignments") or []:
            lines.append(
                f"  • {assignment.get('item_name')} @ {assignment.get('store_brand')}: "
                f"{format_money_eur(float(assignment.get('line_total_bgn') or 0))}"
            )
    return "\n".join(lines)


def format_compare_answer(compare_result: dict[str, Any] | None) -> str:
    """Side-by-side product compare (2–3 models) — EUR-first."""
    if not compare_result:
        return "Няма сравнение за тези модели."
    lines = ["Сравнение:"]
    for index, col in enumerate(compare_result.get("columns") or [], start=1):
        query = col.get("query") or f"#{index}"
        if col.get("unmatched") or col.get("best_price_bgn") is None:
            lines.append(f"\n{index}. «{query}» — няма оферта в каталога.")
            continue
        price = format_money_eur(float(col["best_price_bgn"]))
        store = col.get("best_store") or "?"
        product = col.get("best_product_name") or query
        lines.append(f"\n{index}. **{query}**")
        lines.append(f"   Най-евтино: {price} в {store}")
        lines.append(f"   {product}")
        # Top alternative stores
        alts = (col.get("store_prices") or [])[1:3]
        for alt in alts:
            lines.append(
                f"   · {alt.get('store_brand')}: "
                f"{format_money_eur(float(alt.get('price_bgn') or 0))}"
            )
    summary = compare_result.get("summary")
    if summary:
        lines.append("")
        lines.append(summary)
    lines.append("")
    lines.append(
        "ℹ️ Сравнението е по най-евтина налична оферта за всеки модел; "
        "провери в магазина преди покупка."
    )
    return "\n".join(lines)


def node_format_answer(state: ShoppingGraphState) -> dict:
    """LangGraph node: produce final_answer from ranking/split/compare."""
    errors = list(state.get("errors") or [])
    mode = state.get("mode") or "single"
    if mode == "compare" and state.get("compare_result"):
        body = format_compare_answer(state.get("compare_result"))
    elif mode == "split" and state.get("split_result"):
        body = format_split_answer(state.get("split_result"))
    else:
        body = format_ranking_answer(state.get("ranking"))

    if errors:
        # Keep errors short — don't dump technical noise on the user
        short = [str(err) for err in errors if err][:2]
        if short:
            body = body + "\n\nБележка: " + "; ".join(short)
    return {"final_answer": body}
