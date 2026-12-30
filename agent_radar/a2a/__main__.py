"""Standalone A2A server: AgentRadar on its own port (default 8001).

Usage: python -m agent_radar.a2a_server  (env AGENT_RADAR_A2A_PORT).
The same agent is also mounted at /a2a by the web UI when
AGENT_RADAR_A2A_URL is set."""

import os


def main() -> None:
    import uvicorn

    from agent_radar.a2a.server import build_a2a_app
    from agent_radar.config import ensure_utf8_stdout, load_config
    from agent_radar.data.github_client import GitHubClient
    from agent_radar.data.search_client import ZhipuSearchClient
    from agent_radar.llm.client import ZhipuEmbeddingClient

    ensure_utf8_stdout()
    from agent_radar.agent.orchestrator import Orchestrator
    from agent_radar.cli import build_client, build_registry
    from agent_radar.store.db import get_connection, init_db

    config = load_config()
    if not config.zhipu_api_key:
        raise SystemExit("缺少 ZHIPU_API_KEY,请在 .env 中配置(参考 .env.example)。")

    conn = get_connection(config.db_path)
    init_db(conn)
    client = build_client(config)
    embedder = ZhipuEmbeddingClient(config.zhipu_api_key)
    searcher = ZhipuSearchClient(config.zhipu_api_key)
    registry = build_registry(conn, GitHubClient(token=config.github_token),
                              embedder=embedder, searcher=searcher)
    orchestrator = Orchestrator(client, registry,
                                 max_iterations=config.max_iterations,
                                 trace_dir="traces")

    port = int(os.environ.get("AGENT_RADAR_A2A_PORT", "8001"))
    # Root-mounted: base url carries the trailing "/" (client POSTs it).
    base_url = f"http://0.0.0.0:{port}/"
    app = build_a2a_app(lambda q: orchestrator.run(q).content, base_url)
    print(f"A2A server 就绪:{base_url.replace('0.0.0.0', '127.0.0.1')}"
          f"(.well-known/agent-card.json)")
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
