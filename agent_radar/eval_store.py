"""Eval result persistence: save structured runs, list, diff, and gate.

Every eval run (route / quality) is archived as one JSON file under
EVAL_RESULTS_DIR with model config and threshold verdict, so regressions
are diffable instead of remembered.
"""
import itertools
import json
import os
import time
import uuid
from pathlib import Path

EVAL_RESULTS_DIR = "eval_results"

# Windows time.time() ticks at ~15.6ms, so back-to-back saves can carry the
# SAME epoch; a per-process sequence breaks that tie deterministically.
_SAVE_SEQ = itertools.count(1)


def default_thresholds() -> dict:
    """Gate thresholds; env-overridable (route >= 0.9, quality/multi_turn >= 0.7)."""
    return {
        "route": float(os.environ.get("AGENT_RADAR_EVAL_ROUTE_THRESHOLD",
                                      "0.9")),
        "quality": float(os.environ.get("AGENT_RADAR_EVAL_QUALITY_THRESHOLD",
                                        "0.7")),
        "multi_turn": float(os.environ.get(
            "AGENT_RADAR_EVAL_MULTI_THRESHOLD", "0.7")),
    }


def _eval_id(kind: str) -> str:
    return f"{kind}-{uuid.uuid4().hex[:8]}-{time.strftime('%Y%m%d%H%M%S')}"


def save_eval(kind: str, summary: dict, models: dict, thresholds: dict,
              results_dir: str = EVAL_RESULTS_DIR) -> str:
    """Persist one eval run; returns its id. summary may use either the
    route runner's "results" key or the quality runner's "cases" key —
    the stored schema always exposes "cases"."""
    eval_id = _eval_id(kind)
    record = {
        "id": eval_id,
        "kind": kind,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "epoch": time.time(),  # wall-clock ordering key
        "seq": next(_SAVE_SEQ),  # in-process tie-break (epoch clock is coarse)
        "models": models,
        "thresholds": thresholds,
        "accuracy": summary.get("accuracy", 0.0),
        "cases": summary.get("cases") or summary.get("results") or [],
    }
    record["passed_threshold"] = gate(record)
    path = Path(results_dir)
    path.mkdir(parents=True, exist_ok=True)
    # Atomic write (tmp + rename): a crashed writer never leaves a
    # half-readable eval file behind.
    tmp = path / f"{eval_id}.json.tmp"
    tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path / f"{eval_id}.json")
    return eval_id


def load_eval(eval_id: str,
              results_dir: str = EVAL_RESULTS_DIR) -> dict | None:
    """Read one eval record; None when missing, unreadable, or non-object."""
    try:
        text = (Path(results_dir) / f"{eval_id}.json").read_text(
            encoding="utf-8")
        record = json.loads(text)
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def list_evals(limit: int = 50,
               results_dir: str = EVAL_RESULTS_DIR,
               kind: str | None = None) -> list[dict]:
    """Newest-first eval metadata, scanned from disk.

    kind filters BEFORE the limit is applied (a global truncate-then-
    filter would drop the newest record of a rare kind)."""
    directory = Path(results_dir)
    if not directory.is_dir():
        return []
    records: list[tuple[Path, dict]] = []
    for path in directory.glob("*.json"):
        if not path.is_file():
            continue
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(record, dict):
            continue  # corrupt / non-object file: skip, never 500
        if kind is not None and record.get("kind") != kind:
            continue
        records.append((path, record))
    # Deterministic ordering: epoch (wall clock) then in-process seq;
    # name is the last resort for records from other processes.
    records.sort(
        key=lambda pr: (pr[1].get("epoch") or pr[0].stat().st_mtime,
                        pr[1].get("seq", 0), pr[0].name),
        reverse=True,
    )
    return [{
        "id": record.get("id", path.stem),
        "kind": record.get("kind", "?"),
        "timestamp": record.get("timestamp", ""),
        "accuracy": record.get("accuracy", 0.0),
        # The verdict travels with the item: frontend coloring must not
        # re-derive it from hardcoded thresholds (env can override them).
        "passed_threshold": bool(record.get("passed_threshold", False)),
    } for path, record in records[:limit]]


def diff_evals(a: dict, b: dict) -> dict:
    """Case-level diff, aligned by question text (never by index)."""
    a_by_q = {c.get("question"): c for c in a.get("cases", [])}
    b_by_q = {c.get("question"): c for c in b.get("cases", [])}
    regressions, improvements = [], []
    for q in a_by_q:
        if q not in b_by_q:
            continue
        was, now = a_by_q[q].get("passed"), b_by_q[q].get("passed")
        if was and not now:
            regressions.append(b_by_q[q])
        elif not was and now:
            improvements.append(b_by_q[q])
    removed = [a_by_q[q] for q in a_by_q if q not in b_by_q]
    added = [b_by_q[q] for q in b_by_q if q not in a_by_q]
    return {
        "regressions": regressions,
        "improvements": improvements,
        "removed": removed,
        "added": added,
        "accuracy_change": b.get("accuracy", 0.0) - a.get("accuracy", 0.0),
    }


def gate(eval_dict: dict) -> bool:
    """True when accuracy meets the kind's threshold; unknown kind -> False."""
    kind = eval_dict.get("kind", "?")
    thresholds = eval_dict.get("thresholds", {})
    if kind not in thresholds:
        return False
    return eval_dict.get("accuracy", 0.0) >= thresholds[kind]
