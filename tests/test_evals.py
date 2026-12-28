from agent_radar.agent.experts import DIMENSIONS
from agent_radar.evals import EVAL_CASES, print_report, run_evals


def test_eval_cases_well_formed():
    questions = [q for q, _ in EVAL_CASES]
    assert len(EVAL_CASES) >= 12
    assert len(set(questions)) == len(questions)  # unique questions
    assert {exp for _, exp in EVAL_CASES} == set(DIMENSIONS)  # covers all dims
    assert all(exp in DIMENSIONS for _, exp in EVAL_CASES)


def test_run_evals_all_correct():
    mapping = {"甲?": "trend", "乙?": "jobs"}
    summary = run_evals(mapping.get,
                        cases=[("甲?", "trend"), ("乙?", "jobs")])
    assert summary["total"] == 2
    assert summary["passed"] == 2
    assert summary["accuracy"] == 1.0
    assert summary["by_dim"] == {"trend": {"passed": 1, "total": 1},
                                 "jobs": {"passed": 1, "total": 1}}


def test_run_evals_records_failures():
    summary = run_evals(lambda q: "learning", cases=[("甲?", "trend")])
    assert summary["passed"] == 0
    assert summary["accuracy"] == 0.0
    fail = summary["results"][0]
    assert fail["expected"] == "trend"
    assert fail["actual"] == "learning"
    assert fail["passed"] is False


def test_print_report_outputs_accuracy_and_failures(capsys):
    summary = run_evals(lambda q: "learning",
                        cases=[("甲?", "trend"), ("乙?", "learning")])
    print_report(summary)
    out = capsys.readouterr().out
    assert "准确率: 1/2" in out
    assert "FAIL" in out
    assert "实际=learning" in out


def test_main_persists_route_eval(tmp_path, monkeypatch):
    import json

    import agent_radar.evals as evals_mod
    from agent_radar.config import Config

    fake_summary = {
        "accuracy": 0.5,
        "results": [
            {"question": "q1", "expected": "trend", "actual": "trend",
             "passed": True},
            {"question": "q2", "expected": "jobs", "actual": "trend",
             "passed": False},
        ],
        "total": 2, "passed": 1, "by_dim": {},
    }
    monkeypatch.setattr(evals_mod, "run_evals", lambda route_fn: fake_summary)
    monkeypatch.setattr(
        "agent_radar.config.load_config",
        lambda *a, **k: Config(zhipu_api_key="k", github_token=None,
                               model="glm-5.3",
                               db_path=str(tmp_path / "x.db")),
    )

    class _StubClient:
        # Construction is legit (orchestrator needs a client); chat is
        # never called because run_evals is faked.
        def chat(self, *a, **k):
            raise AssertionError("no LLM chat expected in this test")

    monkeypatch.setattr("agent_radar.cli.build_client",
                        lambda cfg: _StubClient())
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path / "evals"))
    evals_mod.main()
    files = list((tmp_path / "evals").glob("route-*.json"))
    assert len(files) == 1
    saved = json.loads(files[0].read_text(encoding="utf-8"))
    assert saved["models"]["model"] == "glm-5.3"
    assert saved["passed_threshold"] is False  # 0.5 < 0.9
    assert len(saved["cases"]) == 2  # failed case persisted too
