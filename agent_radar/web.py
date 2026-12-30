"""Web UI: FastAPI app + single-page HTML (chat + weekly brief + traces)."""
import json
import re
from html import escape

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from agent_radar.agent.tracing import list_traces, load_trace
from agent_radar.config import ensure_utf8_stdout, load_config
from agent_radar.eval_store import list_evals, load_eval

_TRACE_ID_RE = re.compile(r"[0-9a-f]{8}-\d{14}")
_EVAL_ID_RE = re.compile(r"(route|quality)-[0-9a-f]{8}-\d{14}")


class ChatIn(BaseModel):
    message: str = ""
    # Client-held conversation history (last ~10 messages); the server-side
    # ConversationHistory-style budget lives with the caller. Empty for
    # old-style clients.
    history: list[dict] = Field(default_factory=list)


INDEX_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>AgentRadar</title>
<style>
body { font-family: system-ui, sans-serif; max-width: 760px; margin: 2rem auto; padding: 0 1rem; }
h1 { font-size: 1.4rem; }
#log { border: 1px solid #ddd; border-radius: 8px; padding: 1rem; height: 360px; overflow-y: auto; margin: 1rem 0; background: #fafafa; }
.msg { margin: 0.5rem 0; white-space: pre-wrap; }
.you { color: #555; }
.bot { color: #111; font-weight: 500; }
.tools { color: #888; font-size: 0.85rem; }
.row { display: flex; gap: 0.5rem; }
input { flex: 1; padding: 0.5rem; font-size: 1rem; }
button { padding: 0.5rem 1rem; font-size: 1rem; cursor: pointer; }
button:disabled { cursor: default; opacity: 0.5; }
#brief { white-space: pre-wrap; border-top: 1px solid #ddd; margin-top: 1rem; padding-top: 1rem; }
</style>
</head>
<body>
<h1>AgentRadar <small>(多 agent · 四维度)</small></h1>
<div id="log"></div>
<div class="row">
  <input id="msg" placeholder="提问,如:现在做 AI agent 该重点学什么?" autofocus>
  <button id="send">发送</button>
  <button id="brief-btn">生成周报</button>
</div>
<pre id="brief"></pre>
<script>
const log = document.getElementById("log");
const msg = document.getElementById("msg");
const DIM_NAMES = {trend: "技术趋势", jobs: "就业行情", industry: "行业动态", learning: "学习方向", general: "通用"};
let history = [];      // client-held conversation history ({role, content})
let curAnswer = "";    // accumulator for this turn's streamed answer
function add(cls, text) {
  const d = document.createElement("div");
  d.className = "msg " + cls;
  d.textContent = text;
  log.appendChild(d);
  log.scrollTop = log.scrollHeight;
  return d;
}
async function send() {
  const text = msg.value.trim();
  if (!text) return;
  add("you", "你: " + text);
  msg.value = "";
  const sendBtn = document.getElementById("send");
  sendBtn.disabled = true;
  const thinking = add("bot", "AgentRadar: 思考中...");
  curAnswer = "";
  // Snapshot the history view FIRST: the current user message goes to
  // the model via the "message" field — pushing it before slicing made
  // every round send the message twice.
  const payload = {message: text, history: history.slice(-10)};
  history.push({role: "user", content: text});
  try {
    const r = await fetch("/chat", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)});
    if (!r.body || !r.body.getReader) {
      const data = await r.json();
      thinking.textContent = "AgentRadar: " + data.content;
      return;
    }
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    thinking.textContent = "AgentRadar: ";
    while (true) {
      const {done, value} = await reader.read();
      if (done) break;
      buf += dec.decode(value, {stream: true});
      let sep;
      while ((sep = buf.indexOf("\\n\\n")) >= 0) {
        const block = buf.slice(0, sep);
        buf = buf.slice(sep + 2);
        for (const line of block.split("\\n")) {
          if (!line.startsWith("data:")) continue;
          const payload = line.slice(5).trim();
          if (payload === "[DONE]") continue;
          let ev;
          try { ev = JSON.parse(payload); } catch { continue; }
          if (ev.type === "route") {
            thinking.textContent += "\\n[已路由:" + (DIM_NAMES[ev.dim] || ev.dim) + "]\\n";
          } else if (ev.type === "delta") {
            curAnswer += ev.content;
            thinking.textContent += ev.content;
          } else if (ev.type === "tool") {
            thinking.textContent += "\\n[调用工具:" + ev.name + "]";
          } else if (ev.type === "error") {
            // Keep pairs aligned even on failed turns: the partial answer
            // (or a placeholder) becomes the assistant reply.
            history.push({role: "assistant", content: curAnswer || "(本轮失败)"});
            curAnswer = "";
            thinking.textContent += "\\n⚠️ " + ev.message;
          } else if (ev.type === "done") {
            history.push({role: "assistant", content: curAnswer});
            curAnswer = "";
            if (ev.trace_id) {
              thinking.insertAdjacentHTML("beforeend", "\\n<a href='/traces/" + ev.trace_id + "' target='_blank'>[trace]</a>");
            }
          }
          log.scrollTop = log.scrollHeight;
        }
      }
    }
  } catch (e) {
    history.pop();  // roll back the unanswered user message
    thinking.textContent += "\\n请求失败,请重试。(" + e + ")";
  } finally {
    sendBtn.disabled = false;
  }
}
document.getElementById("send").addEventListener("click", send);
msg.addEventListener("keydown", e => { if (e.key === "Enter") send(); });
document.getElementById("brief-btn").addEventListener("click", async () => {
  const btn = document.getElementById("brief-btn");
  btn.disabled = true;
  document.getElementById("brief").textContent = "生成中(可能几十秒)...";
  try {
    const r = await fetch("/brief", {method: "POST"});
    const data = await r.json();
    document.getElementById("brief").textContent = data.brief;
  } catch (e) {
    document.getElementById("brief").textContent = "周报生成失败,请重试。(" + e + ")";
  } finally {
    btn.disabled = false;
  }
});
</script>
</body>
</html>
"""


def build_app(orchestrator, brief_fn, trace_dir: str = "traces",
              eval_results_dir: str = "eval_results"):
    """Build the FastAPI app with injected orchestrator + brief function."""
    app = FastAPI(title="AgentRadar")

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

    @app.get("/", response_class=HTMLResponse)
    def index():
        return INDEX_HTML

    @app.get("/traces", response_class=HTMLResponse)
    def traces():
        rows = "".join(
            f'<li><a href="/traces/{escape(t["trace_id"])}">'
            f"{escape(t['name'] or 'trace')} — {escape(t['summary'])}</a></li>"
            for t in list_traces(trace_dir)
        )
        return HTMLResponse(f"<h1>AgentRadar traces</h1><ul>{rows}</ul>")

    @app.get("/traces/{trace_id}", response_class=HTMLResponse)
    def trace_detail(trace_id: str):
        # Strict format check: trace ids are uuid8-timestamp; anything else
        # (path traversal like ../.env) is a 404, never a file read.
        if not _TRACE_ID_RE.fullmatch(trace_id):
            raise HTTPException(status_code=404)
        trace = load_trace(trace_dir, trace_id)
        if trace is None:
            raise HTTPException(status_code=404)
        # Span depth: parents come before children in emission order.
        depths: dict[str, int] = {}
        lines = []
        for e in trace.get("events", []):
            parent = e.get("parent_id", "")
            depth = depths.get(parent, -1) + 1 if parent else 0
            depths[e.get("span_id", "")] = depth
            data = e.get("data", {})
            meta = " ".join(f"{k}={v}" for k, v in data.items()) or ""
            lines.append(
                f'<div>{"&nbsp;" * (depth * 8)}'
                f"{escape(e.get('name', ''))} · {escape(e.get('event', ''))} "
                f"{escape(str(meta))}</div>"
            )
        head = (f"<h1>trace {escape(trace_id)}</h1>"
                f"<p>{escape(str(trace.get('duration_ms', 0)))}ms · "
                f"events={len(trace.get('events', []))}</p>")
        return HTMLResponse(head + "\n".join(lines))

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
    app = build_app(orchestrator, brief_fn)
    import os
    host = os.environ.get("AGENT_RADAR_HOST", "127.0.0.1")
    port = int(os.environ.get("AGENT_RADAR_PORT", "8000"))
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
