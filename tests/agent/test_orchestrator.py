import pytest

from agent_radar.agent.experts import EXPERT_TOOLS
from agent_radar.agent.orchestrator import Orchestrator
from agent_radar.agent.registry import ToolRegistry
from agent_radar.agent.tracing import load_trace
from agent_radar.llm.client import ChatResponse, ToolCall


class _ScriptedClient:
    """First chat() = router (returns label); later chat()s = expert turns."""
    def __init__(self, label, expert_reply="expert-answer"):
        self._label = label
        self._expert_reply = expert_reply
        self._n = 0
        self.expert_systems = []

    def chat(self, messages, tools, tool_choice="auto"):
        self._n += 1
        if self._n == 1:  # router call
            return ChatResponse(content=self._label)
        self.expert_systems.append(messages[0]["content"])
        return ChatResponse(content=self._expert_reply)


def _empty_registry():
    return ToolRegistry()


def _full_registry():
    reg = ToolRegistry()
    for name in ["github_stats", "search_docs", "read_profile",
                 "update_profile", "read_memory", "write_memory",
                 "web_search", "ask_agent"]:
        reg.register({"type": "function", "function": {
            "name": name, "parameters": {"type": "object", "properties": {}}}},
            lambda **kw: "ok")
    return reg


class _CaptureToolsClient:
    """chat() returns plain text; records tools of every non-empty-tools call."""
    def __init__(self, label):
        self._label = label
        self.tool_batches = []

    def chat(self, messages, tools, tool_choice="auto"):
        if tools:
            self.tool_batches.append({t["function"]["name"] for t in tools})
        if not self.tool_batches and not tools:
            return ChatResponse(content=self._label)  # router turn
        return ChatResponse(content="expert-answer")


def test_run_expert_gets_only_its_tools():
    for dim in ["trend", "jobs", "industry", "learning", "general"]:
        client = _CaptureToolsClient(dim)
        orch = Orchestrator(client, _full_registry(), trace_dir=None)
        orch.run("问题")
        assert client.tool_batches == [set(EXPERT_TOOLS[dim])]


def test_run_parallel_experts_get_only_their_tools():
    client = _CaptureToolsClient("jobs")
    orch = Orchestrator(client, _full_registry(), trace_dir=None)
    orch.run_parallel("问题", dims=["trend", "jobs"])
    # Order-insensitive: two worker threads may append in either order.
    assert len(client.tool_batches) == 2
    assert {frozenset(b) for b in client.tool_batches} == {
        frozenset(EXPERT_TOOLS["trend"]), frozenset(EXPERT_TOOLS["jobs"])}


def test_route_returns_each_dimension():
    for label in ["trend", "jobs", "industry", "learning", "general"]:
        orch = Orchestrator(_ScriptedClient(label), _empty_registry())
        assert orch.route("whatever") == label


def test_route_lowercases_and_trims():
    orch = Orchestrator(_ScriptedClient("  JOBS "), _empty_registry())
    assert orch.route("x") == "jobs"


def test_route_unknown_label_falls_back_to_general():
    orch = Orchestrator(_ScriptedClient("something-unknown"), _empty_registry())
    assert orch.route("x") == "general"


def test_route_empty_content_falls_back_to_general():
    orch = Orchestrator(_ScriptedClient(""), _empty_registry())
    assert orch.route("x") == "general"


def test_run_routes_to_expert_and_returns_answer():
    client = _ScriptedClient("jobs", expert_reply="就业答案")
    orch = Orchestrator(client, _full_registry(), trace_dir=None)
    ans = orch.run("AI agent 就业?")
    assert ans.content == "就业答案"
    # the expert turn used the jobs expert prompt
    assert "就业" in client.expert_systems[0]


class _StreamRouteClient:
    """chat() = router label; stream() = expert events."""
    def __init__(self, label="jobs"):
        self._label = label

    def chat(self, messages, tools, tool_choice="auto"):
        return ChatResponse(content=self._label)

    def stream(self, messages, tools, tool_choice="auto"):
        yield {"type": "delta", "content": "就业答案"}


def test_run_stream_emits_route_then_expert_events():
    orch = Orchestrator(_StreamRouteClient("jobs"), _full_registry(), trace_dir=None)
    events = list(orch.run_stream("AI agent 就业?"))
    assert events[0] == {"type": "route", "dim": "jobs"}
    assert events[1] == {"type": "delta", "content": "就业答案"}


class _CheapRouteClient:
    """Simulates a separate cheap route client."""
    def __init__(self, label="trend"):
        self._label = label
        self.calls = 0

    def chat(self, messages, tools, tool_choice="auto"):
        self.calls += 1
        return ChatResponse(content=self._label)


class _ExpensiveClient:
    """The main client; should NOT be called for routing when route_client exists."""
    def __init__(self):
        self.calls = 0

    def chat(self, messages, tools, tool_choice="auto"):
        self.calls += 1
        return ChatResponse(content="jobs")


def test_route_uses_route_client_when_provided():
    route_client = _CheapRouteClient("trend")
    expensive = _ExpensiveClient()
    orch = Orchestrator(expensive, _empty_registry(), route_client=route_client)
    assert orch.route("whatever") == "trend"
    assert route_client.calls == 1
    assert expensive.calls == 0  # routing did not touch the expensive client


def test_route_falls_back_to_general_on_route_client_failure():
    class _BrokenRoute:
        def chat(self, messages, tools, tool_choice="auto"):
            raise RuntimeError("route model down")

    orch = Orchestrator(_ExpensiveClient(), _empty_registry(),
                        route_client=_BrokenRoute())
    assert orch.route("anything") == "general"


# ── Parallel expert tests ──────────────────────────────────────────

import threading


class _ParallelMockClient:
    """Distinguishes expert calls (system message) from synthesis calls (user-only)."""
    def __init__(self):
        self._lock = threading.Lock()
        self.expert_count = 0
        self.synthesis_count = 0

    def chat(self, messages, tools, tool_choice="auto"):
        if messages and messages[0].get("role") == "user":
            # Synthesis call has no system message
            self.synthesis_count += 1
            return ChatResponse(content="synthesized-result")
        # Expert call has a system message
        with self._lock:
            self.expert_count += 1
        return ChatResponse(content="expert-perspective")


def test_run_parallel_runs_experts_and_synthesizes():
    client = _ParallelMockClient()
    orch = Orchestrator(client, _full_registry(), trace_dir=None)
    ans = orch.run_parallel("AI agent 全景分析", ["trend", "jobs", "industry"])
    assert ans.content == "synthesized-result"
    assert client.expert_count == 3
    assert client.synthesis_count == 1


def test_run_parallel_aggregates_tokens():
    class _TokenClient:
        def __init__(self):
            self._lock = threading.Lock()

        def chat(self, messages, tools, tool_choice="auto"):
            if messages and messages[0].get("role") == "user":
                return ChatResponse(content="combined")
            return ChatResponse(content="expert", usage={"total_tokens": 100})

    client = _TokenClient()
    orch = Orchestrator(client, _full_registry(), trace_dir=None)
    ans = orch.run_parallel("test", ["trend", "jobs", "industry"])
    assert ans.total_tokens == 300  # 3 experts × 100 tokens each


def test_synthesize_prompt_contains_expert_outputs():
    captured = []

    class _CaptureClient:
        def chat(self, messages, tools, tool_choice="auto"):
            if messages and messages[0].get("role") == "user":
                captured.append(messages[0]["content"])
                return ChatResponse(content="ok")
            return ChatResponse(content="expert-answer")

    orch = Orchestrator(_CaptureClient(), _full_registry(), trace_dir=None)
    orch.run_parallel("test question", ["trend", "jobs"])
    assert len(captured) == 1
    assert "trend" in captured[0]
    assert "jobs" in captured[0]
    assert "expert-answer" in captured[0]
    assert "test question" in captured[0]


# ── Tracing tests ──────────────────────────────────────────────────

def test_run_writes_trace_file_and_sets_answer_trace_id(tmp_path):
    client = _ScriptedClient("jobs", expert_reply="答案")
    orch = Orchestrator(client, _full_registry(), trace_dir=str(tmp_path))
    ans = orch.run("AI agent 就业?")
    assert ans.trace_id is not None
    trace = load_trace(str(tmp_path), ans.trace_id)
    assert trace is not None
    kinds = [e["event"] for e in trace["events"]]
    assert trace["events"][0]["event"] == "run.start"
    assert "route.done" in kinds
    assert "tool.call" not in kinds  # scripted expert made no tool calls


def test_run_trace_records_tool_events(tmp_path):
    class _ToolTurnClient:
        """Router turn 1, expert requests read_profile, then answers."""
        def __init__(self, label="jobs"):
            self._label = label
            self._n = 0

        def chat(self, messages, tools, tool_choice="auto"):
            self._n += 1
            if self._n == 1:
                return ChatResponse(content=self._label)
            if self._n == 2:
                return ChatResponse(tool_calls=[
                    ToolCall(id="t", name="read_profile", arguments={})])
            return ChatResponse(content="答案")

    orch = Orchestrator(_ToolTurnClient(), _full_registry(),
                        trace_dir=str(tmp_path))
    ans = orch.run("AI agent 就业?")
    trace = load_trace(str(tmp_path), ans.trace_id)
    names = [e["name"] for e in trace["events"] if e["event"] == "tool.call"]
    assert "read_profile" in names


def test_run_writes_partial_trace_on_exception(tmp_path):
    class _Boom:
        def chat(self, messages, tools, tool_choice="auto"):
            raise RuntimeError("model down")

    orch = Orchestrator(_Boom(), _full_registry(), trace_dir=str(tmp_path))
    with pytest.raises(RuntimeError):
        orch.run("问题")
    files = list(tmp_path.glob("*.jsonl"))
    assert len(files) == 1  # finally wrote the partial trace
    partial = load_trace(str(tmp_path), files[0].stem)
    kinds = [e["event"] for e in partial["events"]]
    assert "run.start" in kinds  # events collected before the crash survived


def test_trace_dir_none_disables_tracing(tmp_path):
    orch = Orchestrator(_ScriptedClient("jobs"), _full_registry(),
                        trace_dir=None)
    ans = orch.run("问题")
    assert ans.trace_id is None
    assert not list(tmp_path.glob("*.jsonl"))


def test_run_parallel_traced_writes_expert_branches(tmp_path):
    client = _ParallelMockClient()
    orch = Orchestrator(client, _full_registry(), trace_dir=str(tmp_path))
    ans = orch.run_parallel("问题", ["trend", "jobs"])
    assert ans.trace_id is not None
    trace = load_trace(str(tmp_path), ans.trace_id)
    names = sorted(e["name"] for e in trace["events"]
                   if e["event"] == "expert.start")
    assert names == ["expert:jobs", "expert:trend"]
    done = next(e for e in trace["events"] if e["event"] == "run.done")
    assert done["data"]["dims"] == ["trend", "jobs"]


def test_run_stream_done_event_carries_trace_id(tmp_path):
    orch = Orchestrator(_StreamRouteClient("jobs"), _full_registry(),
                        trace_dir=str(tmp_path))
    events = list(orch.run_stream("AI agent 就业?"))
    assert events[-1]["trace_id"] is not None
    trace = load_trace(str(tmp_path), events[-1]["trace_id"])
    assert trace is not None
    kinds = [e["event"] for e in trace["events"]]
    assert "run.start" in kinds and "route.done" in kinds


def test_early_stopped_stream_still_records_run_done(tmp_path):
    # run.done must be emitted BEFORE the done event is yielded, so a
    # consumer that stops at done (web UI, tests) still gets a complete
    # trace; explicit close() then writes the file immediately.
    orch = Orchestrator(_StreamRouteClient("jobs"), _full_registry(),
                        trace_dir=str(tmp_path))
    it = orch.run_stream("问题")
    trace_id = None
    for ev in it:
        if ev["type"] == "done":
            trace_id = ev["trace_id"]
            break
    it.close()
    trace = load_trace(str(tmp_path), trace_id)
    kinds = [e["event"] for e in trace["events"]]
    assert "run.done" in kinds
    assert "expert.start" in kinds


def test_max_iterations_stream_records_run_done_and_trace_id(tmp_path):
    # The error terminal (max iterations) must also record run.done with
    # an outcome marker — otherwise it is indistinguishable from a
    # mid-run crash trace; the error event carries trace_id too.
    class _ForeverToolStream:
        def chat(self, messages, tools, tool_choice="auto"):
            return ChatResponse(content="jobs")

        def stream(self, messages, tools, tool_choice="auto"):
            yield {"type": "tool_calls", "tool_calls": [
                {"id": "1", "name": "read_profile", "arguments": {}}]}

    orch = Orchestrator(_ForeverToolStream(), _full_registry(),
                        max_iterations=2, trace_dir=str(tmp_path))
    events = list(orch.run_stream("问题"))
    assert events[-1]["type"] == "error"           # max-iterations terminal
    assert "trace_id" in events[-1]                # error carries it too
    trace = load_trace(str(tmp_path), events[-1]["trace_id"])
    last = trace["events"][-1]
    assert last["event"] == "run.done"
    assert last["data"]["outcome"] == "error"
