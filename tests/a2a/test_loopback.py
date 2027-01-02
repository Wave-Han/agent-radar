"""Protocol-level loopback: a2a-sdk client -> our server (ASGI, in-proc)."""

import asyncio

import httpx

from a2a.client import A2ACardResolver, ClientConfig, create_client
from a2a.helpers import new_text_message
from a2a.types import Role, SendMessageRequest

from agent_radar.a2a.server import build_a2a_app, extract_answer


async def _ask(
    app, question: str, base_url: str = "http://testserver",
) -> str:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url=base_url
    ) as http:
        resolver = A2ACardResolver(httpx_client=http, base_url=base_url)
        card = await resolver.get_agent_card()
        # Inject the same ASGI-transport httpx client so the send path
        # stays in-process (no real network).
        client = await create_client(
            agent=card, client_config=ClientConfig(
                streaming=False, httpx_client=http))
        request = SendMessageRequest(
            message=new_text_message(question, role=Role.ROLE_USER))
        answer = ""
        async for chunk in client.send_message(request):
            answer += extract_answer(chunk)
        await client.close()
    return answer


def test_loopback_returns_answer_over_real_protocol():
    # The full A2A protocol cycle in-process: card resolution over HTTP,
    # client creation, message/send, artifact back to the client.
    app = build_a2a_app(lambda q: f"答:{q}", "http://testserver")
    answer = asyncio.run(_ask(app, "你好"))
    assert answer == "答:你好"


def test_streaming_loopback_delivers_incremental_chunks():
    # Round 26 core contract: a streaming client against a streaming
    # server receives INCREMENTAL chunks (>= 2 artifact updates before
    # the terminal), and the accumulated text equals the full answer.
    import asyncio

    import httpx

    from a2a.client import A2ACardResolver, ClientConfig, create_client
    from a2a.helpers import new_text_message
    from a2a.types import Role, SendMessageRequest

    from agent_radar.a2a.server import build_a2a_app, extract_answer

    def fake_run_stream(message, history=None):
        yield {"type": "route", "dim": "learning"}
        for piece in ["答", "案", "是", "这", "个"]:
            yield {"type": "delta", "content": piece}
        yield {"type": "done", "tools_used": []}

    app = build_a2a_app(answer_stream_fn=fake_run_stream,
                        base_url="http://demo")

    async def ask() -> tuple[int, str]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport,
                                    base_url="http://demo") as http:
            resolver = A2ACardResolver(httpx_client=http,
                                       base_url="http://demo")
            card = await resolver.get_agent_card()
            assert card.capabilities.streaming, "card declares streaming"
            client = await create_client(
                agent=card,
                client_config=ClientConfig(
                    streaming=True, httpx_client=http))
            request = SendMessageRequest(
                message=new_text_message("问题", role=Role.ROLE_USER))
            chunk_count = 0
            answer = ""
            async for chunk in client.send_message(request):
                text = extract_answer(chunk)
                if text:
                    chunk_count += 1
                    answer += text
            await client.close()
            return chunk_count, answer

    chunk_count, answer = asyncio.run(ask())
    assert chunk_count >= 2  # incremental delivery, not one blob
    assert answer == "答案是这个"  # accumulation == the full answer


def test_streaming_client_falls_back_against_non_streaming_card():
    # Round 26 review finding: negotiation fallback is untested. A
    # streaming client against a BATCH card (the self-referential web
    # mount path) must transparently fall back to a single-chunk
    # response with the full answer.
    import asyncio

    import httpx

    from a2a.client import A2ACardResolver, ClientConfig, create_client
    from a2a.helpers import new_text_message
    from a2a.types import Role, SendMessageRequest

    from agent_radar.a2a.server import build_a2a_app, extract_answer

    app = build_a2a_app(answer_fn=lambda q: f"批式答:{q}",
                        base_url="http://batch")

    async def ask() -> str:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport,
                                    base_url="http://batch") as http:
            resolver = A2ACardResolver(httpx_client=http,
                                       base_url="http://batch")
            card = await resolver.get_agent_card()
            assert not card.capabilities.streaming  # batch card
            client = await create_client(
                agent=card,
                client_config=ClientConfig(
                    streaming=True, httpx_client=http))
            request = SendMessageRequest(
                message=new_text_message("问题", role=Role.ROLE_USER))
            answer = ""
            async for chunk in client.send_message(request):
                answer += extract_answer(chunk)
            await client.close()
            return answer

    assert asyncio.run(ask()) == "批式答:问题"
