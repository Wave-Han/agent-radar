"""Orchestrator: classifies a user message and routes it to a dimension expert."""
import time

from agent_radar.agent.experts import DIMENSIONS, EXPERT_PROMPTS, EXPERT_TOOLS
from agent_radar.agent.loop import AgentLoop, Answer
from agent_radar.agent.tracing import TraceCollector, new_span_id
from agent_radar.llm.client import ChatClient

_ROUTE_PROMPT = (
    "判断用户问题主要属于下面哪个维度,只回复一个英文词,不要任何额外文字或标点:\n"
    "trend(技术生态趋势)、jobs(就业行情)、industry(行业动态)、"
    "learning(学习方向 / 路径)、general(其他或综合)。\n\n"
    "用户问题:"
)

SYNTHESIZE_PROMPT = """你是综合分析专家。以下是多个维度专家对同一问题的独立分析结果。
请综合它们的观点,给出一份完整、不重复的回答。

原始问题: {question}

各专家分析:
{expert_outputs}

要求:
- 整合不同维度的观点,不要逐个罗列专家名字
- 去重:相同的信息只出现一次
- 如果各专家有不同侧重点,自然融合而非拼接
- 保持原问题的格式规范(如涉及就业/行业,保持对应模板)
- 用简体中文,先给结论再展开。"""


class Orchestrator:
    """Routes each turn to a dimension expert (an AgentLoop with a focused prompt).

    Every run is traced (route/expert/tool spans) to <trace_dir> as JSONL;
    trace_dir=None disables tracing. Exceptions still write the partial trace."""

    def __init__(self, client: ChatClient, registry, max_iterations: int = 8,
                 route_client: ChatClient | None = None,
                 trace_dir: str | None = "traces"):
        self._client = client
        self._registry = registry
        self._max = max_iterations
        self._route_client = route_client or client
        self._trace_dir = trace_dir

    # ── tracing helpers ──────────────────────────────────────────

    def _start_trace(self, question: str):
        """Create collector + run span; (None, '') when tracing is off."""
        if self._trace_dir is None:
            return None, ""
        collector = TraceCollector(trace_dir=self._trace_dir,
                                   name="orchestrator.run")
        run_span = new_span_id()
        collector.emit("run.start", run_span, "", "orchestrator.run",
                       {"question": question[:100]})
        return collector, run_span

    @staticmethod
    def _bind_emit(collector, run_span: str):
        """Adapt loop events: empty parent_id binds to the run span."""
        def bound(event, span_id, parent_id, name, data):
            collector.emit(event, span_id, parent_id or run_span, name, data)
        return bound

    def _route_traced(self, user_message: str, collector, run_span: str) -> str:
        started = time.perf_counter()
        dim = self.route(user_message)
        collector.emit("route.done", new_span_id(), run_span, "route",
                       {"dim": dim,
                        "duration_ms": round((time.perf_counter() - started) * 1000)})
        return dim

    # ── entry points ─────────────────────────────────────────────

    def route(self, user_message: str) -> str:
        try:
            resp = self._route_client.chat(
                messages=[
                    {"role": "system", "content": "你是一个分类器,只输出维度标签,不要搜索。"},
                    {"role": "user", "content": _ROUTE_PROMPT + user_message},
                ],
                tools=[],
            )
            text = (resp.content or "").strip().lower()
            first = text.split()[0] if text else ""
            return first if first in DIMENSIONS else "general"
        except Exception:  # noqa: BLE001 - routing failure degrades to general
            return "general"

    def run(self, user_message: str, history: list[dict] | None = None) -> Answer:
        collector, run_span = self._start_trace(user_message)
        if collector is None:
            dim = self.route(user_message)
            expert = AgentLoop(
                self._client,
                self._registry.subset(EXPERT_TOOLS[dim]),
                max_iterations=self._max,
                system_prompt=EXPERT_PROMPTS[dim],
            )
            return expert.run(user_message, history=history)
        try:
            dim = self._route_traced(user_message, collector, run_span)
            expert = AgentLoop(
                self._client,
                self._registry.subset(EXPERT_TOOLS[dim]),
                max_iterations=self._max,
                system_prompt=EXPERT_PROMPTS[dim],
                on_event=self._bind_emit(collector, run_span),
                trace_name=f"expert:{dim}",
            )
            ans = expert.run(user_message, history=history)
            ans.trace_id = collector.trace_id
            collector.emit("run.done", run_span, "", "orchestrator.run",
                           {"content_len": len(ans.content),
                            "total_tokens": ans.total_tokens})
            return ans
        finally:
            collector.finish()

    def run_stream(self, user_message: str, history: list[dict] | None = None):
        """Streaming variant of run(): route event, then the expert's events."""
        collector, run_span = self._start_trace(user_message)
        if collector is None:
            dim = self.route(user_message)
            yield {"type": "route", "dim": dim}
            expert = AgentLoop(
                self._client,
                self._registry.subset(EXPERT_TOOLS[dim]),
                max_iterations=self._max,
                system_prompt=EXPERT_PROMPTS[dim],
            )
            yield from expert.run_stream(user_message, history=history)
            return
        try:
            dim = self._route_traced(user_message, collector, run_span)
            yield {"type": "route", "dim": dim}
            expert = AgentLoop(
                self._client,
                self._registry.subset(EXPERT_TOOLS[dim]),
                max_iterations=self._max,
                system_prompt=EXPERT_PROMPTS[dim],
                on_event=self._bind_emit(collector, run_span),
                trace_name=f"expert:{dim}",
            )
            for event in expert.run_stream(user_message, history=history):
                if event["type"] == "done":
                    event["trace_id"] = collector.trace_id
                yield event
            collector.emit("run.done", run_span, "", "orchestrator.run",
                           {"content_len": 0, "total_tokens": 0})
        finally:
            collector.finish()

    def run_parallel(self, question: str, dims: list[str],
                     history: list[dict] | None = None) -> Answer:
        """Run multiple experts concurrently, then synthesize into one answer."""
        from concurrent.futures import ThreadPoolExecutor

        collector, run_span = self._start_trace(question)
        if collector is None:
            return self._run_parallel_untraced(question, dims, history)
        try:
            def run_expert(dim: str) -> dict:
                expert = AgentLoop(
                    self._client, self._registry.subset(EXPERT_TOOLS[dim]),
                    max_iterations=self._max,
                    system_prompt=EXPERT_PROMPTS[dim],
                    on_event=self._bind_emit(collector, run_span),
                    trace_name=f"expert:{dim}",
                )
                return {"dim": dim, "answer": expert.run(question, history=history)}

            with ThreadPoolExecutor(max_workers=len(dims)) as executor:
                results = list(executor.map(run_expert, dims))

            synthesized = self._synthesize(question, results)
            all_tools = [t for r in results for t in r["answer"].tools_used]
            all_tokens = sum(r["answer"].total_tokens for r in results)
            collector.emit("run.done", run_span, "", "orchestrator.run",
                           {"content_len": len(synthesized),
                            "total_tokens": all_tokens,
                            "dims": dims})
            return Answer(content=synthesized, tools_used=all_tools,
                          total_tokens=all_tokens,
                          trace_id=collector.trace_id)
        finally:
            collector.finish()

    def _run_parallel_untraced(self, question, dims, history) -> Answer:
        """Original parallel path, kept for trace_dir=None."""
        from concurrent.futures import ThreadPoolExecutor

        def run_expert(dim: str) -> dict:
            expert = AgentLoop(
                self._client, self._registry.subset(EXPERT_TOOLS[dim]),
                max_iterations=self._max,
                system_prompt=EXPERT_PROMPTS[dim],
            )
            return {"dim": dim, "answer": expert.run(question, history=history)}

        with ThreadPoolExecutor(max_workers=len(dims)) as executor:
            results = list(executor.map(run_expert, dims))
        synthesized = self._synthesize(question, results)
        all_tools = [t for r in results for t in r["answer"].tools_used]
        all_tokens = sum(r["answer"].total_tokens for r in results)
        return Answer(content=synthesized, tools_used=all_tools,
                      total_tokens=all_tokens)

    def _synthesize(self, question: str, results: list[dict]) -> str:
        """Combine multiple expert answers into one coherent response."""
        outputs = "\n\n".join(
            f"【{r['dim']}】\n{r['answer'].content}" for r in results
        )
        prompt = SYNTHESIZE_PROMPT.format(
            question=question, expert_outputs=outputs
        )
        resp = self._client.chat(
            messages=[{"role": "user", "content": prompt}],
            tools=[],
        )
        return resp.content or ""
