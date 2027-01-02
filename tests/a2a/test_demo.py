"""The demo's protocol driver against a fake-backed app."""

import asyncio

from agent_radar.a2a.demo import ask_over_a2a
from agent_radar.a2a.server import build_a2a_app


def test_ask_over_a2a_round_trips_through_protocol():
    # Round 26: ask_over_a2a streams (chunk count returned alongside).
    def fake_stream(q, history=None):
        yield {"type": "route", "dim": "general"}
        yield {"type": "delta", "content": "答:" + q}
        yield {"type": "done", "tools_used": []}

    app = build_a2a_app(answer_stream_fn=fake_stream, base_url="http://demo")
    answer, chunks = asyncio.run(ask_over_a2a(app, "你好"))
    assert answer == "答:你好"
    assert chunks == 1  # one streamed chunk carried the whole answer
