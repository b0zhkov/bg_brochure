"""Best-effort Latin→Cyrillic transliteration heuristic + decode."""

from __future__ import annotations

from bg_brochure.graph.translit import looks_latin_bulgarian, transliterate_bg


def test_looks_latin_bulgarian_triggers_on_shlyokavitsa_markers() -> None:
    assert looks_latin_bulgarian("trqbva mi kafe")
    assert looks_latin_bulgarian("iskam mlqko")
    assert looks_latin_bulgarian("shte kupq hlqb")


def test_looks_latin_bulgarian_does_not_trigger_on_plain_english() -> None:
    """Regression: 'w' used to be a marker and false-positived on English."""
    assert not looks_latin_bulgarian("hi, where can i buy milk today?")
    assert not looks_latin_bulgarian("what is the cheapest price")
    assert not looks_latin_bulgarian("water please")
    assert not looks_latin_bulgarian("milk")
    assert not looks_latin_bulgarian("coffee")


def test_looks_latin_bulgarian_ignores_cyrillic_text() -> None:
    assert not looks_latin_bulgarian("мляко")
    assert not looks_latin_bulgarian("трябва ми кафе")


def test_looks_latin_bulgarian_rejects_short_or_empty() -> None:
    assert not looks_latin_bulgarian("")
    assert not looks_latin_bulgarian("hq")


def test_transliterate_bg_decodes_common_shlyokavitsa() -> None:
    assert transliterate_bg("kafe") == "кафе"
    assert transliterate_bg("trqbva mi kafe") == "трябва ми кафе"
    assert transliterate_bg("iskam mlqko") == "искам мляко"
    assert transliterate_bg("hlyab") == "хляб"
