import pytest

from agent_radar.eval_report import main
from agent_radar.eval_store import save_eval


def _seed(tmp_path, acc, kind="route", cases=()):
    return save_eval(kind, {"accuracy": acc, "cases": list(cases),
                            "total": len(cases),
                            "passed": int(acc * max(len(cases), 1))},
                     models={}, thresholds={"route": 0.9, "quality": 0.7},
                     results_dir=str(tmp_path))


def test_diff_prints_regression_marker(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path))
    _seed(tmp_path, 0.5, cases=[{"question": "q1", "passed": True}])
    _seed(tmp_path, 0.0, cases=[{"question": "q1", "passed": False}])
    main(["diff"])
    out = capsys.readouterr().out
    assert "PASS→FAIL" in out and "q1" in out


def test_gate_green(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path))
    _seed(tmp_path, 1.0)
    _seed(tmp_path, 1.0, kind="quality")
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
    main(["gate"])  # must not SystemExit about missing route


def test_cross_kind_diff_prints_warning(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path))
    route_id = _seed(tmp_path, 0.9)
    quality_id = _seed(tmp_path, 1.0, kind="quality")
    main(["diff", route_id, quality_id])
    assert "kind" in capsys.readouterr().out   # explicit cross-kind note
