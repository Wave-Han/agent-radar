from agent_radar.agent.tools.web_search import SPEC, make_tool


def _fake_searcher(results):
    def search(query, count=5):
        return results
    return search


class _FakeSearchClient:
    """Real protocol shape: ZhipuSearchClient is NOT callable — it exposes
    .search(). The tool must accept this shape too (wiring once passed the
    client object and every call failed with 'not callable')."""

    def __init__(self, results):
        self._results = results

    def search(self, query, count=5):
        return self._results


def test_spec_names_web_search():
    assert SPEC["function"]["name"] == "web_search"


def test_accepts_client_object_with_search_method():
    tool = make_tool(_FakeSearchClient([
        {"title": "t", "content": "c", "link": "https://x",
         "media": "m", "publish_date": "2026-12-28"},
    ]))
    out = tool(query="AI agent 融资")
    assert "https://x" in out


def test_ignores_extra_model_kwargs_and_string_count():
    # Models sometimes send plugin-style extras (search_engine, ...) and
    # string-typed counts; binding-time tolerance keeps the call alive.
    tool = make_tool(_fake_searcher([
        {"title": "t", "content": "c", "link": "https://x",
         "media": "m", "publish_date": None},
    ]))
    out = tool(query="AI agent 融资", search_engine="search_pro", count="3")
    assert "https://x" in out


def test_formats_results_with_links_and_dates():
    tool = make_tool(_fake_searcher([
        {"title": "智谱完成新一轮融资", "content": "内容摘要……", "link": "https://a",
         "media": "36氪", "publish_date": "2026-12-20"},
    ]))
    out = tool(query="AI agent 融资")
    assert "智谱完成新一轮融资" in out
    assert "https://a" in out
    assert "36氪" in out
    assert "2026-12-20" in out


def test_empty_results_returns_graceful_message():
    tool = make_tool(_fake_searcher([]))
    out = tool(query="冷门查询")
    assert "无" in out


def test_none_searcher_returns_configured_observation():
    # 22c landmine fix: EXPERT_TOOLS includes web_search unconditionally,
    # so the registry must too — an unconfigured tool returns a graceful
    # observation instead of crashing subset() at routing time.
    tool = make_tool(None)
    out = tool(query="任何问题")
    assert "未配置" in out
