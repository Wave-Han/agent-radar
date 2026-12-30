from agent_radar.agent.loop import (
    INDUSTRY_BRIEF_TEMPLATE,
    JOB_CARD_TEMPLATE,
    AgentLoop,
    SYSTEM_PROMPT,
)
from agent_radar.agent.registry import ToolRegistry
from agent_radar.llm.client import ChatResponse, ToolCall


class FakeClient:
    """Replays a scripted sequence of ChatResponses."""
    def __init__(self, sequence):
        self._seq = list(sequence)
        self._i = 0

    def chat(self, messages, tools, tool_choice="auto"):
        resp = self._seq[self._i]
        self._i += 1
        return resp


def _resp(content=None, tool_calls=None):
    return ChatResponse(content=content, tool_calls=tool_calls or [])


def _echo_registry():
    reg = ToolRegistry()
    reg.register(
        {"type": "function", "function": {
            "name": "echo", "parameters": {"type": "object", "properties": {}}}},
        lambda **kw: "ECHO",
    )
    return reg


def test_loop_runs_tool_then_answers():
    client = FakeClient([
        _resp(tool_calls=[ToolCall(id="1", name="echo", arguments={})]),
        _resp(content="done"),
    ])
    ans = AgentLoop(client, _echo_registry()).run("hi")
    assert ans.content == "done"
    assert ans.tools_used == ["echo"]


def test_loop_recovers_when_model_calls_unregistered_tool():
    # GLM sometimes emits its built-in web_search as a tool_call even
    # though it is not in the registry; the loop must turn that into an
    # observation and let the model answer anyway.
    client = FakeClient([
        _resp(tool_calls=[ToolCall(id="1", name="web_search", arguments={})]),
        _resp(content="recovered"),
    ])
    ans = AgentLoop(client, _echo_registry()).run("hi")
    assert ans.content == "recovered"


def test_run_keeps_content_emitted_alongside_tool_calls():
    # glm-5.3 emits the deliverable and a tool call in the SAME turn,
    # then a short wrap-up next turn; the deliverable must survive in
    # the final answer instead of being overwritten by the wrap-up.
    client = FakeClient([
        _resp(content="【本周可执行清单】P0: 跑通 Demo",
              tool_calls=[ToolCall(id="1", name="echo", arguments={})]),
        _resp(content="已记录,随时告诉我进展。"),
    ])
    ans = AgentLoop(client, _echo_registry()).run("hi")
    assert "本周可执行清单" in ans.content
    assert "已记录" in ans.content


def test_run_emits_full_event_sequence_with_parentage():
    events = []

    def on_event(event, span_id, parent_id, name, data):
        events.append({"event": event, "span": span_id,
                       "parent": parent_id, "name": name})

    client = FakeClient([
        _resp(tool_calls=[ToolCall(id="1", name="echo", arguments={})]),
        _resp(content="done"),
    ])
    ans = AgentLoop(client, _echo_registry(),
                    on_event=on_event, trace_name="expert:jobs").run("hi")
    kinds = [e["event"] for e in events]
    # exact sequence: one expert.start; EVERY turn has start+done;
    # tool events sit inside their turn (plan's comment missed turn-2 start)
    assert kinds == ["expert.start", "turn.start", "tool.call",
                     "tool.result", "turn.done", "turn.start", "turn.done"]
    # parentage: tools under their turn, turns under the expert span
    expert_span = events[0]["span"]
    turn_start = next(e for e in events if e["event"] == "turn.start")
    tool_evt = next(e for e in events if e["event"] == "tool.call")
    assert tool_evt["parent"] == turn_start["span"]
    assert turn_start["parent"] == expert_span
    assert events[0]["name"] == "expert:jobs"
    assert ans.trace_id is None  # filled by orchestrator, not the loop


def test_run_without_on_event_unchanged():
    client = FakeClient([_resp(content="ok")])
    ans = AgentLoop(client, _echo_registry()).run("hi")
    assert ans.content == "ok"


def test_loop_caps_at_max_iterations():
    # Always requests a tool call -> never terminates naturally.
    forever = _resp(tool_calls=[ToolCall(id="1", name="echo", arguments={})])
    client = FakeClient([forever] * 10)
    ans = AgentLoop(client, _echo_registry(), max_iterations=2).run("hi")
    assert "最大" in ans.content
    assert ans.tools_used == ["echo", "echo"]


def test_loop_sends_system_prompt_first():
    seen = {}

    class _C:
        def chat(self, messages, tools, tool_choice="auto"):
            seen["first_role"] = messages[0]["role"]
            seen["first_text"] = messages[0]["content"]
            return ChatResponse(content="ok")

    AgentLoop(_C(), _echo_registry()).run("hi")
    assert seen["first_role"] == "system"
    assert "AgentRadar" in seen["first_text"]


def test_system_prompt_covers_jobs_and_industry():
    assert "就业" in SYSTEM_PROMPT
    assert "行业动态" in SYSTEM_PROMPT


def test_job_card_template_has_required_fields():
    assert "岗位方向" in JOB_CARD_TEMPLATE
    assert "薪资" in JOB_CARD_TEMPLATE
    assert "近似" in JOB_CARD_TEMPLATE
    assert "来源" in JOB_CARD_TEMPLATE


def test_industry_brief_template_has_required_fields():
    assert "动态" in INDUSTRY_BRIEF_TEMPLATE
    assert "趋势" in INDUSTRY_BRIEF_TEMPLATE
    assert "来源" in INDUSTRY_BRIEF_TEMPLATE


def test_system_prompt_embeds_both_templates():
    # The f-string prompt must contain the template fields so the model sees the format.
    assert "岗位方向" in SYSTEM_PROMPT
    assert "近期重要动态" in SYSTEM_PROMPT


class _ScriptStreamClient:
    """Turn 1: delta + tool_calls; turn 2: delta only."""
    def __init__(self):
        self.turn = 0

    def stream(self, messages, tools, tool_choice="auto"):
        self.turn += 1
        if self.turn == 1:
            yield {"type": "delta", "content": "想"}
            yield {"type": "tool_calls", "tool_calls": [
                {"id": "1", "name": "echo", "arguments": {}}
            ]}
        else:
            yield {"type": "delta", "content": "done"}


def test_run_stream_tool_round_then_done():
    events = list(AgentLoop(_ScriptStreamClient(), _echo_registry()).run_stream("hi"))
    assert [e["type"] for e in events] == ["delta", "tool", "delta", "done"]
    assert events[1]["name"] == "echo"
    assert events[3]["tools_used"] == ["echo"]


def test_run_stream_content_only():
    class _Once:
        def stream(self, messages, tools, tool_choice="auto"):
            yield {"type": "delta", "content": "答案"}

    events = list(AgentLoop(_Once(), _echo_registry()).run_stream("hi"))
    assert [e["type"] for e in events] == ["delta", "done"]
    assert events[1]["tools_used"] == []


def test_run_stream_caps_at_max_iterations():
    class _ForeverTools:
        def stream(self, messages, tools, tool_choice="auto"):
            yield {"type": "tool_calls", "tool_calls": [
                {"id": "1", "name": "echo", "arguments": {}}
            ]}

    events = list(AgentLoop(_ForeverTools(), _echo_registry(),
                           max_iterations=2).run_stream("hi"))
    assert events[-1]["type"] == "error"


def test_loop_accumulates_total_tokens():
    class _UsageClient:
        def __init__(self):
            self.turn = 0

        def chat(self, messages, tools, tool_choice="auto"):
            self.turn += 1
            usage = {"total_tokens": 10 * self.turn}
            if self.turn == 1:
                return ChatResponse(
                    tool_calls=[ToolCall(id="1", name="echo", arguments={})],
                    usage=usage,
                )
            return ChatResponse(content="done", usage=usage)

    ans = AgentLoop(_UsageClient(), _echo_registry()).run("hi")
    assert ans.total_tokens == 30  # 10 + 20 across two turns


def test_run_stream_turn_done_records_tokens_as_unmeasured():
    # None means "not measured in stream mode" — a plain 0 would read as
    # a real zero-token turn in the trace.
    events = []

    def on_event(event, span_id, parent_id, name, data):
        events.append((event, dict(data)))

    class _StreamClient:
        def stream(self, messages, tools, tool_choice="auto"):
            yield {"type": "delta", "content": "答"}

    loop = AgentLoop(_StreamClient(), _echo_registry(), on_event=on_event)
    list(loop.run_stream("hi"))
    turn_done = next(d for e, d in events if e == "turn.done")
    assert turn_done["tokens"] is None
