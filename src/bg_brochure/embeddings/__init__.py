"""Product-name embedding backends (Ollama + local sentence-transformers)."""

from bg_brochure.embeddings.client import embed_texts, resolve_embed_backend

__all__ = ["embed_texts", "resolve_embed_backend"]
