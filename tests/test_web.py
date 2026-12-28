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

def _write_traces(tmp_path, names):
    from agent_radar.agent.tracing import TraceCollector
    for name in names:
        c = TraceCollector(trace_dir=str(tmp_path), name=name)
        c.emit("run.start", "s1", "", "orchestrator.run", {"question": "薪资?"})
        c.finish()


def test_traces_list_endpoint_renders_from_directory(tmp_path):
    _write_traces(tmp_path, ["run0", "run1"])
    app = build_app(_FakeOrch(), _brief_fn, trace_dir=str(tmp_path))
    html = TestClient(app).get("/traces").text
    assert "run0" in html and "run1" in html


def test_traces_detail_endpoint_renders_event_tree(tmp_path):
    from agent_radar.agent.tracing import TraceCollector
    c = TraceCollector(trace_dir=str(tmp_path), name="run")
    c.emit("run.start", "s1", "", "orchestrator.run", {"question": "薪资?"})
    c.finish()
    app = build_app(_FakeOrch(), _brief_fn, trace_dir=str(tmp_path))
    html = TestClient(app).get(f"/traces/{c.trace_id}").text
    assert "orchestrator.run" in html


def test_traces_detail_rejects_path_injection(tmp_path):
    app = build_app(_FakeOrch(), _brief_fn, trace_dir=str(tmp_path))
    assert TestClient(app).get("/traces/..%2F..%2F.env").status_code == 404
    assert TestClient(app).get("/traces/zzz").status_code == 404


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
