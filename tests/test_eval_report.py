import pytest

from agent_radar.eval_report import main
from agent_radar.eval_store import save_eval


def _seed(tmp_path, acc, kind="route", cases=()):
    # thresholds must cover every kind: a record missing its own kind's
    # threshold makes gate() return False even at accuracy 1.0.
    return save_eval(kind, {"accuracy": acc, "cases": list(cases),
                            "total": len(cases),
                            "passed": int(acc * max(len(cases), 1))},
                     models={},
                     thresholds={"route": 0.9, "quality": 0.7,
                                 "multi_turn": 0.7},
                     results_dir=str(tmp_path))


def test_diff_prints_regression_marker(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path))
    _seed(tmp_path, 0.5, cases=[{"question": "q1", "passed": True}])
    _seed(tmp_path, 0.0, cases=[{"question": "q1", "passed": False}])
    main(["diff"])
    out = capsys.readouterr().out
    assert "PASS→FAIL" in out and "q1" in out


def _seed_three_kinds(tmp_path):
    _seed(tmp_path, 1.0)                       # route
    _seed(tmp_path, 1.0, kind="quality")        # quality
    _seed(tmp_path, 1.0, kind="multi_turn")     # multi_turn


def test_gate_green(tmp_path, capsys, monkeypatch):
    # Round 24: three kinds must all be present and passing.
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path))
    _seed_three_kinds(tmp_path)
    main(["gate"])
    assert "PASS" in capsys.readouterr().out


def test_gate_missing_kind_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path))
    _seed(tmp_path, 1.0)  # only route, no quality
    with pytest.raises(SystemExit) as e:
        main(["gate"])
    assert e.value.code != 0


def test_gate_below_threshold_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path))
    _seed(tmp_path, 0.5)                      # route below 0.9
    _seed(tmp_path, 1.0, kind="quality")
    with pytest.raises(SystemExit) as e:
        main(["gate"])
    assert e.value.code != 0


def test_list_prints_ids(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path))
    _seed(tmp_path, 0.9)
    main(["list"])
    assert "route-" in capsys.readouterr().out


def test_diff_detects_quality_kind_regression(tmp_path, capsys, monkeypatch):
    # Pin the quality path end-to-end: records as main stores them carry a
    # derived case-level "passed"; diff must flag its regressions.
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path))
    _seed(tmp_path, 1.0, kind="quality", cases=[
        {"question": "q1", "passed": True,
         "judge": {"passed": 2, "total": 2}}])
    _seed(tmp_path, 0.5, kind="quality", cases=[
        {"question": "q1", "passed": False,
         "judge": {"passed": 1, "total": 2}}])
    main(["diff"])
    out = capsys.readouterr().out
    assert "PASS→FAIL" in out and "q1" in out


def test_diff_survives_gbk_redirected_stdout(tmp_path, monkeypatch):
    # Round-14 bug class: the ⚠️ / → characters must not UnicodeEncodeError
    # when stdout is GBK (Windows `python -m ... > file` / `| tee`).
    import io
    import sys

    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path))
    _seed(tmp_path, 0.5, cases=[{"question": "q1", "passed": True}])
    _seed(tmp_path, 0.0, cases=[{"question": "q1", "passed": False}])
    fake = io.TextIOWrapper(io.BytesIO(), encoding="gbk")
    old = sys.stdout
    sys.stdout = fake
    try:
        main(["diff"])  # must not raise
    finally:
        sys.stdout = old
        fake.close()


def test_gate_finds_old_route_among_many_quality_runs(tmp_path, monkeypatch):
    # list_evals truncated BEFORE kind filtering: with 60 newer quality
    # records the newest route fell off the list and gate would falsely
    # report "missing route". Kind-filtered lookup must find it.
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path))
    _seed(tmp_path, 1.0)                       # the lone route (oldest)
    for _ in range(60):
        _seed(tmp_path, 0.9, kind="quality")   # 60 newer quality records
    _seed(tmp_path, 1.0, kind="multi_turn")    # third kind present
    main(["gate"])  # must not SystemExit about missing route


def test_cross_kind_diff_prints_warning(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path))
    route_id = _seed(tmp_path, 0.9)
    quality_id = _seed(tmp_path, 1.0, kind="quality")
    main(["diff", route_id, quality_id])
    assert "kind" in capsys.readouterr().out   # explicit cross-kind note


def test_latest_two_same_kind_finds_kind_beyond_global_limit(tmp_path, monkeypatch):
    # 22a deferred: the picker used a global list_evals(limit=50) — with
    # 50 newer records of another kind, the newest kind's SECOND record
    # fell off the list and diff silently reported "no records".
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path))
    _seed(tmp_path, 0.5, kind="quality")     # older quality
    for _ in range(50):
        _seed(tmp_path, 1.0)                # 50 newer route records
    _seed(tmp_path, 0.9, kind="quality")    # NEWEST record: quality
    from agent_radar.eval_report import _latest_two_same_kind
    pair = _latest_two_same_kind()
    assert pair is not None, "quality pair exists, just globally truncated"
    assert [i["accuracy"] for i in pair] == [0.5, 0.9]  # older baseline first


def test_cross_kind_diff_warning_matches_behavior(tmp_path, capsys, monkeypatch):
    # The note must describe real behavior: the case-level output IS
    # shown (non-overlapping case sets appear as removed/added).
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path))
    route_id = _seed(tmp_path, 0.9, cases=[
        {"question": "rq", "passed": True}])
    quality_id = _seed(tmp_path, 1.0, kind="quality", cases=[
        {"question": "qq", "passed": True}])
    main(["diff", route_id, quality_id])
    out = capsys.readouterr().out
    assert "kind 不同" in out
    assert "route" in out and "quality" in out
    # case-level output IS shown for non-overlapping case sets
    assert "- removed" in out or "+ added" in out
    # the old wording that denied it must be gone
    assert "仅展示各自 accuracy" not in out



def test_latest_two_same_kind_returns_none_when_newest_kind_singular(tmp_path, monkeypatch):
    # Round-23 semantic tightening: when the NEWEST kind has only one
    # record, diff reports which kind came up short instead of silently
    # falling back to another kind's pair.
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path))
    _seed(tmp_path, 0.9)                      # one route (older)
    _seed(tmp_path, 0.8, kind="quality")     # newest: quality, only 1
    from agent_radar.eval_report import _latest_two_same_kind
    pair = _latest_two_same_kind()
    assert pair is None  # quality lacks a second record — no fallback


def test_gate_requires_all_three_kinds(tmp_path, monkeypatch):
    # Round 24: gate is three-way — a missing multi_turn record is a red
    # flag, not silently ignored.
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path))
    _seed(tmp_path, 1.0)                      # route only
    _seed(tmp_path, 1.0, kind="quality")
    with pytest.raises(SystemExit) as e:
        main(["gate"])
    assert e.value.code != 0


def test_gate_green_with_all_three_kinds(tmp_path, capsys, monkeypatch):
    # Replaces the old two-kind green: seeds all three, gate passes.
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path))
    _seed_three_kinds(tmp_path)
    main(["gate"])
    out = capsys.readouterr().out
    assert "multi_turn" in out  # dynamic green message names all kinds
