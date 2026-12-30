import json
import threading

from agent_radar.agent.tracing import (
    TraceCollector, list_traces, load_trace, new_span_id, summarize,
)


def test_emit_collects_and_finish_writes_single_line_json(tmp_path):
    c = TraceCollector(trace_dir=str(tmp_path))
    span = new_span_id()
    c.emit("run.start", span, "", "orchestrator.run", {"question": "薪资?"})
    c.emit("tool.result", new_span_id(), span, "web_search",
           {"preview": "x" * 5000})
    trace = c.finish({"summary": "done"})
    path = tmp_path / f"{c.trace_id}.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1  # single-line JSON file
    obj = json.loads(lines[0])
    assert obj["trace_id"] == c.trace_id
    assert len(obj["events"]) == 2
    # privacy clip: 5000-char value stored clipped
    stored = obj["events"][1]["data"]["preview"]
    assert len(stored) <= 200


def test_emit_is_thread_safe_under_concurrency(tmp_path):
    c = TraceCollector(trace_dir=str(tmp_path))

    def worker(tag: int) -> None:
        for i in range(50):
            c.emit("tool.call", new_span_id(), "", f"t{tag}-{i}", {})

    threads = [threading.Thread(target=worker, args=(t,)) for t in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    trace = c.finish()
    assert len(trace["events"]) == 200  # nothing lost


def test_summarize_single_line():
    trace = {"trace_id": "abc", "events": [
        {"event": "route.done", "name": "route", "data": {"dim": "jobs"}},
        {"event": "tool.call", "name": "web_search"},
        {"event": "tool.call", "name": "read_profile"},
    ], "duration_ms": 1234}
    line = summarize(trace)
    assert "abc" in line and "web_search" in line and "1234" in line
    assert "jobs" in line


def test_list_and_load_scan_directory(tmp_path):
    for i in range(3):
        c = TraceCollector(trace_dir=str(tmp_path), name=f"run{i}")
        c.emit("run.start", new_span_id(), "", "run", {})
        c.finish()
    traces = list_traces(str(tmp_path))
    assert len(traces) == 3
    loaded = load_trace(str(tmp_path), traces[0]["trace_id"])
    assert loaded["trace_id"] == traces[0]["trace_id"]

def test_emit_clips_nested_dict_and_list_strings(tmp_path):
    # tool.call sends {"args": {...}} — nested user content must be
    # clipped too, not just top-level values.
    c = TraceCollector(trace_dir=str(tmp_path))
    c.emit("tool.call", new_span_id(), "", "write_memory",
           {"args": {"content": "x" * 5000}, "tags": ["y" * 5000]})
    trace = c.finish()
    data = trace["events"][0]["data"]
    assert len(data["args"]["content"]) <= 200
    assert len(data["tags"][0]) <= 200


def test_finish_swallows_write_errors_and_returns_trace(tmp_path, capsys):
    # Tracing must never break the product path: a full disk or an
    # unwritable trace dir degrades to a stderr warning, not an
    # exception that replaces the answer.
    from unittest.mock import patch

    c = TraceCollector(trace_dir=str(tmp_path))
    c.emit("run.start", new_span_id(), "", "run", {})
    with patch("pathlib.Path.write_text", side_effect=OSError("disk full")):
        trace = c.finish()  # must not raise
    assert len(trace["events"]) == 1
    assert "disk full" in capsys.readouterr().err


def test_prune_failure_is_not_misattributed_as_write_failure(tmp_path, capsys, monkeypatch):
    # 22a deferred: prune ran inside the write try/except OSError — a
    # stat race during pruning printed "[trace] write failed" for a
    # write that had succeeded. Prune failures must stay silent.
    from agent_radar.agent import tracing

    def racing_prune(self):
        raise OSError("stat race")

    monkeypatch.setattr(tracing.TraceCollector, "_prune_old_files", racing_prune)
    c = tracing.TraceCollector(trace_dir=str(tmp_path))
    c.emit("run.start", tracing.new_span_id(), "", "run", {})
    c.finish()  # must not raise; write itself succeeded
    assert "write failed" not in capsys.readouterr().err
    assert list(tmp_path.glob("*.jsonl"))  # the trace file exists
