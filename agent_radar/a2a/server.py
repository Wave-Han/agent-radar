"""A2A server: AgentCard, executor wrapping a sync answer function, ASGI app.

Built on the official a2a-sdk (DefaultRequestHandler + route factories).
The executor takes a plain sync `answer_fn: Callable[[str], str]` so the
protocol layer stays decoupled from the orchestrator (testable seam)."""

import asyncio
from typing import Callable

from starlette.applications import Starlette

from a2a.helpers import (
    get_message_text,
    new_task_from_user_message,
    new_text_message,
    new_text_part,
)
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    TaskState,
)

# Skill ids mirror the orchestrator's dimensions exactly (consistency
# guarded by tests: adding an expert without a skill here is a drift bug).
_SKILL_META: dict[str, tuple[str, str]] = {
    "trend": ("技术趋势分析", "AI agent 领域框架/模型/技术方向的升温降温分析"),
    "jobs": ("就业行情分析", "AI agent 岗位/薪资(定性近似)/技能/城市趋势"),
    "industry": ("行业动态简报", "AI agent 领域公司/产品/融资/开源动向"),
    "learning": ("个性化学习路径", "基于用户画像的分阶段可执行学习建议"),
    "general": ("通用问答", "综合问题兜底,含工具调用与多源整合"),
}


def build_agent_card(base_url: str,
                     streaming: bool = False) -> AgentCard:
    """Public-facing agent card: 5 dimension experts as skills.
    streaming declares the streaming capability (round 26: flips with
    the answer_stream_fn injection)."""
    skills = [
        AgentSkill(
            id=dim,
            name=meta[0],
            description=meta[1],
            tags=["AI agent", dim],
            examples=[],
        )
        for dim, meta in _SKILL_META.items()
    ]
    return AgentCard(
        name="AgentRadar",
        description="面向程序员的 AI agent 行情与个性化学习方向顾问(多维度专家)",
        version="1.0.0",
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        capabilities=AgentCapabilities(streaming=streaming),
        supported_interfaces=[
            # protocol_version is REQUIRED by spec 1.0 field-presence rules.
            AgentInterface(protocol_binding="JSONRPC", url=base_url,
                            protocol_version="1.0")
        ],
        skills=skills,
    )


class RadarAgentExecutor(AgentExecutor):
    """Wraps a sync answer function (str -> str) into the A2A protocol.

    answer_fn: batch path (round 22c) — one artifact, COMPLETED.
    answer_stream_fn: streaming path (round 26) — the sync generator's
    delta events stream as artifact chunks with a STABLE artifact_id
    (first chunk append=None creates, subsequent append=True merge,
    last_chunk=True closes); tool events become status messages.

    Exceptions inside either path become a FAILED terminal event — a
    silent exception would leave the client waiting forever."""

    def __init__(self, answer_fn: Callable[[str], str] | None = None,
                 answer_stream_fn: Callable | None = None) -> None:
        self._answer_fn = answer_fn
        self._answer_stream_fn = answer_stream_fn

    async def execute(
        self,
        context: RequestContext,
        event_queue: EventQueue,
    ) -> None:
        task = context.current_task or new_task_from_user_message(
            context.message)
        await event_queue.enqueue_event(task)
        updater = TaskUpdater(
            event_queue=event_queue, task_id=task.id,
            context_id=task.context_id,
        )
        await updater.update_status(
            state=TaskState.TASK_STATE_WORKING,
            message=new_text_message("处理中..."),
        )
        query = get_message_text(context.message) or ""
        if self._answer_stream_fn is not None:
            await self._execute_streaming(query, updater)
            return
        try:
            # to_thread: a blocking answer_fn must not freeze the whole
            # server loop (card GETs, other requests) while it runs.
            result = await asyncio.to_thread(self._answer_fn, query)
        except Exception as e:  # noqa: BLE001 - surface as FAILED, never hang
            await updater.update_status(
                state=TaskState.TASK_STATE_FAILED,
                message=new_text_message(f"内部错误: {e}"),
            )
            return
        await updater.add_artifact(
            parts=[new_text_part(text=result, media_type="text/plain")])
        await updater.update_status(
            state=TaskState.TASK_STATE_COMPLETED,
            message=new_text_message("完成"),
        )

    async def cancel(
        self, context: RequestContext, event_queue: EventQueue
    ) -> None:
        raise NotImplementedError("Cancel is not supported.")

    async def _execute_streaming(self, query: str,
                                  updater: TaskUpdater) -> None:
        """Streaming path: bridge the sync generator, map its events."""
        import uuid as _uuid

        from agent_radar.a2a.streaming import bridge_sync_stream

        artifact_id = _uuid.uuid4().hex  # stable id across ALL chunks
        first_chunk = True
        try:
            async for ev in bridge_sync_stream(
                    self._answer_stream_fn(query)):
                outcome = await self._handle_stream_event(
                    ev, updater, artifact_id, first_chunk)
                if outcome == "delta":
                    first_chunk = False  # only deltas consume the create slot
                elif outcome in ("done", "error"):
                    return  # terminal reached inside the handler
        except Exception as e:  # noqa: BLE001 - FAILED terminal, never hang
            # A real exception mid-stream (LLM 429 fallback also dead,
            # network cut) must become a FAILED terminal — a raw stream
            # cut would leave the client treating the partial answer as
            # success and the task stuck WORKING (round-26 finding #1).
            await updater.failed(message=new_text_message(f"内部错误: {e}"))
            return
        # Generator exhausted without a terminal event (defensive).
        await updater.complete(message=new_text_message("完成"))

    async def _handle_stream_event(self, ev: dict, updater: TaskUpdater,
                                   artifact_id: str,
                                   first_chunk: bool) -> str:
        """Map one orchestrator stream event; returns the event type so
        the caller can track first_chunk and terminal completion."""
        etype = ev.get("type")
        if etype == "delta":
            # Stable id + explicit append sequence: first chunk creates
            # (append unset), later chunks merge, last closes.
            await updater.add_artifact(
                artifact_id=artifact_id,
                parts=[new_text_part(text=ev.get("content", ""),
                                     media_type="text/plain")],
                append=None if first_chunk else True,
                last_chunk=False,
            )
            return "delta"
        elif etype == "tool":
            await updater.update_status(
                state=TaskState.TASK_STATE_WORKING,
                message=new_text_message(f"[调用工具:{ev.get('name', '')}]"),
            )
            return "tool"
        elif etype == "route":
            await updater.update_status(
                state=TaskState.TASK_STATE_WORKING,
                message=new_text_message(f"[已路由:{ev.get('dim', '')}]"),
            )
            return "route"
        elif etype == "done":
            await updater.add_artifact(
                artifact_id=artifact_id,
                parts=[new_text_part(text="", media_type="text/plain")],
                append=not first_chunk,
                last_chunk=True,
            )
            await updater.complete(message=new_text_message("完成"))
            return "done"
        elif etype == "error":
            await updater.failed(
                message=new_text_message(
                    ev.get("message", "unknown error")))
            return "error"
        return "other"


def build_a2a_app(answer_fn: Callable[[str], str] | None = None,
                  base_url: str = "http://demo",
                  answer_stream_fn: Callable | None = None) -> Starlette:
    """ASGI app: card routes + JSON-RPC routes over DefaultRequestHandler.

    answer_stream_fn: streaming executor path (card declares streaming);
    answer_fn alone: the 22c batch path (zero changes for existing
    callers — web.py / __main__.py / demo.py pass positionally)."""
    card = build_agent_card(base_url,
                            streaming=answer_stream_fn is not None)
    handler = DefaultRequestHandler(
        agent_executor=RadarAgentExecutor(
            answer_fn=answer_fn, answer_stream_fn=answer_stream_fn),
        task_store=InMemoryTaskStore(),
        agent_card=card,
    )
    routes = []
    routes.extend(create_agent_card_routes(card))
    routes.extend(create_jsonrpc_routes(handler, "/"))
    return Starlette(routes=routes)


def _has(obj: object, field: str) -> bool:
    """Proto-plus presence check: unset submessage fields return default
    empty instances (no AttributeError), so HasField is the only
    reliable way to know a field was actually set."""
    has = getattr(obj, "HasField", None)
    if has is None:
        return False
    try:
        return bool(has(field))
    except (ValueError, AttributeError):
        return False


def _is_failed(inner: object) -> bool:
    """True when the task status is FAILED.

    proto enum fields surface as bare ints in some shapes — compare by
    enum value (int-equal) as well as by enum-name."""
    from a2a.types import TaskState  # local import avoids cycles

    state = getattr(getattr(inner, "status", None), "state", None)
    state = getattr(state, "name", state)  # enum value -> its name, if any
    try:
        return (state == TaskState.TASK_STATE_FAILED
                or "TASK_STATE_FAILED" == str(state))
    except Exception:  # noqa: BLE001 - defensive
        return False


def extract_answer(chunk: object) -> str:
    """Best-effort text extraction from an A2A response chunk.

    Shapes, in order: StreamResponse.artifact_update (streaming delta
    chunks — parts concatenated), task artifacts -> the task's own
    status message -> a bare or StreamResponse-wrapped message. FAILED
    tasks yield "" — their status text ("内部错误…") must not
    masquerade as an answer. Degrades to "" instead of raising."""
    # Streaming delta chunks arrive as artifact_update events.
    if (hasattr(chunk, "artifact_update")
            and _has(chunk, "artifact_update")):
        au = chunk.artifact_update
        artifact = getattr(au, "artifact", None)
        return "".join(filter(None, (
            _part_text(p)
            for p in getattr(artifact, "parts", []) or [])))
    inner = chunk.task if _has(chunk, "task") else chunk
    if _has(inner, "status") and _is_failed(inner):
        return ""
    artifacts = getattr(inner, "artifacts", None) or []
    for artifact in artifacts:
        for part in getattr(artifact, "parts", []) or []:
            text = _part_text(part)
            if text:
                return text
    message = None
    if _has(inner, "status") and _has(inner.status, "message"):
        message = inner.status.message
    elif _has(inner, "message"):
        message = inner.message
    elif _has(chunk, "message"):
        message = chunk.message
    if message is not None:
        return _message_text(message)
    # Final fallback: `inner`/`chunk` may itself BE a Message whose
    # parts carry the text (bare-message shapes).
    return _message_text(inner)


def _part_text(part: object) -> str:
    # Proto Part exposes .text directly (a2a-sdk 1.4.1; no root wrapper).
    return getattr(part, "text", "") or ""


def _message_text(message: object) -> str:
    parts = getattr(message, "parts", None)
    if not parts:
        return ""
    return "\n".join(filter(None, (_part_text(p) for p in parts)))
