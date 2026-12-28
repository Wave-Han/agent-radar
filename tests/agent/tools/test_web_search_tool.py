from agent_radar.agent.tools.web_search import SPEC, make_tool


def _fake_searcher(results):
    def search(query, count=5):
        return results
    return search


def test_spec_names_web_search():
    assert SPEC["function"]["name"] == "web_search"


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
