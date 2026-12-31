import httpx
from fastapi.testclient import TestClient

from agent_radar.agent.loop import Answer
from agent_radar.web import build_app


class _FakeOrch:
    def run(self, message, history=None):
        return Answer(content=f"回:{message}", tools_used=["github_stats"])


def _brief_fn():
    return "# 假周报\n\n## 技术趋势\nfake"


def _client():
    return TestClient(build_app(_FakeOrch(), _brief_fn))


def test_index_returns_html_with_title():
    r = _client().get("/")
    assert r.status_code == 200
    assert "AgentRadar" in r.text


class _StreamFakeOrch:
    def run_stream(self, message, history=None):
        yield {"type": "route", "dim": "jobs"}
        yield {"type": "delta", "content": "就"}
        yield {"type": "delta", "content": "业"}
        yield {"type": "done", "tools_used": []}


class _BrokenStreamOrch:
    def run_stream(self, message, history=None):
        yield {"type": "route", "dim": "jobs"}
        raise RuntimeError("boom")


def test_chat_streams_sse_events():
    r = TestClient(build_app(_StreamFakeOrch(), _brief_fn)).post("/chat", json={"message": "hi"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    text = r.text
    assert 'data: {"type": "route", "dim": "jobs"}' in text
    assert 'data: {"type": "delta", "content": "就"}' in text
    assert "data: [DONE]" in text
    assert text.index('"route"') < text.index("[DONE]")


def test_chat_stream_error_becomes_error_event():
    r = TestClient(build_app(_BrokenStreamOrch(), _brief_fn)).post("/chat", json={"message": "hi"})
    assert r.status_code == 200
    assert '"type": "error"' in r.text
    assert "boom" in r.text
    assert "data: [DONE]" in r.text


def test_brief_returns_brief():
    r = _client().post("/brief")
    assert r.status_code == 200
    assert "假周报" in r.json()["brief"]


def test_main_raises_without_key(monkeypatch):
    import agent_radar.web as web
    from agent_radar.config import Config

    monkeypatch.setattr(
        web,
        "load_config",
        lambda *a, **k: Config(
            zhipu_api_key="", github_token=None, model="glm-4", db_path="x.db"
        ),
    )
    raised = False
    try:
        web.main()
    except SystemExit:
        raised = True
    assert raised


# ── Traces endpoints ──────────────────────────────────────────────


def test_trace_id_regex_rejects_traversal_variants():
    # The regex is the ONLY traversal line of defense (decoded %5C variants
    # reach the handler on Windows); pin it directly.
    from agent_radar.web import _TRACE_ID_RE
    for bad in ["../x", "..\\x", "zzz", "abcd1234_20261228000000", ".."]:
        assert not _TRACE_ID_RE.fullmatch(bad), bad
    assert _TRACE_ID_RE.fullmatch("abcd1234-20261228000000")


class _HistoryFakeOrch:
    def __init__(self):
        self.received = "unset"

    def run_stream(self, message, history=None):
        self.received = history
        yield {"type": "route", "dim": "jobs"}
        yield {"type": "done", "tools_used": []}


def test_chat_passes_history_to_orchestrator():
    orch = _HistoryFakeOrch()
    app = TestClient(build_app(orch, _brief_fn))
    payload = {"message": "hi",
               "history": [{"role": "user", "content": "q1"},
                            {"role": "assistant", "content": "a1"}]}
    r = app.post("/chat", json=payload)
    assert r.status_code == 200
    assert orch.received == payload["history"]


def test_chat_without_history_defaults_to_empty():
    orch = _HistoryFakeOrch()
    app = TestClient(build_app(orch, _brief_fn))
    r = app.post("/chat", json={"message": "hi"})
    assert r.status_code == 200  # old-style clients work unchanged
    assert orch.received == []


# ── JSON API endpoints (round 22b) ────────────────────────────────

def test_api_traces_lists_from_directory(tmp_path):
    from agent_radar.agent.tracing import TraceCollector

    for name in ("run0", "run1"):
        c = TraceCollector(trace_dir=str(tmp_path), name=name)
        c.emit("run.start", "s", "", "run", {})
        c.finish()
    app = build_app(_FakeOrch(), _brief_fn, trace_dir=str(tmp_path),
                    eval_results_dir=str(tmp_path / "evals"))
    data = TestClient(app).get("/api/traces").json()
    names = sorted(t["name"] for t in data)
    assert names == ["run0", "run1"]
    assert "summary" in data[0] and "trace_id" in data[0]


def test_api_trace_detail_and_404(tmp_path):
    from agent_radar.agent.tracing import TraceCollector

    c = TraceCollector(trace_dir=str(tmp_path), name="run")
    c.emit("run.start", "s", "", "orchestrator.run", {"question": "薪资?"})
    c.finish()
    app = build_app(_FakeOrch(), _brief_fn, trace_dir=str(tmp_path),
                    eval_results_dir=str(tmp_path / "evals"))
    client = TestClient(app)
    detail = client.get(f"/api/traces/{c.trace_id}")
    assert detail.status_code == 200
    assert detail.json()["name"] == "run"
    assert detail.json()["events"][0]["name"] == "orchestrator.run"
    assert client.get("/api/traces/zzz").status_code == 404
    assert client.get("/api/traces/..%2F..%2F.env").status_code == 404


def test_api_evals_lists_and_detail_and_404(tmp_path):
    from agent_radar.eval_store import save_eval

    save_eval("route", {"accuracy": 1.0, "cases": [
        {"question": "q1", "passed": True}]},
        models={"model": "glm-5.3"}, thresholds={"route": 0.9},
        results_dir=str(tmp_path))
    app = build_app(_FakeOrch(), _brief_fn,
                    trace_dir=str(tmp_path / "no-traces"),
                    eval_results_dir=str(tmp_path))
    client = TestClient(app)
    items = client.get("/api/evals").json()
    assert items[0]["kind"] == "route" and items[0]["accuracy"] == 1.0
    detail = client.get(f"/api/evals/{items[0]['id']}")
    assert detail.status_code == 200
    assert detail.json()["cases"][0]["question"] == "q1"
    assert client.get("/api/evals/zzz").status_code == 404
    # wrong-shape id with slash injection decodes safely to 404
    assert client.get("/api/evals/route-abcd1234").status_code == 404


# ── SPA wiring (round 22b): dist served, deep links fall back ─────

FRONTEND_DIST = "frontend/dist"


def test_spa_deep_link_serves_index_html():
    # Review Focus 3: refreshing /evals directly must serve the SPA,
    # not a 404.
    import os

    if not os.path.exists(os.path.join(FRONTEND_DIST, "index.html")):
        import pytest
        pytest.skip("frontend/dist not built (cd frontend && npm run build)")
    app = build_app(_FakeOrch(), _brief_fn,
                    trace_dir="no-such-traces", eval_results_dir="no-evals")
    client = TestClient(app)
    resp = client.get("/evals")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert 'id="root"' in resp.text
    # API routes are NOT shadowed by the catch-all
    assert client.get("/api/traces").status_code == 200


def test_spa_serves_bundled_assets():
    import os

    assets = os.path.join(FRONTEND_DIST, "assets")
    if not os.path.isdir(assets):
        import pytest
        pytest.skip("frontend/dist not built")
    app = build_app(_FakeOrch(), _brief_fn,
                    trace_dir="no-such-traces", eval_results_dir="no-evals")
    import pathlib
    some_asset = next(iter(pathlib.Path(assets).glob("index-*.js")))
    resp = TestClient(app).get(f"/assets/{some_asset.name}")
    assert resp.status_code == 200
    assert "javascript" in resp.headers["content-type"]


def test_web_mounts_a2a_app(tmp_path):
    # Review Focus 4: the /a2a mount must coexist with the SPA catch-all
    # and JSON API on the same FastAPI app.
    from a2a.types import Artifact

    from agent_radar.a2a.server import build_a2a_app
    from agent_radar.agent.tracing import TraceCollector

    c = TraceCollector(trace_dir=str(tmp_path), name="run")
    c.emit("run.start", "s", "", "run", {})
    c.finish()
    app = build_app(_FakeOrch(), _brief_fn2, trace_dir=str(tmp_path),
                    eval_results_dir=str(tmp_path / "no-evals"),
                    a2a_base_url="http://testserver/a2a")
    client = TestClient(app)
    card = client.get("/a2a/.well-known/agent-card.json")
    assert card.status_code == 200, card.text
    assert card.json()["name"] == "AgentRadar"
    assert {s["id"] for s in card.json()["skills"]} == {
        "trend", "jobs", "industry", "learning", "general"}
    # mount does not shadow the SPA or the JSON API
    assert client.get("/api/traces").status_code == 200
    assert client.get("/evals").status_code == 200
    # The A2A endpoint answers message/send through the REAL protocol
    # (same client machinery as the loopback test, aimed at the full app).
    import asyncio

    from a2a.client import A2ACardResolver, ClientConfig, create_client
    from a2a.helpers import new_text_message
    from a2a.types import Role, SendMessageRequest

    from agent_radar.a2a.server import extract_answer

    async def ask() -> str:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as http:
            resolver = A2ACardResolver(
                httpx_client=http, base_url="http://testserver/a2a")
            card = await resolver.get_agent_card()
            a2a_client = await create_client(
                agent=card, client_config=ClientConfig(
                    streaming=False, httpx_client=http))
            request = SendMessageRequest(
                message=new_text_message("你好", role=Role.ROLE_USER))
            answer = ""
            async for chunk in a2a_client.send_message(request):
                answer += extract_answer(chunk)
            await a2a_client.close()
        return answer

    assert asyncio.run(ask()) == "回:你好"


def _brief_fn2():
    return "# 假周报"


def test_a2a_mount_url_from_env(monkeypatch):
    # The mount follows AGENT_RADAR_A2A_PUBLIC_URL (advertised card URL);
    # unset keeps the web app without /a2a.
    from agent_radar.web import _a2a_mount_url

    monkeypatch.delenv("AGENT_RADAR_A2A_PUBLIC_URL", raising=False)
    assert _a2a_mount_url() is None
    monkeypatch.setenv("AGENT_RADAR_A2A_PUBLIC_URL",
                        "http://127.0.0.1:8001/")
    assert _a2a_mount_url() == "http://127.0.0.1:8001/"


def test_half_built_dist_falls_back_to_hint(tmp_path, monkeypatch):
    # 22b deferred: dist/ existing WITHOUT assets/ crashed build_app at
    # the StaticFiles mount — a half-built checkout must degrade to the
    # hint route instead.
    import agent_radar.web as web_mod

    monkeypatch.setattr(web_mod, "_frontend_dist",
                        lambda: tmp_path)  # exists, no assets inside
    app = build_app(_FakeOrch(), _brief_fn2)
    client = TestClient(app)
    assert client.get("/").status_code == 200
    assert client.get("/api/traces").status_code == 200  # API alive


def test_api_evals_allows_multi_turn_prefix(tmp_path):
    # Round 24: _EVAL_ID_RE extends to multi_turn or the detail endpoint
    # 404s every new-kind record (spec gap caught by the design reviewer).
    from agent_radar.eval_store import save_eval

    save_eval("multi_turn", {"accuracy": 1.0, "cases": [
        {"question": "q1", "passed": True}]},
        models={}, thresholds={"multi_turn": 0.7},
        results_dir=str(tmp_path))
    app = build_app(_FakeOrch(), _brief_fn,
                    trace_dir=str(tmp_path / "no-traces"),
                    eval_results_dir=str(tmp_path))
    client = TestClient(app)
    items = client.get("/api/evals").json()
    assert items[0]["kind"] == "multi_turn"
    detail = client.get(f"/api/evals/{items[0]['id']}")
    assert detail.status_code == 200
    assert detail.json()["cases"][0]["question"] == "q1"
