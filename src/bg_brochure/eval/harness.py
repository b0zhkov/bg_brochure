"""Golden-query evaluation against live catalog (or mocked state later)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bg_brochure.config import PROJECT_ROOT
from bg_brochure.graph.build import run_shopping_graph

DEFAULT_GOLDEN_PATH = PROJECT_ROOT / "data" / "fixtures" / "golden_queries.json"


@dataclass
class CaseResult:
    case_id: str
    ok: bool
    failures: list[str] = field(default_factory=list)
    stage: str | None = None
    city: str | None = None
    best_store: str | None = None
    unmatched: list[str] = field(default_factory=list)
    final_answer_preview: str = ""


@dataclass
class SuiteResult:
    total: int = 0
    passed: int = 0
    failed: int = 0
    cases: list[CaseResult] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.failed == 0 and self.total > 0


def load_golden_cases(path: Path | None = None) -> list[dict[str, Any]]:
    golden_path = path or DEFAULT_GOLDEN_PATH
    data = json.loads(golden_path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("golden queries file must be a JSON array")
    return data


def _stage_of(state: dict[str, Any]) -> str | None:
    hints = state.get("ui_hints") or {}
    return hints.get("stage") or None


def evaluate_case(case: dict[str, Any]) -> CaseResult:
    """Run one golden case through the shopping graph."""
    case_id = str(case.get("id") or case.get("message") or "case")
    message = str(case.get("message") or "")
    city = case.get("city")
    expect = case.get("expect") or {}
    confirmed = bool(case.get("confirmed", True))
    auto_confirm = bool(case.get("auto_confirm_simple", True))

    state = run_shopping_graph(
        user_input=message,
        confirmed=confirmed,
        city=city,
        mode=case.get("mode"),
        auto_confirm_simple=auto_confirm,
        require_city=bool(case.get("require_city", False)),
        lat=case.get("lat"),
        lon=case.get("lon"),
    )
    stage = _stage_of(state)
    ranking = state.get("ranking") or {}
    unmatched = list(state.get("unmatched_names") or ranking.get("unmatched_names") or [])
    best = ranking.get("best_store_brand") or ranking.get("best_store_id")
    answer = str(state.get("final_answer") or "")

    failures: list[str] = []
    if "stage" in expect and stage != expect["stage"]:
        failures.append(f"stage want={expect['stage']!r} got={stage!r}")
    if expect.get("must_rank") and stage != "ranked":
        failures.append(f"must_rank but stage={stage!r}")
    if expect.get("must_not_unmatched") and unmatched:
        failures.append(f"unmatched={unmatched}")
    min_matched = expect.get("min_matched")
    if min_matched is not None:
        matched = 0
        baskets = ranking.get("ranked_baskets") or []
        if baskets:
            matched = sum(
                1 for line in baskets[0].get("line_items") or [] if line.get("is_matched")
            )
        if matched < int(min_matched):
            failures.append(f"min_matched want>={min_matched} got={matched}")
    if "best_store_contains" in expect:
        needle = str(expect["best_store_contains"]).casefold()
        if not best or needle not in str(best).casefold():
            failures.append(f"best_store_contains {needle!r} got={best!r}")
    if "answer_regex" in expect:
        pattern = str(expect["answer_regex"])
        if not re.search(pattern, answer, re.IGNORECASE | re.UNICODE):
            failures.append(f"answer_regex {pattern!r} not found")
    if "answer_must_not_regex" in expect:
        pattern = str(expect["answer_must_not_regex"])
        if re.search(pattern, answer, re.IGNORECASE | re.UNICODE):
            failures.append(f"answer_must_not_regex {pattern!r} matched")
    if expect.get("has_price_hint"):
        if not re.search(r"\d+[.,]?\d*\s*€|\d+[.,]?\d*\s*лв|BGN", answer, re.I):
            # format_answer uses EUR (€)
            if "€" not in answer and "лв" not in answer.casefold():
                failures.append("no price/currency in answer")

    return CaseResult(
        case_id=case_id,
        ok=not failures,
        failures=failures,
        stage=stage,
        city=city,
        best_store=str(best) if best else None,
        unmatched=unmatched,
        final_answer_preview=answer[:180].replace("\n", " | "),
    )


def run_golden_suite(path: Path | None = None) -> SuiteResult:
    """Evaluate all golden cases; returns aggregate result."""
    cases = load_golden_cases(path)
    suite = SuiteResult()
    for case in cases:
        suite.total += 1
        result = evaluate_case(case)
        suite.cases.append(result)
        if result.ok:
            suite.passed += 1
        else:
            suite.failed += 1
    return suite


def suite_to_dict(suite: SuiteResult) -> dict[str, Any]:
    return {
        "ok": suite.ok,
        "total": suite.total,
        "passed": suite.passed,
        "failed": suite.failed,
        "cases": [
            {
                "id": c.case_id,
                "ok": c.ok,
                "failures": c.failures,
                "stage": c.stage,
                "city": c.city,
                "best_store": c.best_store,
                "unmatched": c.unmatched,
                "final_answer_preview": c.final_answer_preview,
            }
            for c in suite.cases
        ],
    }
