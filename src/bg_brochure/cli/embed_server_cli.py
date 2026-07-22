"""CLI: warm local embedding HTTP server (keeps SentenceTransformer loaded)."""

from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from bg_brochure.constants import DEFAULT_LOCAL_EMBED_MODEL
from bg_brochure.embeddings.local_backend import embed_texts_local, get_local_model


def build_parser() -> argparse.ArgumentParser:
    """Parser for bg-brochure-embed-server."""
    parser = argparse.ArgumentParser(
        prog="bg-brochure-embed-server",
        description=(
            "HTTP server that keeps the local embedding model warm so "
            "quote/ingest processes do not reload sentence-transformers."
        ),
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--model",
        default=DEFAULT_LOCAL_EMBED_MODEL,
        help="SentenceTransformer model name.",
    )
    parser.add_argument(
        "--preload",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Load model at startup (default: true).",
    )
    return parser


def make_handler(model_name: str) -> type[BaseHTTPRequestHandler]:
    """Build a request handler bound to model_name."""

    class EmbedHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
            sys.stderr.write(
                "[embed-server] " + (format % args) + "\n"
            )

        def _send(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            if self.path.rstrip("/") in {"", "/health"}:
                self._send(200, {"ok": True, "model": model_name})
                return
            self._send(404, {"ok": False, "error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path.rstrip("/") != "/embed":
                self._send(404, {"ok": False, "error": "not found"})
                return
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                document = json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                self._send(400, {"ok": False, "error": "invalid json"})
                return
            texts = document.get("texts")
            if not isinstance(texts, list) or not all(
                isinstance(t, str) for t in texts
            ):
                self._send(400, {"ok": False, "error": "texts must be string[]"})
                return
            model = str(document.get("model") or model_name)
            try:
                vectors = embed_texts_local(texts, model_name=model)
            except Exception as error:
                self._send(500, {"ok": False, "error": str(error)})
                return
            self._send(200, {"ok": True, "vectors": vectors, "model": model})

    return EmbedHandler


def run_embed_server_cli(argv: list[str] | None = None) -> int:
    """Start the warm embed HTTP server (blocking)."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.preload:
        sys.stderr.write(f"[embed-server] preloading {args.model} …\n")
        get_local_model(args.model)
        sys.stderr.write("[embed-server] model ready\n")
    handler = make_handler(args.model)
    server = ThreadingHTTPServer((args.host, args.port), handler)
    sys.stderr.write(
        f"[embed-server] listening on http://{args.host}:{args.port}\n"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        sys.stderr.write("[embed-server] shutdown\n")
    finally:
        server.server_close()
    return 0


def main() -> None:
    """Console-script entry point."""
    raise SystemExit(run_embed_server_cli())


if __name__ == "__main__":
    main()
