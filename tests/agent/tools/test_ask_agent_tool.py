from agent_radar.agent.tools.ask_agent import SPEC, make_tool


def test_spec_names_ask_agent():
    assert SPEC["function"]["name"] == "ask_agent"


def test_formats_answer_with_source():
    tool = make_tool(lambda q, url: f"回答:{q}")
    out = tool(question="问题", agent_url="http://x/a2a/")
    assert "回答:问题" in out


def test_failure_degrades_to_error_observation():
    def boom(q, url):
        raise RuntimeError("A2A 不可达")

    tool = make_tool(boom)
    out = tool(question="q", agent_url="http://x/a2a/")  # must not raise
    assert "不可达" in out


def test_empty_answer_degrades():
    tool = make_tool(lambda q, url: "  ")
    out = tool(question="q", agent_url="http://x/a2a/")
    assert "空" in out


def test_none_ask_fn_returns_configured_observation():
    # Same landmine class as web_search: ask_agent must be registrable
    # without a configured A2A URL (observation, never a crash).
    tool = make_tool(None)
    out = tool(question="q", agent_url="http://x/a2a/")
    assert "未配置" in out
