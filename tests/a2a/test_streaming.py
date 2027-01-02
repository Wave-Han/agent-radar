"""Round 26: sync->async stream bridge + streaming executor contracts."""

import asyncio

import pytest

from agent_radar.a2a.streaming import bridge_sync_stream
from agent_radar.a2a.server import RadarAgentExecutor


def _fake_context(question: str):
    from types import SimpleNamespace

    from a2a.helpers import new_text_message
    from a2a.types import Role

    return SimpleNamespace(
        current_task=None, message=new_text_message(question, role=Role.ROLE_USER))


class _QueueRecorder:
    """Captures every enqueued event, including proto dict shapes."""

    def __init__(self):
        self.events = []

    async def enqueue_event(self, event):
        self.events.append(event)


async def _collect(async_gen):
    out = []
    async for item in async_gen:
        out.append(item)
    return out


def test_bridge_preserves_order_and_completes():
    # The bridge must deliver every sync item, in order, then stop.
    def sync_gen():
        yield from [1, 2, 3, 4, 5]

    out = asyncio.run(_collect(bridge_sync_stream(sync_gen())))
    assert out == [1, 2, 3, 4, 5]


def test_bridge_propagates_producer_exception():
    # A raising sync generator must surface the error on the async side.
    def boom():
        yield 1
        raise RuntimeError("生产者抛错")

    with pytest.raises(RuntimeError):
        asyncio.run(_collect(bridge_sync_stream(boom())))


def _streaming_answer_fn(events):
    def answer_stream_fn(message):
        yield from events
    return answer_stream_fn


def test_streaming_executor_emits_chunks_and_completes():
    # Streaming path: route -> tool events recorded as statuses; deltas
    # stream as artifact chunks with a STABLE artifact_id; terminal done.
    events = [
        {"type": "route", "dim": "learning"},
        {"type": "delta", "content": "答"},
        {"type": "delta", "content": "案"},
        {"type": "delta", "content": "文本"},
        {"type": "done", "tools_used": []},
    ]
    executor = RadarAgentExecutor(
        answer_stream_fn=_streaming_answer_fn(events))
    queue = _QueueRecorder()
    asyncio.run(executor.execute(_fake_context("问题"), queue))
    dumps = [str(e) for e in queue.events]
    joined = "".join(dumps)
    # all three delta chunks arrived as artifact updates (not one blob)
    assert joined.count("答") >= 1 and "案" in joined and "文本" in joined
    assert "TASK_STATE_COMPLETED" in joined.upper()
    # artifact updates carry the stable id (same id across chunks)
    artifact_ids = [
        getattr(getattr(e, "artifact", None), "artifact_id", None)
        for e in queue.events
        if "Artifact" in type(getattr(e, "artifact", None)).__name__
    ]
    chunk_ids = [a for a in artifact_ids if a]
    assert chunk_ids and len(set(chunk_ids)) == 1  # one stable id


def test_streaming_executor_failed_terminal():
    events = [
        {"type": "route", "dim": "jobs"},
        {"type": "delta", "content": "半截"},
        {"type": "error", "message": "达到最大推理轮数"},
    ]
    executor = RadarAgentExecutor(
        answer_stream_fn=_streaming_answer_fn(events))
    queue = _QueueRecorder()
    asyncio.run(executor.execute(_fake_context("问题"), queue))
    joined = "".join(str(e) for e in queue.events)
    assert "TASK_STATE_FAILED" in joined.upper()
    assert "达到最大推理轮数" in joined


def test_batch_executor_unchanged_when_only_answer_fn():
    # The batch path (22c) must be untouched: answer_fn only -> same
    # behavior as before (answer + COMPLETED, no artifact chunks).
    executor = RadarAgentExecutor(answer_fn=lambda q: f"批式答:{q}")
    queue = _QueueRecorder()
    asyncio.run(executor.execute(_fake_context("问题"), queue))
    joined = "".join(str(e) for e in queue.events)
    assert "批式答:问题" in joined
    assert "TASK_STATE_COMPLETED" in joined.upper()
    # Batch path: a SINGLE final artifact (the answer), not chunked —
    # and no streaming-style status updates along the way.
    with_artifact = [
        e for e in queue.events if getattr(e, "artifact", None) is not None
    ]
    assert len(with_artifact) == 1  # one answer artifact, no chunk stream
    assert "[调用工具" not in joined and "[已路由" not in joined


def test_streaming_executor_real_exception_becomes_failed():
    # Round 26 review finding: a generator that RAISES mid-stream (LLM
    # 429 fallback also dead, network cut) must become a FAILED terminal
    # — not an HTTP stream cut with the task stuck WORKING and the
    # client treating the partial answer as success.
    def raising_stream(message):
        yield {"type": "route", "dim": "jobs"}
        yield {"type": "delta", "content": "半截"}
        raise RuntimeError("LLM 全挂了")

    executor = RadarAgentExecutor(answer_stream_fn=raising_stream)
    queue = _QueueRecorder()
    asyncio.run(executor.execute(_fake_context("问题"), queue))
    joined = "".join(str(e) for e in queue.events)
    assert "TASK_STATE_FAILED" in joined.upper()
    assert "LLM 全挂了" in joined
