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
