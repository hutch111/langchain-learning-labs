"""Labeled CSV batch evaluation with bounded, in-memory job state."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
import io
from threading import Event, Lock, Thread
from typing import Any, Callable
from uuid import uuid4

from .triage import validate_ticket

MAX_ROWS = 25
MAX_CSV_BYTES = 512 * 1024
CATEGORIES = {"access", "billing", "technical", "security", "general"}
PRIORITIES = {"low", "medium", "high", "urgent"}


def parse_csv(text: str) -> list[dict[str, str]]:
    """Normalize a labeled CSV. Validate before any provider requests occur."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Choose a non-empty CSV file.")
    if len(text.encode("utf-8")) > MAX_CSV_BYTES:
        raise ValueError("CSV file is too large. Maximum size is 512 KiB.")
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff"), newline=""), strict=True)
    try:
        fields = reader.fieldnames or []
        required = {"ticket", "expected_category", "expected_priority"}
        if not required <= set(fields) or set(fields) - required - {"id"} or len(fields) != len(set(fields)):
            raise ValueError("CSV must contain ticket, expected_category, expected_priority, and optionally id.")
        rows, seen = [], set()
        for number, raw in enumerate(reader, 1):
            if len(rows) >= MAX_ROWS:
                raise ValueError(f"Batch limit is {MAX_ROWS} tickets.")
            if None in raw or any(v is None for v in raw.values()):
                raise ValueError(f"Row {number} has a missing or extra field.")
            try:
                ticket = validate_ticket(raw["ticket"])
            except ValueError as exc:
                raise ValueError(f"Row {number}: {exc}") from None
            category = raw["expected_category"].strip().lower()
            priority = raw["expected_priority"].strip().lower()
            if category not in CATEGORIES:
                raise ValueError(f"Row {number}: unknown expected category.")
            if priority not in PRIORITIES:
                raise ValueError(f"Row {number}: unknown expected priority.")
            rid = raw.get("id", "").strip() or f"T{number:03d}"
            if len(rid) > 100 or rid in seen:
                raise ValueError(f"Row {number}: ID must be unique and at most 100 characters.")
            seen.add(rid)
            rows.append({"id": rid, "ticket": ticket, "expected_category": category, "expected_priority": priority})
    except csv.Error:
        raise ValueError("CSV formatting is invalid. Check commas and quotation marks.") from None
    if not rows:
        raise ValueError("CSV has no ticket rows.")
    return rows


def annotate_results(row: dict[str, str], results: list[dict]) -> dict:
    graded = []
    for result in results:
        prediction = result.get("result") if result.get("status") == "ok" else None
        category_match = bool(prediction and prediction["category"] == row["expected_category"])
        priority_match = bool(prediction and prediction["priority"] == row["expected_priority"])
        graded.append({**result, "category_match": category_match, "priority_match": priority_match,
                       "joint_match": category_match and priority_match})
    return {**row, "results": graded}


def summarize(rows: list[dict], models: list[dict]) -> list[dict]:
    """Use all attempted tickets as denominator, counting failed calls as incorrect."""
    summaries = []
    for model in models:
        predictions = [r for row in rows for r in row["results"] if r["id"] == model["id"]]
        attempted = len(predictions)
        valid = [r for r in predictions if r["status"] == "ok"]
        def score(key):
            correct = sum(bool(r[key]) for r in predictions)
            return correct, round(100 * correct / attempted, 1) if attempted else None
        category_correct, category_accuracy = score("category_match")
        priority_correct, priority_accuracy = score("priority_match")
        joint_correct, joint_accuracy = score("joint_match")
        timings = [p["elapsed_ms"] for p in valid if p["elapsed_ms"] is not None]
        summaries.append({**model, "attempted": attempted, "valid": len(valid),
            "failed": attempted-len(valid), "category_correct": category_correct,
            "priority_correct": priority_correct, "joint_correct": joint_correct,
            "category_accuracy": category_accuracy, "priority_accuracy": priority_accuracy,
            "joint_accuracy": joint_accuracy,
            "avg_elapsed_ms": round(sum(timings) / len(timings)) if timings else None})
    return summaries


class BatchJob:
    """One bounded batch, with progress and cooperative cancellation between tickets."""
    def __init__(self, rows: list[dict], models: list[dict], runner: Callable, done: Callable):
        self.id = uuid4().hex
        self.planned = len(rows)
        self.models = models
        self.results: list[dict] = []
        self.status = "running"
        self.error = None
        self.created_at = datetime.now(timezone.utc).isoformat()
        self._lock = Lock()
        self._cancel = Event()
        self._thread = Thread(target=self._work, args=(rows, runner, done), daemon=True)

    def start(self):
        self._thread.start()

    def request_cancel(self):
        self._cancel.set()

    def _work(self, rows, runner, done):
        try:
            for row in rows:
                if self._cancel.is_set():
                    break
                # Expectations are deliberately not passed to the model.
                comparison = runner(row["ticket"], [m["id"] for m in self.models])
                item = annotate_results(row, comparison["results"])
                with self._lock:
                    self.results.append(item)
            with self._lock:
                self.status = "completed" if len(self.results) == self.planned else "cancelled"
        except Exception:
            with self._lock:
                self.status = "error"
                self.error = "The batch stopped unexpectedly. Completed rows can still be exported."
        finally:
            done()

    def snapshot(self):
        with self._lock:
            rows = list(self.results)
            return {"job_id": self.id, "status": self.status, "created_at": self.created_at,
                "total": self.planned, "completed": len(rows), "cancel_requested": self._cancel.is_set(),
                "models": self.models, "summary": summarize(rows, self.models), "rows": rows,
                "error": self.error}


class BatchStore:
    """Retain only the current or most recent batch in process memory."""
    def __init__(self):
        self._lock = Lock()
        self._job: BatchJob | None = None

    def start(self, rows, models, runner, slot):
        if not slot.acquire(blocking=False):
            raise RuntimeError("Another evaluation is running. Wait for it to finish.")
        try:
            job = BatchJob(rows, models, runner, slot.release)
            with self._lock:
                self._job = job
            job.start()
            return job
        except Exception:
            slot.release()
            raise

    def get(self, job_id: str):
        with self._lock:
            return self._job if self._job and self._job.id == job_id else None
