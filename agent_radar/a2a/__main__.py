"""Standalone A2A server: AgentRadar on its own port (default 8001).

Usage: python -m agent_radar.a2a  (env AGENT_RADAR_A2A_PORT).
The same agent is also mounted at /a2a by the web UI when
AGENT_RADAR_A2A_PUBLIC_URL is set."""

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
    # Bind loopback by default: an UNAUTHENTICATED agent on 0.0.0.0 lets
    # LAN peers spend your LLM/search quota and persist mutations to
    # your profile and memory through the expert tools. Set
    # AGENT_RADAR_HOST to expose deliberately.
    host = os.environ.get("AGENT_RADAR_HOST", "127.0.0.1")
    # The card must advertise a CLIENT-reachable URL — decoupled from
    # the bind address (0.0.0.0 is not a client address; behind Docker
    # you set this to the real host).
    public_url = os.environ.get(
        "AGENT_RADAR_A2A_PUBLIC_URL", f"http://127.0.0.1:{port}/")
    app = build_a2a_app(lambda q: orchestrator.run(q).content, public_url)
    print(f"A2A server 就绪:{public_url}(.well-known/agent-card.json),"
          f"绑定 {host}:{port}")
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
