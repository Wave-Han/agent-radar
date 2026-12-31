"""Round 24: multi-turn eval runner — context-continuity contract tests."""

from agent_radar.agent.loop import Answer
from agent_radar.eval_multi import (
    MULTI_TURN_CASES, build_transcript, run_multi_turn_evals,
)
from agent_radar.llm.client import ChatResponse


def test_cases_well_formed():
    # Every case: non-empty turn1 question, turn2 question, >= 2 criteria.
    for case in MULTI_TURN_CASES:
        assert case["turn1"]["question"].strip()
        assert case["turn2"]["question"].strip()
        assert len(case["turn2"]["criteria"]) >= 2
        assert all(c.strip() for c in case["turn2"]["criteria"])


class _RecordingOrch:
    """Records (message, history) kwargs; replays canned Answers."""

    def __init__(self, replies):
        self._replies = list(replies)
        self.calls = []

    def run(self, message, history=None):
        self.calls.append({"message": message, "history": history})
        return Answer(content=self._replies.pop(0))


class _FakeJudgeClient:
    """Always passes every criterion; records the judge prompt."""

    def __init__(self, verdicts=None):
        self.seen_prompts = []
        self._verdicts = verdicts

    def chat(self, messages, tools):
        self.seen_prompts.append(messages[0]["content"])
        lines = "".join(
            f"标准{i}: PASS\n" for i in range(1, len(self._verdicts or []) + 1)
        ) if self._verdicts else ""
        content = lines + "总分: 全部通过"
        return ChatResponse(content=content)


def test_turn_two_receives_turn_one_pair():
    # THE contract this round guards: turn 2's orchestrator call must
    # carry turn 1's user/assistant pair verbatim (21-round capability).
    one_case = [MULTI_TURN_CASES[0]]
    orch = _RecordingOrch(["turn1 的回答", "turn2 的回答"])
    run_multi_turn_evals(orch, _FakeJudgeClient(), cases=one_case)
    assert len(orch.calls) == 2
    assert orch.calls[0]["history"] is None  # turn 1: fresh start
    q1 = MULTI_TURN_CASES[0]["turn1"]["question"]
    assert orch.calls[1]["history"] == [
        {"role": "user", "content": q1},
        {"role": "assistant", "content": "turn1 的回答"},
    ]


def test_long_turn_one_answer_not_compacted():
    # max_chars=20000 in the eval-side history: a 7000-char turn 1 answer
    # must stay verbatim (default 6000 would compact it into a mechanical
    # summary and the continuity criteria would false-red).
    long_answer = "长" * 7000
    orch = _RecordingOrch([long_answer, "答二"])
    run_multi_turn_evals(orch, _FakeJudgeClient(),
                         cases=[MULTI_TURN_CASES[0]])
    history = orch.calls[1]["history"]
    assert "[历史摘要]" not in str(history)
    assert history[-1]["content"] == long_answer


def test_build_transcript_sections_both_turns():
    text = build_transcript("问一", "答一", "问二", "答二")
    assert "第一轮" in text and "第二轮" in text
    assert "问一" in text and "答一" in text
    assert "问二" in text and "答二" in text


def test_judge_receives_two_turn_transcript():
    # The judge must see BOTH turns (structured sections) — continuity
    # can only be judged against the prior context.
    orch = _RecordingOrch(["答一内容", "答二内容"])
    judge_client = _FakeJudgeClient(verdicts=[True, True, True])
    run_multi_turn_evals(orch, judge_client, cases=[MULTI_TURN_CASES[0]])
    prompt = judge_client.seen_prompts[0]
    assert "第一轮" in prompt and "第二轮" in prompt
    assert "答一内容" in prompt and "答二内容" in prompt


def test_summary_structure_and_preview_truncation():
    long_answer = "x" * 300
    orch = _RecordingOrch(["turn1 回答", long_answer])
    summary = run_multi_turn_evals(orch, _FakeJudgeClient(),
                                    cases=[MULTI_TURN_CASES[0]])
    case = summary["cases"][0]
    assert case["question"] == MULTI_TURN_CASES[0]["turn2"]["question"]
    assert case["answer_preview"].endswith("...")
    assert len(case["answer_preview"]) <= 203  # 200 chars + ellipsis
    assert case["judge"]["total"] == len(
        MULTI_TURN_CASES[0]["turn2"]["criteria"])
    assert "accuracy" in summary
    assert "total_criteria" in summary and "passed_criteria" in summary
    # `passed` derivation happens in main (mirror eval_quality timing)
    assert "passed" not in case