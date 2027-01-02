from a2a.types import AgentCard

from agent_radar.a2a.server import (
    RadarAgentExecutor, build_a2a_app, build_agent_card, extract_answer,
)


def test_card_skills_match_dimensions():
    # Review Focus 1: skill ids must mirror the orchestrator's dimensions
    # exactly — adding a 6th expert without a skill here is a drift bug.
    card = build_agent_card("http://127.0.0.1:8000/a2a")
    assert isinstance(card, AgentCard)
    expected = {"trend", "jobs", "industry", "learning", "general"}
    assert {s.id for s in card.skills} == expected
    assert card.name == "AgentRadar"
    # every skill carries a non-empty Chinese description
    assert all(s.description.strip() for s in card.skills)


def test_extract_answer_from_task_artifact_and_message():
    # Review Focus 5: response shape is not guaranteed — handle both the
    # Task-with-artifact and plain-message forms.
    from a2a.helpers import new_text_message, new_text_part
    from a2a.types import (
        Artifact, Message, Task, TaskState, TaskStatus,
    )

    # new_text_part returns a full Part; Task carries status.state.
    task = Task(
        id="t-1", context_id="c-1",
        status=TaskStatus(state=TaskState.TASK_STATE_COMPLETED),
        artifacts=[Artifact(parts=[
            new_text_part(text="答案文本", media_type="text/plain")])],
    )
    assert extract_answer(task) == "答案文本"

    message = new_text_message("回声")
    assert extract_answer(message) == "回声"

    assert extract_answer(object()) == ""  # unknown shapes degrade empty


def _fake_context(question: str):
    from types import SimpleNamespace

    from a2a.helpers import new_text_message
    from a2a.types import Role

    return SimpleNamespace(
        current_task=None,
        message=new_text_message(question, role=Role.ROLE_USER))


class _FakeQueue:
    def __init__(self):
        self.events = []

    async def enqueue_event(self, event):
        self.events.append(event)


def test_executor_completes_with_answer():
    import asyncio
    import json

    from agent_radar.a2a.server import RadarAgentExecutor

    executor = RadarAgentExecutor(lambda q: f"答:{q}")
    queue = _FakeQueue()
    asyncio.run(executor.execute(_fake_context("问题"), queue))
    # Proto events: str() carries the payload; no model_dump on protos.
    texts = json.dumps([str(e) for e in queue.events], ensure_ascii=False)
    assert "答:问题" in texts
    assert "COMPLETED" in texts.upper()


def test_executor_failure_reaches_failed_state_not_hang():
    # Review Focus 2: answer_fn raising must surface as a FAILED terminal
    # event — a silent exception leaves the client waiting forever.
    import asyncio
    import json

    def boom(q):
        raise RuntimeError("模型不可用")

    executor = RadarAgentExecutor(boom)
    queue = _FakeQueue()
    asyncio.run(executor.execute(_fake_context("问题"), queue))
    texts = json.dumps([str(e) for e in queue.events], ensure_ascii=False)
    assert "FAILED" in texts.upper()
    assert "模型不可用" in texts


def test_build_a2a_app_returns_starlette_app():
    from starlette.applications import Starlette

    app = build_a2a_app(lambda q: "答", "http://127.0.0.1:8000/a2a")
    assert isinstance(app, Starlette)


def test_extract_answer_from_stream_response_message_form():
    # Review finding: proto-plus returns a DEFAULT empty Task for unset
    # fields (not AttributeError), so the getattr fallback never fired —
    # StreamResponse(message=...) yielded "" for real external agents.
    from a2a.helpers import new_text_message
    from a2a.types import StreamResponse

    chunk = StreamResponse(message=new_text_message("外部agent的真实回答"))
    assert extract_answer(chunk) == "外部agent的真实回答"


def test_extract_answer_stream_response_with_task_and_message_both():
    # Artifacts take priority when both are set on a StreamResponse.
    from a2a.helpers import new_text_message, new_text_part
    from a2a.types import (
        Artifact, StreamResponse, Task, TaskState, TaskStatus,
    )

    task = Task(
        id="t", context_id="c",
        status=TaskStatus(state=TaskState.TASK_STATE_COMPLETED),
        artifacts=[Artifact(parts=[
            new_text_part(text="答案", media_type="text/plain")])],
    )
    chunk = StreamResponse(
        message=new_text_message("干扰消息"),
        task=task,
    )
    assert extract_answer(chunk) == "答案"


def test_extract_answer_does_not_return_failed_status_text():
    # A FAILED task's status message ("内部错误: ...") must not be served
    # to the model as if it were the agent's answer.
    from a2a.helpers import new_text_message
    from a2a.types import StreamResponse, Task, TaskState, TaskStatus

    failed = Task(
        id="t", context_id="c",
        status=TaskStatus(
            state=TaskState.TASK_STATE_FAILED,
            message=new_text_message("内部错误: 模型不可用"),
        ),
    )
    chunk = StreamResponse(task=failed)
    assert extract_answer(chunk) == ""


def test_card_skills_match_dimensions_constant():
    # Review finding: comparing against a hardcoded literal does not
    # guard anything — the point is drift detection against DIMENSIONS.
    from agent_radar.agent.experts import DIMENSIONS
    card = build_agent_card("http://127.0.0.1:8000/a2a")
    assert {s.id for s in card.skills} == set(DIMENSIONS)


def test_executor_does_not_block_the_event_loop():
    # Review finding: the sync answer_fn must be offloaded (to_thread) —
    # a blocking call freezes the whole server loop while the
    # orchestrator runs. Deterministic order: a 0.1s heartbeat must
    # complete BEFORE a 0.8s blocking answer_fn finishes; if the loop is
    # blocked the order flips.
    import asyncio
    import time
    from types import SimpleNamespace

    from a2a.helpers import new_text_message
    from a2a.types import Role

    order = []

    def slow_answer(q):
        time.sleep(0.8)
        return "慢答"

    executor = RadarAgentExecutor(slow_answer)
    ctx = SimpleNamespace(
        current_task=None,
        message=new_text_message("问题", role=Role.ROLE_USER))

    class _Q:
        def __init__(self):
            self.events = []

        async def enqueue_event(self, event):
            self.events.append(event)

    queue = _Q()

    async def heartbeat():
        await asyncio.sleep(0.1)
        order.append("heartbeat-done")

    async def execute_wrap():
        await executor.execute(ctx, queue)
        order.append("execute-done")

    async def runner():
        await asyncio.gather(execute_wrap(), heartbeat())

    asyncio.run(runner())
    assert order == ["heartbeat-done", "execute-done"]


def test_extract_answer_from_artifact_update_stream_chunk():
    # Round 26: streaming delta chunks arrive as StreamResponse
    # .artifact_update (a TaskArtifactUpdateEvent wrapping the artifact
    # chunk) — the pre-fix extractor returned "" for every chunk.
    from a2a.helpers import new_text_part
    from a2a.types import Artifact, StreamResponse, TaskArtifactUpdateEvent

    chunk = StreamResponse(artifact_update=TaskArtifactUpdateEvent(
        artifact=Artifact(parts=[
            new_text_part(text="答", media_type="text/plain")])))
    assert extract_answer(chunk) == "答"


def test_extract_answer_artifact_update_multi_part_concatenates():
    from a2a.helpers import new_text_part
    from a2a.types import Artifact, StreamResponse, TaskArtifactUpdateEvent

    chunk = StreamResponse(artifact_update=TaskArtifactUpdateEvent(
        artifact=Artifact(parts=[
            new_text_part(text="答", media_type="text/plain"),
            new_text_part(text="案", media_type="text/plain"),
        ])))
    assert extract_answer(chunk) == "答案"
