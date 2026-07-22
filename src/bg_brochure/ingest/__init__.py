"""Deal ingestion: discover, extract, normalize, upsert into promotions."""

from bg_brochure.ingest.models import IngestOfferDraft, IngestRunResult
from bg_brochure.ingest.pipeline import (
    run_broshura_ingest,
    run_inbox_dir_ingest,
    run_inbox_ingest,
)

__all__ = [
    "IngestOfferDraft",
    "IngestRunResult",
    "run_broshura_ingest",
    "run_inbox_dir_ingest",
    "run_inbox_ingest",
]
