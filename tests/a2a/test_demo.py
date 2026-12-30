"""The demo's protocol driver against a fake-backed app."""

import asyncio

from agent_radar.a2a.demo import ask_over_a2a
from agent_radar.a2a.server import build_a2a_app


def test_ask_over_a2a_round_trips_through_protocol():
    app = build_a2a_app(lambda q: f"答:{q}", "http://demo")
    answer = asyncio.run(ask_over_a2a(app, "你好"))
    assert answer == "答:你好"
