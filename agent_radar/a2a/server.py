"""A2A server: AgentCard, executor wrapping a sync answer function, ASGI app.

Built on the official a2a-sdk (DefaultRequestHandler + route factories).
The executor takes a plain sync `answer_fn: Callable[[str], str]` so the
protocol layer stays decoupled from the orchestrator (testable seam)."""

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


def build_agent_card(base_url: str) -> AgentCard:
    """Public-facing agent card: 5 dimension experts as skills."""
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
        capabilities=AgentCapabilities(streaming=False),
        supported_interfaces=[
            AgentInterface(protocol_binding="JSONRPC", url=base_url)
        ],
        skills=skills,
    )


class RadarAgentExecutor(AgentExecutor):
    """Wraps a sync answer function (str -> str) into the A2A protocol.

    Exceptions inside answer_fn become a FAILED terminal event — a
    silent exception would leave the client waiting forever."""

    def __init__(self, answer_fn: Callable[[str], str]) -> None:
        self._answer_fn = answer_fn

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
        try:
            result = self._answer_fn(query)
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


def build_a2a_app(answer_fn: Callable[[str], str], base_url: str) -> Starlette:
    """ASGI app: card routes + JSON-RPC routes over DefaultRequestHandler."""
    card = build_agent_card(base_url)
    handler = DefaultRequestHandler(
        agent_executor=RadarAgentExecutor(answer_fn),
        task_store=InMemoryTaskStore(),
        agent_card=card,
    )
    routes = []
    routes.extend(create_agent_card_routes(card))
    routes.extend(create_jsonrpc_routes(handler, "/"))
    return Starlette(routes=routes)


def extract_answer(chunk: object) -> str:
    """Best-effort text extraction from an A2A response chunk.

    Handles the two response shapes the SDK emits (Task with text
    artifacts; plain Message) — anything else degrades to empty string
    rather than raising."""
    # Task form: artifacts -> parts
    artifacts = getattr(chunk, "artifacts", None)
    for artifact in artifacts or []:
        for part in getattr(artifact, "parts", []) or []:
            text = _part_text(part)
            if text:
                return text
    # Message form
    return _message_text(chunk) or ""


def _part_text(part: object) -> str:
    # Proto Part exposes .text directly (a2a-sdk 1.4.1; no root wrapper).
    return getattr(part, "text", "") or ""


def _message_text(message: object) -> str:
    parts = getattr(message, "parts", None)
    if not parts:
        return ""
    return "\n".join(filter(None, (_part_text(p) for p in parts)))
