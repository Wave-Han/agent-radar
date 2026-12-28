from agent_radar import cli
from agent_radar.agent.loop import Answer
from agent_radar.config import Config
from agent_radar.data.github_client import GitHubClient
from agent_radar.llm.client import ResilientClient, ZhipuChatClient
from agent_radar.store.db import init_db
from agent_radar.store.profile import save_profile


def test_build_registry_registers_all_tools(tmp_db):
    init_db(tmp_db)
    reg = cli.build_registry(tmp_db, GitHubClient())
    assert {
        "github_stats", "read_profile", "update_profile",
        "read_memory", "write_memory", "search_docs",
    } <= set(reg.names())
    # Without a searcher the search tool is not registered (graceful degrade).
    assert "web_search" not in reg.names()


def test_build_registry_registers_web_search_with_searcher(tmp_db):
    init_db(tmp_db)
    reg = cli.build_registry(tmp_db, GitHubClient(),
                             searcher=lambda q, count=5: [])
    assert "web_search" in reg.names()


def test_expert_tools_resolve_against_real_registry(tmp_db):
    # Guard: any EXPERT_TOOLS name that drifts from a real registered tool
    # fails here at test time, instead of KeyError on every expert turn.
    from agent_radar.agent.experts import EXPERT_TOOLS

    init_db(tmp_db)
    reg = cli.build_registry(tmp_db, GitHubClient(),
                             searcher=lambda q, count=5: [])
    for dim, names in EXPERT_TOOLS.items():
        assert set(reg.subset(names).names()) == set(names), dim


def test_onboard_skips_when_role_exists(tmp_db, monkeypatch):
    init_db(tmp_db)
    save_profile(tmp_db, {"role": "backend"})
    # If onboard prompts, this raises and fails the test.
    monkeypatch.setattr(
        "builtins.input",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not prompt")),
    )
    cli.onboard_profile(tmp_db)


def _cfg(deepseek_key):
    return Config(
        zhipu_api_key="fake", github_token=None, model="glm-4",
        db_path="x.db", deepseek_api_key=deepseek_key,
    )


def test_build_client_wraps_resilient_when_deepseek_configured():
    client = cli.build_client(_cfg("ds-key"))
    assert isinstance(client, ResilientClient)


def test_build_client_returns_primary_when_no_deepseek():
    client = cli.build_client(_cfg(None))
    assert isinstance(client, ZhipuChatClient)


class _BadLoop:
    def run(self, user, history=None):
        raise RuntimeError("boom")


class _GoodLoop:
    def run(self, user, history=None):
        return Answer(content="hello", tools_used=["github_stats"])


def test_run_turn_catches_exception(capsys):
    assert cli.run_turn(_BadLoop(), "hi") is None
    assert "模型调用失败" in capsys.readouterr().out


def test_run_turn_returns_answer():
    ans = cli.run_turn(_GoodLoop(), "hi")
    assert ans.content == "hello"
    assert ans.tools_used == ["github_stats"]


def test_build_orchestrator_returns_orchestrator():
    from agent_radar.agent.orchestrator import Orchestrator

    class _C:
        def chat(self, m, t, tool_choice="auto"):
            from agent_radar.llm.client import ChatResponse
            return ChatResponse(content="general")

    orch = cli.build_orchestrator(_C(), object())  # registry unused at construction
    assert isinstance(orch, Orchestrator)


def test_print_answer_summary_includes_trace_and_tokens(capsys):
    from agent_radar.agent.loop import Answer
    from agent_radar.cli import print_answer_summary

    print_answer_summary(Answer(content="x", tools_used=["web_search"],
                                 total_tokens=42,
                                 trace_id="abcd1234-20261228000000"))
    out = capsys.readouterr().out
    assert "abcd1234" in out and "42" in out and "web_search" in out


def test_run_turn_passes_history_to_orchestrator():
    from agent_radar.agent.loop import Answer
    from agent_radar.cli import run_turn

    calls = {}

    class _FakeLoop:
        def run(self, user, history=None):
            calls["history"] = history
            return Answer(content="ok")

    hist = [{"role": "user", "content": "q1"},
             {"role": "assistant", "content": "a1"}]
    run_turn(_FakeLoop(), "q2", history=hist)
    assert calls["history"] == hist


def test_run_turn_without_history_keeps_call_compatible():
    from agent_radar.agent.loop import Answer
    from agent_radar.cli import run_turn

    class _FakeLoop:
        def run(self, user, history=None):
            assert history is None
            return Answer(content="ok")

    assert run_turn(_FakeLoop(), "hi").content == "ok"


def test_build_summarizer_none_without_key():
    from agent_radar.cli import _build_summarizer
    from agent_radar.config import Config

    cfg = Config(zhipu_api_key="", github_token=None, model="m", db_path="x")
    assert _build_summarizer(cfg) is None
