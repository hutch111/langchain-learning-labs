"""Loopback-only web dashboard for the support-ticket triage lab.

Run: uv run python -m ticket_triage.dashboard
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from threading import BoundedSemaphore
from time import perf_counter
from typing import Any

from dotenv import load_dotenv
from .triage import demo_triage, triage_with_model, validate_ticket
from .batch import BatchStore, parse_csv
import re

WEB = Path(__file__).with_name("web")
ROOT = Path(__file__).resolve().parents[1]
MAX_BODY = 48 * 1024
RUN_SLOT = BoundedSemaphore(1)
MAX_BATCH_BODY = 3 * 1024 * 1024 + 4096
BATCHES = BatchStore()

MODELS = {
    "baseline": {"label": "Offline baseline", "provider": "Local rules", "model": "keyword-baseline"},
    "openai": {"label": "GPT-6.2 Sol", "provider": "OpenAI", "model": "openai:gpt-6.2-sol", "key": "OPENAI_API_KEY"},
    "anthropic": {"label": "Claude Sonnet 5.5", "provider": "Anthropic", "model": "anthropic:claude-sonnet-5-5", "key": "ANTHROPIC_API_KEY"},
}


def model_config() -> list[dict[str, Any]]:
    """Expose model names and readiness only, never credential values."""
    return [
        {"id": mid, "label": m["label"], "provider": m["provider"],
         "model": m["model"], "live": mid != "baseline",
         "ready": bool(os.environ.get(m["key"])) if "key" in m else True}
        for mid, m in MODELS.items()
    ]


def validate_request(payload: Any) -> tuple[str, list[str]]:
    if not isinstance(payload, dict) or set(payload) != {"ticket", "models"}:
        raise ValueError("Send a ticket and a list of model IDs.")
    if not isinstance(payload["ticket"], str):
        raise ValueError("Ticket must be text.")
    ticket = validate_ticket(payload["ticket"])
    selected = payload["models"]
    if (not isinstance(selected, list) or not 1 <= len(selected) <= len(MODELS)
            or any(not isinstance(m, str) or m not in MODELS for m in selected)
            or len(set(selected)) != len(selected)):
        raise ValueError("Choose one or more distinct supported models.")
    return ticket, selected


def validate_batch_request(payload: Any) -> tuple[list[dict], list[dict]]:
    if not isinstance(payload, dict) or set(payload) != {"csv", "models", "confirm_live"}:
        raise ValueError("Provide labeled CSV, selected models, and live-call confirmation.")
    rows = parse_csv(payload["csv"])
    _, selected = validate_request({"ticket": rows[0]["ticket"], "models": payload["models"]})
    if not isinstance(payload["confirm_live"], bool):
        raise ValueError("Live-call confirmation must be a boolean.")
    if any(m != "baseline" for m in selected) and not payload["confirm_live"]:
        raise ValueError("Confirm that live calls may incur charges before running a batch.")
    models = [m for m in model_config() if m["id"] in selected]
    if any(not m["ready"] for m in models):
        raise ValueError("A selected model is not configured. Check local API settings.")
    return rows, models


def safe_error(exc: Exception) -> str:
    name = type(exc).__name__
    if name in {"AuthenticationError", "PermissionDeniedError"}:
        return "Provider rejected credentials or access. Check your local API settings."
    if name == "RateLimitError":
        return "Provider rate limit or quota reached. Check billing and retry later."
    if name in {"APITimeoutError", "TimeoutError", "ReadTimeout"}:
        return "Provider request timed out. Try again."
    if name == "NotFoundError":
        return "This model is not available to your API account."
    if name in {"ValidationError", "OutputParserException", "ModelRefusalError"}:
        return "The provider did not return a valid triage result."
    return f"Model request failed ({name}). Check provider availability and settings."


def evaluate_one(mid: str, ticket: str) -> dict[str, Any]:
    """Run a selected model in isolation; return a sanitized failure if needed."""
    entry = MODELS[mid]
    row = {"id": mid, "label": entry["label"], "provider": entry["provider"],
           "model": entry["model"], "live": mid != "baseline"}
    if "key" in entry and not os.environ.get(entry["key"]):
        return {**row, "status": "error", "elapsed_ms": None,
                "error": "API key is missing. Configure .env and restart the dashboard."}
    start = perf_counter()
    try:
        if mid == "baseline":
            result = demo_triage(ticket)
        else:
            from langchain.chat_models import init_chat_model
            model = init_chat_model(entry["model"], timeout=45, max_retries=0)
            result = triage_with_model(ticket, model)
        return {**row, "status": "ok", "elapsed_ms": round((perf_counter()-start)*1000),
                "schema_valid": True, "result": result.model_dump()}
    except Exception as exc:
        # Do not return raw upstream errors, request headers, ticket content, or credentials.
        return {**row, "status": "error", "elapsed_ms": round((perf_counter()-start)*1000),
                "error": safe_error(exc)}


def compare_models(ticket: str, model_ids: list[str]) -> dict[str, Any]:
    """Run requested providers concurrently, retaining per-provider failures."""
    start = perf_counter()
    with ThreadPoolExecutor(max_workers=len(model_ids)) as workers:
        runs = list(workers.map(lambda mid: evaluate_one(mid, ticket), model_ids))
    return {"ticket": ticket, "timestamp": datetime.now(timezone.utc).isoformat(),
            "elapsed_ms": round((perf_counter()-start)*1000), "results": runs}


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "TriageLab"
    sys_version = ""

    def log_message(self, _format: str, *_args: object) -> None:
        # Do not log user-supplied paths, tickets or provider data.
        return

    def _headers(self, status: int, content_type: str, length: int) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()

    def _json(self, status: int, body: dict[str, Any]) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self._headers(status, "application/json; charset=utf-8", len(data))
        self.wfile.write(data)

    def _same_origin(self, *, post: bool = False) -> bool:
        port = self.server.server_port
        host = self.headers.get("Host", "")
        if host not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            self._json(403, {"error": "This dashboard is for local use only."})
            return False
        if post and (self.headers.get("X-Triage-Request") != "1" or
                     self.headers.get("Origin") not in {None, f"http://{host}"}):
            self._json(403, {"error": "Cross-origin requests are not allowed."})
            return False
        return True

    def do_GET(self) -> None:
        if not self._same_origin():
            return
        if self.path == "/api/config":
            self._json(200, {"models": model_config()})
            return
        job_path = re.fullmatch(r"/api/batch/([a-f0-9]{32})", self.path)
        if job_path:
            job = BATCHES.get(job_path[1])
            self._json(200, job.snapshot()) if job else self._json(404, {"error": "Batch not found or expired."})
            return
        if self.path == "/examples/batch-live-results.json":
            data = json.loads((ROOT / "examples" / "batch-live-results.json").read_text())
            self._json(200, data)
            return
        if self.path == "/examples/batch-tickets.csv":
            data = (ROOT / "examples" / "batch-tickets.csv").read_bytes()
            self._headers(200, "text/csv; charset=utf-8", len(data))
            self.wfile.write(data)
            return
        assets = {"/": ("index.html", "text/html; charset=utf-8"),
                  "/styles.css": ("styles.css", "text/css; charset=utf-8"),
                  "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                  "/batch": ("batch.html", "text/html; charset=utf-8"),
                  "/batch.css": ("batch.css", "text/css; charset=utf-8"),
                  "/batch.js": ("batch.js", "text/javascript; charset=utf-8")}
        if self.path not in assets:
            self._json(404, {"error": "Not found."})
            return
        name, mime = assets[self.path]
        data = (WEB / name).read_bytes()
        self._headers(200, mime, len(data))
        self.wfile.write(data)

    def do_POST(self) -> None:
        if not self._same_origin(post=True):
            return
        cancel_path = re.fullmatch(r"/api/batch/([a-f0-9]{32})/cancel", self.path)
        if self.path not in {"/api/triage", "/api/batch/validate", "/api/batch/start"} and not cancel_path:
            self._json(404, {"error": "Not found."})
            return
        if self.headers.get_content_type() != "application/json":
            self._json(415, {"error": "Expected JSON."})
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self._json(411, {"error": "Content-Length is required."})
            return
        limit = MAX_BATCH_BODY if self.path in {"/api/batch/validate", "/api/batch/start"} else MAX_BODY
        if not 0 < length <= limit:
            self._json(413, {"error": "Request is empty or too large."})
            return
        try:
            payload = json.loads(self.rfile.read(length))
            if self.path == "/api/batch/validate":
                if not isinstance(payload, dict) or set(payload) != {"csv"}:
                    raise ValueError("Provide labeled CSV.")
                rows = parse_csv(payload["csv"])
                self._json(200, {"rows": rows, "total": len(rows)})
                return
            if self.path == "/api/batch/start":
                rows, models = validate_batch_request(payload)
                try:
                    job = BATCHES.start(rows, models, compare_models, RUN_SLOT)
                except RuntimeError:
                    self._json(429, {"error": "Another evaluation is running. Wait for it to finish."})
                    return
                self._json(202, job.snapshot())
                return
            if cancel_path:
                if payload != {}:
                    raise ValueError("Send an empty JSON object to cancel.")
                job = BATCHES.get(cancel_path[1])
                if not job:
                    self._json(404, {"error": "Batch not found or expired."})
                    return
                job.request_cancel()
                self._json(200, job.snapshot())
                return
            ticket, models = validate_request(payload)
        except (ValueError, UnicodeDecodeError) as exc:
            self._json(400, {"error": str(exc) if not isinstance(exc, (json.JSONDecodeError, UnicodeDecodeError)) else "Invalid JSON."})
            return
        if not RUN_SLOT.acquire(blocking=False):
            self._json(429, {"error": "Another comparison is running. Wait for it to finish."})
            return
        try:
            self._json(200, compare_models(ticket, models))
        finally:
            RUN_SLOT.release()


def make_server(port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), DashboardHandler)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    with make_server(args.port) as server:
        print(f"Triage Lab — http://127.0.0.1:{server.server_port}", flush=True)
        print("Local only. Live requests send synthetic ticket text to selected providers.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nDashboard stopped.", flush=True)


if __name__ == "__main__":
    main()
