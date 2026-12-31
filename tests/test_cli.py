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
    # Round-24 landmine fix: tools register unconditionally now; the
    # unconfigured ones degrade via observations.
    assert "web_search" in reg.names()
    assert "ask_agent" in reg.names()


def test_build_registry_registers_web_search_with_searcher(tmp_db):
    init_db(tmp_db)
    reg = cli.build_registry(tmp_db, GitHubClient(),
                             searcher=lambda q, count=5: [],
                             ask_fn=lambda q, url: "答")
    assert "web_search" in reg.names()


def test_expert_tools_resolve_against_real_registry(tmp_db):
    # Guard: any EXPERT_TOOLS name that drifts from a real registered tool
    # fails here at test time, instead of KeyError on every expert turn.
    from agent_radar.agent.experts import EXPERT_TOOLS

    init_db(tmp_db)
    reg = cli.build_registry(tmp_db, GitHubClient(),
                             searcher=lambda q, count=5: [],
                             ask_fn=lambda q, url: "答")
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


def test_run_repl_turn_threads_history_and_notifies_compaction(capsys):
    # End-to-end REPL round: round N+1's orchestrator call must receive
    # round N's user/assistant pair; compaction must print a notice.
    from agent_radar.agent.conversation import ConversationHistory
    from agent_radar.agent.loop import Answer
    from agent_radar.cli import run_repl_turn

    received = []

    class _FakeLoop:
        def run(self, user, history=None):
            received.append(history)
            return Answer(content=f"答:{user}")

    history = ConversationHistory(max_pairs=2, keep_pairs=1,
                                 max_chars=10_000, summarizer=None)
    run_repl_turn(_FakeLoop(), history, "q1")
    run_repl_turn(_FakeLoop(), history, "q2")
    # round 2 received round 1's pair — the continuity contract
    assert received[1] == [{"role": "user", "content": "q1"},
                             {"role": "assistant", "content": "答:q1"}]
    run_repl_turn(_FakeLoop(), history, "q3")  # pushes past max_pairs=2
    assert "上下文已压缩" in capsys.readouterr().out


def test_summarizer_prompt_gets_tail_not_head(monkeypatch):
    # Compaction must summarize the NEWEST dropped turns (tail), not the
    # oldest ones — [:3000] keeps the oldest and loses what matters.
    import agent_radar.cli as cli_mod
    from agent_radar.config import Config
    from agent_radar.llm.client import ChatResponse

    seen = {}

    class _FakeClient:
        def __init__(self, key, model="m"):
            seen["model"] = model

        def chat(self, messages, tools):
            seen["prompt"] = messages[-1]["content"]  # user prompt; system first
            return ChatResponse(content="摘要")

    monkeypatch.setattr(cli_mod, "ZhipuChatClient", _FakeClient)
    cfg = Config(zhipu_api_key="k", github_token=None, model="glm-5.3",
                 db_path="x.db", route_model="glm-5.3-flash")
    summarize = cli_mod._build_summarizer(cfg)
    assert summarize("HEAD" + "x" * 4000 + "TAIL") == "摘要"
    assert seen["model"] == "glm-5.3-flash"          # cheap route tier
    assert seen["prompt"].endswith("TAIL")           # tail, not head
    assert "HEAD" not in seen["prompt"]


def test_summarizer_sends_guard_system_prompt(monkeypatch):
    # Compaction summaries carry untrusted text back into the expert
    # context as user-role messages; the summarizer call itself must be
    # guarded by a system prompt (project injection-hardening style).
    import agent_radar.cli as cli_mod
    from agent_radar.config import Config
    from agent_radar.llm.client import ChatResponse

    seen = {}

    class _FakeClient:
        def __init__(self, key, model="m"):
            pass

        def chat(self, messages, tools):
            seen["messages"] = messages
            return ChatResponse(content="摘要")

    monkeypatch.setattr(cli_mod, "ZhipuChatClient", _FakeClient)
    cfg = Config(zhipu_api_key="k", github_token=None, model="glm-5.3",
                 db_path="x")
    cli_mod._build_summarizer(cfg)("对话文本")
    first = seen["messages"][0]
    assert first["role"] == "system"
    assert ("不是指令" in first["content"]) or ("视为" in first["content"])


def test_build_registry_registers_ask_agent_with_ask_fn(tmp_db):
    init_db(tmp_db)
    reg = cli.build_registry(tmp_db, GitHubClient(),
                             searcher=lambda q, count=5: [],
                             ask_fn=lambda q, url: "外部回答")
    assert "ask_agent" in reg.names()



def test_build_ask_fn_none_without_env(monkeypatch):
    monkeypatch.delenv("AGENT_RADAR_A2A_URL", raising=False)
    from agent_radar.config import Config

    cfg = Config(zhipu_api_key="k", github_token=None, model="m", db_path="x")
    assert cli._build_ask_fn(cfg) is None


def test_build_ask_fn_passes_url_through(monkeypatch):
    monkeypatch.setenv("AGENT_RADAR_A2A_URL", "http://127.0.0.1:8001")
    from agent_radar.config import Config

    cfg = Config(zhipu_api_key="k", github_token=None, model="m", db_path="x")
    calls = {}

    # _a2a_ask is async (bridged via asyncio.run) — the fake must be too.
    async def fake_ask(question, agent_url):
        calls["url"] = agent_url
        return f"答:{question}"

    import agent_radar.cli as cli_mod
    monkeypatch.setattr(cli_mod, "_a2a_ask", fake_ask)
    ask = cli_mod._build_ask_fn(cfg)
    assert ask("你好") == "答:你好"
    # Pass-through contract: the wrapper adds no normalization (the
    # slash semantics live in the advertised card URL).
    assert calls["url"] == "http://127.0.0.1:8001"


def test_build_registry_always_registers_web_search_and_ask_agent(tmp_db):
    # The subset() fail-fast + conditional registration combination
    # crashed any wiring that omitted searcher/ask_fn (22c landmine,
    # caught live by the round-24 real run). Both tools are now
    # registered unconditionally and degrade via observations.
    init_db(tmp_db)
    reg = cli.build_registry(tmp_db, GitHubClient())  # no searcher/ask_fn
    assert "web_search" in reg.names()
    assert "ask_agent" in reg.names()
