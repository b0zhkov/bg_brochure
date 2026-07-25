"""Daily brochure PDF auto-download for direct-link chains.

VM-safe by design: plain HTTP GET via httpx (no browser). Only chains that
expose a static PDF link (see BROCHURE_DOWNLOAD_SOURCES) are actually
downloaded; the rest are recorded as skipped with a reason. See
data/brochures/README.md for current per-chain coverage.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from bg_brochure.config import PROJECT_ROOT
from bg_brochure.constants import (
    BROCHURE_DOWNLOAD_REPORT_RELATIVE_PATH,
    BROCHURE_DOWNLOAD_SOURCES,
    BROCHURE_DOWNLOAD_STATE_RELATIVE_PATH,
)
from bg_brochure.ingest.brochure_pdf import RAW_DIR
from bg_brochure.ingest.http_client import build_http_client, fetch_text, polite_delay


@dataclass
class DownloadResult:
    chain: str
    status: str  # "downloaded" | "unchanged" | "skipped" | "error"
    url: str | None = None
    pdf_path: str | None = None
    note: str = ""


@dataclass
class DownloadRunResult:
    results: list[DownloadResult] = field(default_factory=list)

    @property
    def downloaded(self) -> int:
        return sum(1 for r in self.results if r.status == "downloaded")

    @property
    def unchanged(self) -> int:
        return sum(1 for r in self.results if r.status == "unchanged")

    @property
    def skipped(self) -> int:
        return sum(1 for r in self.results if r.status == "skipped")

    @property
    def errors(self) -> int:
        return sum(1 for r in self.results if r.status == "error")


def _state_path() -> Path:
    return PROJECT_ROOT / BROCHURE_DOWNLOAD_STATE_RELATIVE_PATH


def load_state(path: Path | None = None) -> dict[str, dict[str, Any]]:
    target = path or _state_path()
    if not target.is_file():
        return {}
    try:
        return json.loads(target.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def save_state(state: dict[str, dict[str, Any]], path: Path | None = None) -> None:
    target = path or _state_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def find_pdf_link(html: str, base_url: str, pattern: str) -> str | None:
    """First href matching `pattern`, resolved against base_url."""
    match = re.search(pattern, html, re.IGNORECASE)
    if not match:
        return None
    return urljoin(base_url, match.group(1))


def download_one(
    source: dict[str, Any],
    *,
    client,
    state: dict[str, dict[str, Any]],
    raw_dir: Path | None = None,
) -> DownloadResult:
    chain = str(source["chain"])
    if not source.get("enabled", False):
        return DownloadResult(
            chain=chain,
            status="skipped",
            note=str(source.get("note") or "disabled"),
        )
    if source.get("mode") != "direct_pdf":
        return DownloadResult(
            chain=chain,
            status="skipped",
            note=str(source.get("note") or f"mode {source.get('mode')} not implemented"),
        )

    page_url = str(source["page_url"])
    try:
        html = fetch_text(client, page_url)
    except Exception as exc:  # noqa: BLE001 - report and continue with other chains
        return DownloadResult(chain=chain, status="error", note=f"fetch page: {exc}")

    pdf_url = find_pdf_link(html, page_url, str(source["pdf_link_pattern"]))
    if not pdf_url:
        return DownloadResult(chain=chain, status="error", note="no pdf link found on page")

    try:
        response = client.get(pdf_url)
        response.raise_for_status()
        content = response.content
    except Exception as exc:  # noqa: BLE001
        return DownloadResult(chain=chain, status="error", url=pdf_url, note=f"fetch pdf: {exc}")

    digest = hashlib.sha256(content).hexdigest()
    previous = state.get(chain, {})
    if previous.get("sha256") == digest:
        return DownloadResult(
            chain=chain, status="unchanged", url=pdf_url, note="already downloaded"
        )

    dest_dir = (raw_dir or RAW_DIR) / chain
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    dest = dest_dir / f"{stamp}-{chain}.pdf"
    dest.write_bytes(content)

    state[chain] = {
        "url": pdf_url,
        "sha256": digest,
        "downloaded_at": datetime.now(timezone.utc).isoformat(),
    }
    return DownloadResult(chain=chain, status="downloaded", url=pdf_url, pdf_path=str(dest))


def download_all_brochures(
    sources: tuple[dict[str, Any], ...] = BROCHURE_DOWNLOAD_SOURCES,
    *,
    raw_dir: Path | None = None,
    state_path: Path | None = None,
) -> DownloadRunResult:
    state = load_state(state_path)
    results: list[DownloadResult] = []
    with build_http_client() as client:
        for index, source in enumerate(sources):
            results.append(download_one(source, client=client, state=state, raw_dir=raw_dir))
            if index + 1 < len(sources):
                polite_delay()
    save_state(state, state_path)
    return DownloadRunResult(results=results)


def default_report_path() -> Path:
    return PROJECT_ROOT / BROCHURE_DOWNLOAD_REPORT_RELATIVE_PATH


def write_download_report(run: DownloadRunResult, path: Path | None = None) -> Path:
    target = path or default_report_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "downloaded": run.downloaded,
        "unchanged": run.unchanged,
        "skipped": run.skipped,
        "errors": run.errors,
        "results": [
            {
                "chain": r.chain,
                "status": r.status,
                "url": r.url,
                "pdf_path": r.pdf_path,
                "note": r.note,
            }
            for r in run.results
        ],
        "finished_at": datetime.now(timezone.utc).isoformat(),
    }
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return target
