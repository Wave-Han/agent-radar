import time

from agent_radar.eval_store import (
    default_thresholds, diff_evals, gate, list_evals, load_eval, save_eval,
)


def _summary(accuracy, cases):
    return {"accuracy": accuracy, "cases": cases,
            "total": len(cases), "passed": int(accuracy * len(cases))}


def test_save_load_roundtrip_schema(tmp_path):
    sid = save_eval("route", _summary(1.0, [
        {"question": "q1", "expected": "trend", "actual": "trend",
         "passed": True},
    ]), models={"model": "glm-5.3"},
        thresholds={"route": 0.9, "quality": 0.7},
        results_dir=str(tmp_path))
    assert sid.startswith("route-")
    loaded = load_eval(sid, results_dir=str(tmp_path))
    assert loaded["id"] == sid
    assert loaded["kind"] == "route"
    assert loaded["models"]["model"] == "glm-5.3"
    assert loaded["thresholds"]["route"] == 0.9
    assert loaded["passed_threshold"] is True
    assert loaded["cases"][0]["question"] == "q1"


def test_save_normalizes_route_results_key(tmp_path):
    # run_evals uses "results"; the stored schema always uses "cases".
    sid = save_eval("route", {
        "accuracy": 0.5,
        "results": [{"question": "q1", "passed": True}],
        "total": 1, "passed": 1,
    }, models={}, thresholds={"route": 0.9, "quality": 0.7},
        results_dir=str(tmp_path))
    loaded = load_eval(sid, results_dir=str(tmp_path))
    assert loaded["cases"][0]["question"] == "q1"


def test_list_newest_first_and_missing_dir(tmp_path):
    assert list_evals(results_dir=str(tmp_path)) == []
    for acc in (0.5, 0.9):
        save_eval("route", _summary(acc, []), models={},
                  thresholds={"route": 0.9}, results_dir=str(tmp_path))
        time.sleep(0.01)
    items = list_evals(results_dir=str(tmp_path))
    assert len(items) == 2
    assert items[0]["accuracy"] == 0.9  # newest first


def test_diff_aligns_by_question_text():
    a = {"accuracy": 0.5, "cases": [
        {"question": "q1", "passed": True},
        {"question": "q2", "passed": True},
    ]}
    b = {"accuracy": 0.5, "cases": [
        {"question": "q1", "passed": False},   # regression
        {"question": "q3", "passed": True},    # added (q2 removed)
    ]}
    d = diff_evals(a, b)
    assert [c["question"] for c in d["regressions"]] == ["q1"]
    assert d["improvements"] == []
    assert [c["question"] for c in d["removed"]] == ["q2"]
    assert [c["question"] for c in d["added"]] == ["q3"]


def test_gate_boundary_is_inclusive():
    t = {"route": 0.9, "quality": 0.7}
    assert gate({"kind": "route", "accuracy": 0.9, "thresholds": t}) is True
    assert gate({"kind": "route", "accuracy": 0.89, "thresholds": t}) is False
    assert gate({"kind": "quality", "accuracy": 0.7, "thresholds": t}) is True
    assert gate({"kind": "mystery", "accuracy": 1.0, "thresholds": t}) is False


def test_default_thresholds_env_override(monkeypatch):
    monkeypatch.setenv("AGENT_RADAR_EVAL_ROUTE_THRESHOLD", "0.95")
    t = default_thresholds()
    assert t["route"] == 0.95
    assert t["quality"] == 0.7


def test_save_is_atomic_no_tmp_leftover(tmp_path):
    # Atomic write (tmp + rename): a crashed writer can never leave a
    # half-written trace/eval file, and no .tmp files linger.
    save_eval("route", {"accuracy": 1.0, "cases": []}, models={},
              thresholds={"route": 0.9}, results_dir=str(tmp_path))
    save_eval("route", {"accuracy": 0.5, "cases": []}, models={},
              thresholds={"route": 0.9}, results_dir=str(tmp_path))
    assert not list(tmp_path.glob("*.tmp"))
    assert len(list(tmp_path.glob("*.json"))) == 2


def test_list_skips_non_dict_json_files(tmp_path):
    # A corrupt / non-object JSON file in the dir must not 500 the list.
    (tmp_path / "eval-broken.json").write_text("[1, 2, 3]", encoding="utf-8")
    (tmp_path / "eval-null.json").write_text("null", encoding="utf-8")
    save_eval("route", {"accuracy": 1.0, "cases": []}, models={},
              thresholds={"route": 0.9}, results_dir=str(tmp_path))
    items = list_evals(results_dir=str(tmp_path))
    assert len(items) == 1  # only the valid record survives listing


def test_load_trace_returns_none_for_non_dict(tmp_path):
    (tmp_path / "route-bad-20261230000000.json").write_text(
        "not even json", encoding="utf-8")
    # eval_store's load_eval path
    from agent_radar.eval_store import load_eval
    assert load_eval("route-bad-20261230000000", results_dir=str(tmp_path)) is None


def test_retention_caps_trace_files(tmp_path):
    # traces/ must not grow unbounded: writes prune the oldest files
    # beyond MAX_TRACE_FILES.
    from agent_radar.agent import tracing
    cap = tracing.MAX_TRACE_FILES
    for i in range(cap + 10):
        c = tracing.TraceCollector(trace_dir=str(tmp_path), name=f"t{i}")
        c.emit("run.start", tracing.new_span_id(), "", "run", {})
        c.finish()
    files = list(tmp_path.glob("*.jsonl"))
    assert len(files) <= tracing.MAX_TRACE_FILES


def test_list_evals_returns_passed_threshold(tmp_path):
    # 22b deferred: frontend PASS/FAIL colors hardcode 0.9/0.7 while the
    # backend thresholds are env-overridable — list items must carry the
    # verdict.
    save_eval("route", {"accuracy": 0.5, "cases": []}, models={},
              thresholds={"route": 0.9, "quality": 0.7},
              results_dir=str(tmp_path))
    items = list_evals(results_dir=str(tmp_path))
    assert items[0]["passed_threshold"] is False
    save_eval("route", {"accuracy": 0.95, "cases": []}, models={},
              thresholds={"route": 0.9, "quality": 0.7},
              results_dir=str(tmp_path))
    items = list_evals(results_dir=str(tmp_path))
    assert items[0]["passed_threshold"] is True  # newest first


def test_default_thresholds_include_multi_turn(monkeypatch):
    monkeypatch.delenv("AGENT_RADAR_EVAL_MULTI_THRESHOLD", raising=False)
    t = default_thresholds()
    assert t["multi_turn"] == 0.7
    assert t["route"] == 0.9 and t["quality"] == 0.7
    monkeypatch.setenv("AGENT_RADAR_EVAL_MULTI_THRESHOLD", "0.85")
    assert default_thresholds()["multi_turn"] == 0.85
