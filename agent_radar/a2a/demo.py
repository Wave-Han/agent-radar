"""One-command A2A loopback demo: consult our own agent over the protocol.

Usage: python -m agent_radar.a2a.demo ["问题"]

Wires the real stack (config → orchestrator), serves the A2A agent
in-process via an ASGI transport, and drives it with the a2a-sdk client:
card resolution → message/send → artifact extraction, full protocol
round trip without opening a port."""

import asyncio


async def ask_over_a2a(
    app, question: str, base_url: str = "http://demo",
) -> tuple[str, int]:
    """Drive an A2A app with the official client over an ASGI transport."""
    import httpx

    from a2a.client import A2ACardResolver, ClientConfig, create_client
    from a2a.helpers import new_text_message
    from a2a.types import Role, SendMessageRequest

    from agent_radar.a2a.server import extract_answer

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url=base_url
    ) as http:
        resolver = A2ACardResolver(httpx_client=http, base_url=base_url)
        card = await resolver.get_agent_card()
        # streaming=True: with the card declaring streaming, the
        # transport streams artifact chunks as they arrive.
        client = await create_client(
            agent=card, client_config=ClientConfig(
                streaming=True, httpx_client=http))
        request = SendMessageRequest(
            message=new_text_message(question, role=Role.ROLE_USER))
        answer = ""
        chunks = 0
        async for chunk in client.send_message(request):
            text_piece = extract_answer(chunk)
            if text_piece:
                chunks += 1
                answer += text_piece
        await client.close()
        return answer, max(chunks, 1)


def main(question: str | None = None) -> None:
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

    # Round 26: the streaming showcase — the executor streams artifact
    # chunks over the bridge (per-token push), the client accumulates.
    app = build_a2a_app(
        base_url="http://demo",
        answer_stream_fn=lambda q: orchestrator.run_stream(q),
    )
    text = question or "你好,请从 A2A 流式协议的角度介绍一下你能做什么"
    answer, chunks = asyncio.run(ask_over_a2a(app, text))
    print(f"[A2A 流式协议往返]\n问题: {text}\n(收到 {chunks} 个增量块)\n回答: {answer}")


if __name__ == "__main__":
    import sys

    main(sys.argv[1] if len(sys.argv) > 1 else None)