"""Tests for answer-quality evals (LLM-as-judge)."""
from agent_radar.eval_quality import (
    QUALITY_CASES,
    _parse_judge_response,
    judge_answer,
    run_quality_evals,
)


def test_quality_cases_well_formed():
    assert len(QUALITY_CASES) >= 5
    for case in QUALITY_CASES:
        assert "question" in case
        assert "criteria" in case
        assert len(case["criteria"]) >= 2
        assert all(isinstance(c, str) and c for c in case["criteria"])


def test_parse_judge_response_full():
    text = "标准1: PASS\n标准2: FAIL\n标准3: PASS\n总分: 2/3"
    result = _parse_judge_response(text, 3)
    assert result["results"] == [True, False, True]
    assert result["passed"] == 2
    assert result["total"] == 3


def test_parse_judge_response_missing_lines():
    text = "标准1: PASS\n总分: 1/3"
    result = _parse_judge_response(text, 3)
    assert result["results"] == [True, None, None]
    assert result["passed"] == 1
    assert result["total"] == 3


def test_parse_judge_response_garbage():
    result = _parse_judge_response("garbage output", 2)
    assert result["results"] == [None, None]
    assert result["passed"] == 0


def test_judge_answer_calls_client():
    from agent_radar.llm.client import ChatResponse

    class _FakeClient:
        def chat(self, messages, tools, tool_choice="auto"):
            return ChatResponse(content="标准1: PASS\n标准2: PASS\n总分: 2/2")

    result = judge_answer(_FakeClient(), "q", ["c1", "c2"], "answer")
    assert result["passed"] == 2
    assert result["total"] == 2


def test_run_quality_evals_with_fakes():
    from agent_radar.agent.loop import Answer
    from agent_radar.llm.client import ChatResponse

    class _FakeOrch:
        def run(self, msg, history=None):
            return Answer(content="这是一个好回答", tools_used=[])

    class _FakeClient:
        def chat(self, messages, tools, tool_choice="auto"):
            return ChatResponse(content="标准1: PASS\n标准2: FAIL\n总分: 1/2")

    cases = [{"question": "q", "criteria": ["c1", "c2"]}]
    summary = run_quality_evals(_FakeOrch(), _FakeClient(), cases)
    assert summary["total_criteria"] == 2
    assert summary["passed_criteria"] == 1
    assert summary["accuracy"] == 0.5
    assert summary["cases"][0]["judge"]["results"] == [True, False]


def test_main_persists_quality_eval(tmp_path, monkeypatch):
    import json

    import agent_radar.eval_quality as eq_mod
    from agent_radar.config import Config

    fake_summary = {
        "cases": [{"question": "q1", "tools_used": [], "total_tokens": 0,
                   "answer_preview": "答案",
                   "judge": {"passed": 1, "total": 1, "results": [True]}}],
        "total_criteria": 1, "passed_criteria": 1, "accuracy": 1.0,
    }
    monkeypatch.setattr(eq_mod, "run_quality_evals",
                        lambda orch, client, cases=None: fake_summary)
    monkeypatch.setattr(
        "agent_radar.config.load_config",
        lambda *a, **k: Config(zhipu_api_key="k", github_token=None,
                               model="glm-5.3",
                               db_path=str(tmp_path / "x.db")),
    )
    monkeypatch.setenv("AGENT_RADAR_EVAL_RESULTS_DIR", str(tmp_path / "evals"))
    eq_mod.main()
    files = list((tmp_path / "evals").glob("quality-*.json"))
    assert len(files) == 1
    saved = json.loads(files[0].read_text(encoding="utf-8"))
    assert saved["kind"] == "quality"
    assert saved["passed_threshold"] is True  # 1.0 >= 0.7
    assert saved["cases"][0]["question"] == "q1"


def test_main_derives_case_level_passed_for_diff():
    # Quality summaries carry verdicts inside judge.passed/judge.total;
    # main must normalize to a case-level "passed" before saving so
    # eval_report diff/show can flag regressions (review finding:
    # they were structurally blind for quality records).
    import pytest

    import agent_radar.eval_quality as eq_mod
    from agent_radar.config import Config

    fake_summary = {
        "cases": [{"question": "q1", "tools_used": [], "total_tokens": 0,
                   "answer_preview": "答案",
                   "judge": {"passed": 1, "total": 2,
                             "results": [True, False]}}],
        "total_criteria": 2, "passed_criteria": 1, "accuracy": 0.5,
    }
    captured = {}

    def _capture_save(kind, summary, models, thresholds, results_dir):
        captured.update(summary)
        return "quality-fake-id"

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(eq_mod, "run_quality_evals",
                   lambda orch, client, cases=None: fake_summary)
        mp.setattr("agent_radar.config.load_config",
                   lambda *a, **k: Config(zhipu_api_key="k",
                                          github_token=None,
                                          model="glm-5.3", db_path="x.db"))
        mp.setattr("agent_radar.cli.build_client", lambda cfg: object())
        mp.setattr("agent_radar.eval_store.save_eval", _capture_save)
        eq_mod.main()
    assert captured["cases"][0]["passed"] is False  # 1/2 derived
