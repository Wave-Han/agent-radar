"""Web UI: FastAPI app + single-page HTML (chat + weekly brief + traces)."""
import json
import os
import re
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agent_radar.agent.tracing import list_traces, load_trace
from agent_radar.config import ensure_utf8_stdout, load_config
from agent_radar.eval_store import list_evals, load_eval

_TRACE_ID_RE = re.compile(r"[0-9a-f]{8}-\d{14}")
_EVAL_ID_RE = re.compile(r"(route|quality|multi_turn)-[0-9a-f]{8}-\d{14}")


class ChatIn(BaseModel):
    message: str = ""
    # Client-held conversation history (last ~10 messages); the server-side
    # ConversationHistory-style budget lives with the caller. Empty for
    # old-style clients.
    history: list[dict] = Field(default_factory=list)





def _frontend_dist() -> Path:
    """The built React frontend directory (vite build output)."""
    return Path(__file__).resolve().parent.parent / "frontend" / "dist"


def _a2a_mount_url() -> str | None:
    """The advertised A2A card URL, or None to keep the web app unmounted.

    AGENT_RADAR_A2A_PUBLIC_URL (same env the standalone server uses for
    its card) controls the mount; AGENT_RADAR_A2A_URL stays the ask_agent
    client-side target."""
    url = os.environ.get("AGENT_RADAR_A2A_PUBLIC_URL")
    return url or None


def build_app(orchestrator, brief_fn, trace_dir: str = "traces",
              eval_results_dir: str = "eval_results",
              a2a_base_url: str | None = None):
    """Build the FastAPI app with injected orchestrator + brief function.

    a2a_base_url: when set, mounts the A2A agent (card + JSON-RPC) at
    /a2a — AgentRadar becomes discoverable and callable over A2A."""
    app = FastAPI(title="AgentRadar")

    if a2a_base_url:
        from agent_radar.a2a.server import build_a2a_app
        # Starlette Mount only matches paths with a suffix after the
        # prefix: the card's interface URL must carry the trailing "/"
        # or the client's POST /a2a lands on the SPA catch-all (405).
        base = (a2a_base_url if a2a_base_url.endswith("/")
                else a2a_base_url + "/")
        app.mount("/a2a", build_a2a_app(
            lambda question: orchestrator.run(question).content,
            base))

    # ── JSON API for the React frontend (round 22b) ─────────────────

    @app.get("/api/traces")
    def api_traces():
        return list_traces(trace_dir)

    @app.get("/api/traces/{trace_id}")
    def api_trace_detail(trace_id: str):
        # Strict format check: path traversal ids are a 404, never a read.
        if not _TRACE_ID_RE.fullmatch(trace_id):
            raise HTTPException(status_code=404)
        trace = load_trace(trace_dir, trace_id)
        if trace is None:
            raise HTTPException(status_code=404)
        return trace

    @app.get("/api/evals")
    def api_evals():
        return list_evals(results_dir=eval_results_dir)

    @app.get("/api/evals/{eval_id}")
    def api_eval_detail(eval_id: str):
        if not _EVAL_ID_RE.fullmatch(eval_id):
            raise HTTPException(status_code=404)
        record = load_eval(eval_id, results_dir=eval_results_dir)
        if record is None:
            raise HTTPException(status_code=404)
        return record

    # ── SPA: serve the built React frontend (round 22b) ──────────────
    # Route mechanics: specific routes above always win; a path
    # matching /chat or /brief with the wrong METHOD yields
    # Match.PARTIAL and the router keeps scanning to a full match
    # — POST endpoints are not shadowed by the catch-all.
    dist = _frontend_dist()
    # Both dirs required: a half-built dist (missing assets/) used to
    # crash the StaticFiles mount — degrade to the hint route instead.
    if dist.is_dir() and (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=str(dist / "assets")),
                  name="assets")

        @app.get("/{full_path:path}", response_class=HTMLResponse)
        def spa(full_path: str):
            # The API namespace never falls back to the SPA: unknown or
            # traversal-shaped /api paths stay 404s.
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404)
            # Real files pass through; everything else falls back to the
            # SPA entry so client routes (/traces, /evals) survive refresh.
            file = (dist / full_path).resolve()
            if full_path and file.is_file() and file.is_relative_to(dist):
                return FileResponse(file)
            return FileResponse(dist / "index.html")
    else:
        @app.get("/", response_class=HTMLResponse)
        def index_hint():
            return HTMLResponse(
                "<h1>AgentRadar</h1>"
                "<p>前端未构建:cd frontend && npm ci && npm run build</p>"
                "<p>(开发热重载用 cd frontend && npm run dev)</p>"
            )

    @app.post("/chat")
    def chat(chat_in: ChatIn):
        def gen():
            # Explicitly close the traced stream: its finally block writes
            # the trace file, which GC-only close would delay past the
            # point a client cared.
            it = orchestrator.run_stream(chat_in.message,
                                        history=chat_in.history)
            try:
                for ev in it:
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
            except Exception as e:  # noqa: BLE001 - surface as an SSE error event
                yield f"data: {json.dumps({'type': 'error', 'message': str(e)}, ensure_ascii=False)}\n\n"
            finally:
                it.close()
            yield "data: [DONE]\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream")

    @app.post("/brief")
    def brief():
        return {"brief": brief_fn()}

    return app


def main():
    ensure_utf8_stdout()
    import uvicorn
    from agent_radar.agent.orchestrator import Orchestrator
    from agent_radar.brief import generate_brief
    from agent_radar.cli import build_client, build_registry
    from agent_radar.data.github_client import GitHubClient
    from agent_radar.data.search_client import ZhipuSearchClient
    from agent_radar.store.db import get_connection, init_db

    config = load_config()
    if not config.zhipu_api_key:
        raise SystemExit("缺少 ZHIPU_API_KEY,请在 .env 中配置(参考 .env.example)。")

    conn = get_connection(config.db_path)
    init_db(conn)
    client = build_client(config)
    registry = build_registry(conn, GitHubClient(token=config.github_token),
                              searcher=ZhipuSearchClient(config.zhipu_api_key))
    orchestrator = Orchestrator(client, registry, max_iterations=config.max_iterations,
                               trace_dir="traces")
    brief_fn = lambda: generate_brief(client, registry,
                                      max_iterations=config.max_iterations,
                                      trace_dir="traces")
    # A2A mount follows AGENT_RADAR_A2A_PUBLIC_URL (advertised card URL).
    app = build_app(orchestrator, brief_fn,
                    a2a_base_url=_a2a_mount_url())
    import os
    host = os.environ.get("AGENT_RADAR_HOST", "127.0.0.1")
    port = int(os.environ.get("AGENT_RADAR_PORT", "8000"))
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
