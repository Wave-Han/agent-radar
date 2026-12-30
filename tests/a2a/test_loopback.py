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
