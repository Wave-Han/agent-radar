from unittest.mock import MagicMock, patch

from agent_radar.data.search_client import ZhipuSearchClient


def test_search_parses_results():
    client = ZhipuSearchClient(api_key="k")
    fake = MagicMock()
    fake.raise_for_status = MagicMock()
    fake.json.return_value = {
        "search_result": [
            {"title": "t1", "content": "c1", "link": "https://a",
             "media": "m1", "publish_date": "2026-12-01"},
            {"title": "t2", "content": "c2", "link": "https://b",
             "media": "m2", "publish_date": None},
        ]
    }
    with patch("agent_radar.data.search_client.requests.post",
               return_value=fake) as post:
        results = client.search("AI agent 融资")
    assert len(results) == 2
    assert results[0]["link"] == "https://a"
    body = post.call_args.kwargs["json"]
    assert body["search_query"] == "AI agent 融资"
    assert body["search_engine"] == "search_std"


def test_search_returns_empty_list_on_error(capsys):
    # Degrade, never crash: the tool layer turns [] into a graceful
    # observation for the model. The failure must stay VISIBLE on
    # stderr (silent swallowing hides transient outages).
    client = ZhipuSearchClient(api_key="k")
    with patch("agent_radar.data.search_client.requests.post",
               side_effect=RuntimeError("boom")):
        assert client.search("x") == []
    err = capsys.readouterr().err
    assert "boom" in err


def test_search_warns_on_http_error_status(capsys):
    # raise_for_status failures (4xx/5xx) must also surface on stderr.
    client = ZhipuSearchClient(api_key="k")
    fake = MagicMock()
    fake.raise_for_status.side_effect = RuntimeError("429 too many requests")
    with patch("agent_radar.data.search_client.requests.post",
               return_value=fake):
        assert client.search("x") == []
    assert "429" in capsys.readouterr().err
