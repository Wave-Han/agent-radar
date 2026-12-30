"""Lightweight agent tracing: event collection, JSONL store, summaries.

Zero-dependency observability for agent runs: spans are flat events with
parent ids; a collector aggregates them (thread-safe) and writes the whole
trace as a single-line JSON file. String values in event data are clipped
to MAX_DATA_VALUE_CHARS so oversized / sensitive payloads never hit disk.
"""
import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path

MAX_DATA_VALUE_CHARS = 200
# Retention cap: writes prune the oldest trace files beyond this many,
# so traces/ cannot grow unbounded across long-lived deployments.
MAX_TRACE_FILES = 200


def new_span_id() -> str:
    """Short unique span id for event parentage."""
    return uuid.uuid4().hex[:6]


def _clip(value):
    """Recursively clip strings in event data (dicts/lists included)."""
    if isinstance(value, str):
        if len(value) > MAX_DATA_VALUE_CHARS:
            # Ellipsis counts inside the limit: stored value is exactly 200.
            return value[:MAX_DATA_VALUE_CHARS - 1] + "…"
        return value
    if isinstance(value, dict):
        return {k: _clip(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clip(v) for v in value]
    return value


class TraceCollector:
    """Collects trace events (thread-safe) and writes one JSONL trace file."""

    def __init__(self, trace_dir: str = "traces", name: str = "run"):
        self.trace_id = (
            f"{uuid.uuid4().hex[:8]}-{time.strftime('%Y%m%d%H%M%S')}"
        )
        self.name = name
        self._dir = Path(trace_dir)
        self._lock = threading.Lock()
        self._started = time.time()
        self.events: list[dict] = []

    def emit(self, event: str, span_id: str, parent_id: str, name: str,
             data: dict | None = None) -> None:
        """Append one event; safe from any thread."""
        entry = {
            "ts": round(time.time(), 3),
            "event": event,
            "span_id": span_id,
            "parent_id": parent_id,
            "name": name,
            "data": _clip(data or {}),
        }
        with self._lock:
            self.events.append(entry)

    def finish(self, extra: dict | None = None) -> dict:
        """Write the whole trace as a single-line JSON file; return it.

        Persistence failures (read-only dir, disk full) degrade to a
        stderr warning: tracing must never break the product path."""
        duration_ms = round((time.time() - self._started) * 1000)
        trace = {
            "trace_id": self.trace_id,
            "name": self.name,
            "started_at": round(self._started, 3),
            "duration_ms": duration_ms,
            "events": self.events,
            **(extra or {}),
        }
        with self._lock:
            try:
                self._dir.mkdir(parents=True, exist_ok=True)
                # Atomic write (tmp + rename): no torn files on crash.
                tmp = self._dir / f"{self.trace_id}.jsonl.tmp"
                tmp.write_text(
                    json.dumps(trace, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
                os.replace(tmp, self._dir / f"{self.trace_id}.jsonl")
            except OSError as e:  # noqa: BLE001 - observability degrades, never breaks
                print(f"[trace] write failed for {self.trace_id}: {e}",
                      file=sys.stderr)
            # Prune runs OUTSIDE the write try: a stat race during pruning
            # used to be misattributed as "write failed" for a write that
            # had succeeded. Retention is best-effort and stays silent.
            try:
                self._prune_old_files()
            except OSError:
                pass  # best-effort retention, never a fake write failure
        return trace

    def _prune_old_files(self) -> None:
        """Retention: delete the oldest trace files beyond MAX_TRACE_FILES."""
        files = [p for p in self._dir.glob("*.jsonl") if p.is_file()]
        for path in sorted(files, key=lambda p: p.stat().st_mtime)[:-MAX_TRACE_FILES]:
            try:
                path.unlink()
            except OSError:
                pass  # retention is best-effort


def summarize(trace: dict) -> str:
    """One-line summary: trace id, dim, tools, event count, duration."""
    dim = "-"
    tools: list[str] = []
    for e in trace.get("events", []):
        if e.get("event") == "route.done":
            dim = e.get("data", {}).get("dim", dim)
        if e.get("event") == "tool.call":
            tool = e.get("name", "?")
            if tool not in tools:
                tools.append(tool)
    return (f"[{trace.get('trace_id', '?')}] dim={dim} "
            f"tools={','.join(tools) or '-'} "
            f"events={len(trace.get('events', []))} "
            f"duration={trace.get('duration_ms', 0)}ms")


def load_trace(trace_dir: str, trace_id: str) -> dict | None:
    """Read one trace file; None when missing, unreadable, or non-object."""
    path = Path(trace_dir) / f"{trace_id}.jsonl"
    try:
        record = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    except (OSError, ValueError, IndexError):
        return None
    return record if isinstance(record, dict) else None


def list_traces(trace_dir: str, limit: int = 50) -> list[dict]:
    """Newest-first trace summaries, scanned from disk (no in-memory state)."""
    directory = Path(trace_dir)
    if not directory.is_dir():
        return []
    files = sorted(
        (p for p in directory.glob("*.jsonl") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )[:limit]
    traces = []
    for path in files:
        try:
            trace = json.loads(
                path.read_text(encoding="utf-8").splitlines()[0]
            )
        except (OSError, ValueError, IndexError):
            continue
        if not isinstance(trace, dict):
            continue  # corrupt / non-object file: skip, never 500
        traces.append({
            "trace_id": trace.get("trace_id", path.stem),
            "name": trace.get("name", ""),
            "started_at": trace.get("started_at", 0),
            "summary": summarize(trace),
        })
    return traces