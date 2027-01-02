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


def test_chat_without_history_defaults_to_empty():
    # Round 25: history is server-authoritative — anonymous mode (no
    # session_conn) means the orchestrator receives NO history, and old
    # request bodies carrying a history field are silently ignored
    # (pydantic drops unknown fields).
    orch2 = _SessionOrch()
    app2 = build_app(orch2, _brief_fn2, trace_dir="no-traces")
    client2 = TestClient(app2)
    r2 = client2.post("/chat", json={"message": "hi",
                                     "history": [{"role": "user",
                                                  "content": "old"}]})
    assert r2.status_code == 200  # old-style clients work unchanged
    assert orch2.received[0][1] is None  # history field silently ignored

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


# ── Server-authoritative sessions (round 25) ────────────────────────
import json as _json


def _sse_events(text):
    out = []
    for line in text.splitlines():
        if line.startswith("data:"):
            payload = line[5:].strip()
            if payload != "[DONE]":
                out.append(_json.loads(payload))
    return out


class _SessionOrch:
    """Records (message, history); yields route + delta + done."""

    def __init__(self):
        self.received = []

    def run_stream(self, message, history=None):
        self.received.append((message, history))
        yield {"type": "route", "dim": "jobs"}
        yield {"type": "delta", "content": "答"}
        yield {"type": "done", "tools_used": []}


def _sess_db(tmp_path):
    # get_connection (check_same_thread=False) — TestClient runs the ASGI
    # app in a worker thread; the production wiring shares one conn too.
    from agent_radar.store.db import get_connection, init_db
    conn = get_connection(str(tmp_path / "sess.db"))
    init_db(conn)
    return conn


def test_chat_session_round_trip_and_history_contract(tmp_path):
    # Round 25 core contract (server-side): turn 2's orchestrator call
    # carries the history LOADED FROM THE DB — not the client's memory.
    conn = _sess_db(tmp_path)
    orch = _SessionOrch()
    app = build_app(orch, _brief_fn2, trace_dir="no-traces",
                    session_conn=conn)
    client = TestClient(app)

    r1 = client.post("/chat", json={"message": "问题一"})
    done1 = next(e for e in _sse_events(r1.text) if e["type"] == "done")
    sid = done1["session_id"]
    assert sid  # first turn: empty session_id → created + returned

    from agent_radar.store.sessions import load_messages
    msgs = load_messages(conn, sid)
    assert msgs == [
        {"role": "user", "content": "问题一"},
        {"role": "assistant", "content": "答"},
    ]

    client.post("/chat", json={"message": "问题二", "session_id": sid})
    assert orch.received[1][1] == [
        {"role": "user", "content": "问题一"},
        {"role": "assistant", "content": "答"},
    ]  # THE contract: DB-loaded history reaches the orchestrator


def test_chat_stale_sid_self_heals(tmp_path):
    # An unknown/invalid sid never 404s the chat: a fresh session is
    # created transparently and the new id returned (stale client
    # localStorage heals on the next turn).
    conn = _sess_db(tmp_path)
    orch = _SessionOrch()
    app = build_app(orch, _brief_fn2, trace_dir="no-traces",
                    session_conn=conn)
    client = TestClient(app)

    stale = "ab" * 16
    r = client.post("/chat", json={"message": "x", "session_id": stale})
    assert r.status_code == 200
    done = next(e for e in _sse_events(r.text) if e["type"] == "done")
    assert done["session_id"] and done["session_id"] != stale


def test_chat_error_event_carries_sid_and_pairs(tmp_path):
    # Event-channel failure (max-iterations): the error terminal must
    # carry the sid AND the partial turn must land in the DB —
    # otherwise the first-turn failure splits the session silently.
    conn = _sess_db(tmp_path)

    class _ErrOrch:
        def run_stream(self, message, history=None):
            yield {"type": "route", "dim": "jobs"}
            yield {"type": "delta", "content": "半截"}
            yield {"type": "error", "message": "达到最大推理轮数"}

    orch = _ErrOrch()
    app = build_app(orch, _brief_fn2, trace_dir="no-traces",
                    session_conn=conn)
    client = TestClient(app)
    r = client.post("/chat", json={"message": "问题"})
    err = next(e for e in _sse_events(r.text) if e["type"] == "error")
    sid = err["session_id"]
    assert sid
    from agent_radar.store.sessions import load_messages
    msgs = load_messages(conn, sid)
    assert msgs[0]["content"] == "问题"
    assert msgs[1]["content"] == "半截"  # partial answer preserved


def test_chat_exception_path_pairs_and_carries_sid(tmp_path):
    # Exception-channel failure (network/model): same pairing + sid —
    # the failure matrix treats both channels identically.
    conn = _sess_db(tmp_path)

    class _BoomOrch:
        def run_stream(self, message, history=None):
            yield {"type": "route", "dim": "jobs"}
            yield {"type": "delta", "content": "部分答"}
            raise RuntimeError("网络断")

    app = build_app(_BoomOrch(), _brief_fn2, trace_dir="no-traces",
                    session_conn=conn)
    client = TestClient(app)
    r = client.post("/chat", json={"message": "问题"})
    assert r.status_code == 200
    err = next(e for e in _sse_events(r.text) if e["type"] == "error")
    assert err["session_id"]
    from agent_radar.store.sessions import load_messages
    msgs = load_messages(conn, err["session_id"])
    assert msgs[1]["content"] == "部分答"


def test_chat_long_history_compressed_with_summarizer(tmp_path):
    # The server-side view is REAL compaction: >max_pairs pairs +
    # an injected summarizer yield a summary message (not a mechanical
    # truncation) — this is the whole reason sessions live server-side.
    from agent_radar.store.sessions import append_pair, create_session

    conn = _sess_db(tmp_path)
    sid = create_session(conn)
    for i in range(9):  # exceeds max_pairs=8 → compaction fires
        append_pair(conn, sid, f"问{i}", f"答{i}")

    orch = _SessionOrch()
    app = build_app(orch, _brief_fn2, trace_dir="no-traces",
                    session_conn=conn,
                    session_summarizer=lambda text: "SUMMARY")
    TestClient(app).post("/chat", json={"message": "下一问",
                                        "session_id": sid})
    view = orch.received[0][1]
    assert view[0]["content"].startswith("[历史摘要] ")
    assert "SUMMARY" in view[0]["content"]
    # the newest pairs stay verbatim after the summary
    assert any(m["content"] == "答8" for m in view)


def test_chat_anonymous_mode_without_session_conn():
    # No session_conn → the old anonymous semantics: no history, no sid.
    orch = _SessionOrch()
    app = build_app(orch, _brief_fn2, trace_dir="no-traces")
    client = TestClient(app)
    r = client.post("/chat", json={"message": "x"})
    done = next(e for e in _sse_events(r.text) if e["type"] == "done")
    assert "session_id" not in done
    assert orch.received[0][1] is None


def test_sessions_endpoints_crud(tmp_path):
    from agent_radar.store.sessions import append_pair, create_session

    conn = _sess_db(tmp_path)
    sid = create_session(conn)
    append_pair(conn, sid, "标题问题", "答")
    app = build_app(_SessionOrch(), _brief_fn2, trace_dir="no-traces",
                    session_conn=conn)
    client = TestClient(app)

    listed = client.get("/api/sessions").json()
    assert listed[0]["id"] == sid
    assert listed[0]["title"] == "标题问题"

    detail = client.get(f"/api/sessions/{sid}")
    assert detail.status_code == 200
    assert detail.json()["session"]["id"] == sid
    assert detail.json()["messages"][0]["content"] == "标题问题"

    # regex and unknown ids are 404s on the explicit endpoints
    assert client.get("/api/sessions/zzz").status_code == 404
    fresh = "cd" * 16
    assert client.get(f"/api/sessions/{fresh}").status_code == 404
    assert client.delete(f"/api/sessions/{fresh}").status_code == 404

    assert client.delete(f"/api/sessions/{sid}").status_code == 200
    assert client.get(f"/api/sessions/{sid}").status_code == 404
    assert client.get("/api/sessions").json() == []
