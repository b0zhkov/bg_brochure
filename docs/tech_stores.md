# Why electronics/tech queries get refused

This is the product decision referenced from `src/bg_brochure/db/search.py` and
`src/bg_brochure/graph/format_answer.py` (both point here). It exists as a doc
because the code comment alone doesn't explain the reasoning, and the fixture
that once encoded the *old* behavior (`data/fixtures/golden_queries.json`) needs
a place to point to when someone asks "why does this fail now."

## The rule

A shopping-list item is refused outright — no ranking attempted — when
`detect_product_category()` (`src/bg_brochure/ingest/price_sanity.py`) maps its
name to an electronics/large-appliance category from a *generic* keyword match
(e.g. bare `телевизор`, `хладилник`, `перална`, `лаптоп`, or the catch-all
appliance tokens: фурна, котлон, микровълн, бойлер, сешоар, принтер, ssd,
рутер, клавиатура, мишка). The reply is a fixed refusal:

> В момента не сравнявам цени за техника ({names}) — само хранителни и
> дрогерийни стоки, за да съм сигурен в цените (официални данни от
> kolkostruva.bg).

This is checked in two places for two different reasons:
- `db/search.py` (in `search_catalog_for_list`) — skips the DB query entirely
  for a generic electronics item, so it never even gets a chance to match
  something irrelevant.
- `graph/format_answer.py` — builds the refusal message specifically when
  *every* unmatched item in the list is electronics (a mixed grocery+TV list
  still reports normally on the grocery items, with the TV simply absent from
  the basket and named in the "not found" line).

## Why

kolkostruva.bg — the primary, most-trusted source in this system (КЗП чл. 55б,
a legal daily-filing requirement) — **only covers grocery and drugstore
goods by law**. There is no equivalent official feed for electronics. Before
this decision, generic electronics queries were answered from `broshura_bg`/
brochure-PDF scrapes at a lower confidence tier, silently mixed in with the
same UI as grocery answers. That meant a "cheapest TV" answer looked exactly as
authoritative as a "cheapest milk" answer, when the ground truth backing it was
much weaker (a scrape of a flyer image, not a government filing).

The call was: **don't show a lower-confidence category as if it were as solid
as everything else** — refuse cleanly instead of quietly guessing.

## Why brand/SKU-specific queries still work

`detect_product_category()` only matches on generic category *keywords*. A
query like `"Samsung UE43DU7172"` or `"Samsung телевизор"` contains no bare
category marker that survives to trigger the refusal in the first case
(no keyword match at all → falls through to normal hybrid search), so it's
free to match a real scraped electronics listing from Technopolis/Zora/
Technomarket/Maxxmart/TeMax if one exists — the exclusion is about *generic,
unqualified* electronics browsing, not about electronics as a category.

## What this means for the golden-eval fixture

Three fixture cases (`tv-typo-sofia`, `tv-budget-filter`,
`brand-only-samsung-tv`) predate this decision and assert `"must_rank": true`
for bare `"телевизор"` queries. They now fail by design — see
`docs/RUNBOOK.md` / the fixture itself for the corrected expectations. If this
product decision is ever revisited, the fixture reverts along with the code,
not the other way around.
