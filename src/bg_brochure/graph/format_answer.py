"""Node F: format final answer (template-based, no LLM required).

Replies are deliberately simple: EUR-first prices, short product lines,
Maps link, optional savings line.
"""

from __future__ import annotations

import re
from datetime import date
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


def _earliest_expiry(basket: dict[str, Any]) -> date | None:
    """Soonest valid_until among a basket's matched, promo-backed lines."""
    dates: list[date] = []
    for line in basket.get("line_items") or []:
        if not line.get("is_matched"):
            continue
        raw = line.get("valid_until")
        if raw:
            dates.append(date.fromisoformat(raw))
    return min(dates) if dates else None


def format_ranking_answer(ranking: dict[str, Any] | None) -> str:
    """Simple EUR-first answer: options list, then a savings encouragement."""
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
            from bg_brochure.ingest.price_sanity import (
                detect_product_category,
                is_electronics_category,
            )

            names = ", ".join(unmatched)
            if unmatched and all(
                is_electronics_category(detect_product_category(name))
                for name in unmatched
            ):
                return (
                    f"В момента не сравнявам цени за техника ({names}) — "
                    "само хранителни и дрогерийни стоки, за да съм сигурен "
                    "в цените (официални данни от kolkostruva.bg)."
                )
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

    if baskets:
        expiry = _earliest_expiry(baskets[0])
        if expiry is not None:
            lines.append(f"Офертата важи до {expiry.day:02d}.{expiry.month:02d}.")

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

    return "\n".join(lines)


_SPLIT_RECOMMENDATION_BG: dict[str, str] = {
    "none": "Няма достатъчно оферти за сравнение.",
    "single": "Пазарувай на едно място — второ спиране не си струва.",
    "split": "Раздели списъка между двата магазина — определено си струва.",
    "split_if_worth_travel": "Раздели списъка, ако допълнителното пътуване те устройва.",
}


def format_split_answer(split_result: dict[str, Any] | None) -> str:
    """Single vs split comparison — keep short and EUR-first."""
    if not split_result:
        return "Няма сравнение за един или два магазина."
    recommendation = split_result.get("recommendation")
    lines = [
        _SPLIT_RECOMMENDATION_BG.get(recommendation, "Няма сравнение за един или два магазина."),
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
