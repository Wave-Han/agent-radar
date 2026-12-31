"""Multi-turn evals: measure whether turn-2 answers BUILD ON turn-1
context (the round-21 context-engineering capability, until now the only
core capability with no eval coverage)."""

from agent_radar.agent.conversation import ConversationHistory
from agent_radar.eval_quality import judge_answer

MULTI_TURN_CASES = [
    {
        "turn1": {
            "question": (
                "我是 Java 后端 3 年,主要写 Spring 微服务,"
                "想转 AI agent 开发,给我一个分阶段的转型路径。"
            )
        },
        "turn2": {
            "question": "在你刚才给的方案基础上,细化第二阶段:给出具体的学习清单(可执行条目)。",
            "criteria": [
                "答案承接了第一轮(明确提到 Java/Spring 或先前方案的具体阶段)",
                "细化的是先前方案的第二阶段(而非另起炉灶给全新方案)",
                "给出了具体可执行的学习清单条目",
            ],
        },
    },
    {
        "turn1": {
            "question": (
                "我在做 agent 框架选型,已了解 LangChain 和 AutoGen 的定位差异,"
                "结合 2026 年的生态,推荐我选哪个,为什么?"
            )
        },
        "turn2": {
            "question": "就你刚才推荐的框架,对比另一个,给我核心优势的具体清单。",
            "criteria": [
                "答案承接了第一轮(围绕先前推荐的框架展开)",
                "对比对象是第一轮讨论过的另一个框架",
                "给出了具体优势条目(非泛泛而谈)",
            ],
        },
    },
    {
        "turn1": {
            "question": (
                "我是数据分析师,Python 熟悉,"
                "但没写过服务端代码,想转 AI agent 开发。"
            )
        },
        "turn2": {
            "question": "基于我的情况,给我第一周的具体起步任务安排。",
            "criteria": [
                "答案承接了第一轮(提到数据分析/Python/无服务端背景)",
                "起步任务贴合该背景(不要求服务端经验前置)",
                "给出了具体的第一周任务条目",
            ],
        },
    },
]

# Structured two-turn transcript: the judge needs BOTH turns in clearly
# separated sections — continuity is only judgeable against the prior
# context. Fed through judge_answer's `question` slot.
MULTI_JUDGE_PROMPT = (
    "【第一轮】\n用户:{turn1_q}\n回答:{turn1_a}\n\n"
    "【第二轮】\n用户:{turn2_q}\n回答:{turn2_a}"
)


def build_transcript(turn1_q: str, turn1_a: str,
                     turn2_q: str, turn2_a: str) -> str:
    """Assemble the two-turn transcript with explicit section markers."""
    return MULTI_JUDGE_PROMPT.format(
        turn1_q=turn1_q, turn1_a=turn1_a, turn2_q=turn2_q, turn2_a=turn2_a,
    )


def run_multi_turn_evals(orchestrator, client, cases=None) -> dict:
    """Run each case as a two-turn conversation; judge turn 2 for
    context continuity. `passed` derivation happens in main (mirror
    eval_quality timing) — this runner returns raw judge data."""
    cases = MULTI_TURN_CASES if cases is None else cases
    summaries = []
    for case in cases:
        # Fresh history per case; max_chars generous so a long real turn-1
        # answer stays verbatim (default 6000 would compact it into a
        # mechanical summary and continuity criteria would false-red).
        history = ConversationHistory(max_pairs=8, keep_pairs=3,
                                       max_chars=20_000)
        q1 = case["turn1"]["question"]
        ans1 = orchestrator.run(q1)
        history.append_turn(q1, ans1.content)
        q2 = case["turn2"]["question"]
        ans2 = orchestrator.run(q2, history=history.messages())
        transcript = build_transcript(q1, ans1.content, q2, ans2.content)
        judge = judge_answer(
            client, transcript, case["turn2"]["criteria"], ans2.content)
        previews = (ans2.content[:200] + "...") if len(ans2.content) > 200 else ans2.content
        summaries.append({
            "question": q2,
            "tools_used": ans2.tools_used,
            "total_tokens": ans2.total_tokens,
            "answer_preview": previews,
            "judge": judge,
        })
    total_criteria = sum(s["judge"]["total"] for s in summaries)
    passed_criteria = sum(s["judge"]["passed"] for s in summaries)
    return {
        "cases": summaries,
        "total_criteria": total_criteria,
        "passed_criteria": passed_criteria,
        "accuracy": (passed_criteria / total_criteria) if total_criteria else 0.0,
    }


def print_multi_report(summary: dict) -> None:
    """Print a human-readable multi-turn eval report."""
    for s in summary["cases"]:
        print(f"\n{'=' * 60}")
        print(f"问题: {s['question']}")
        print(f"回答预览: {s['answer_preview']}")
        j = s["judge"]
        for i, r in enumerate(j["results"]):
            mark = "PASS" if r else ("FAIL" if r is False else "?")
            print(f"  标准{i + 1}: {mark}")
        print(f"  得分: {j['passed']}/{j['total']}")
    print(f"\n{'=' * 60}")
    acc = summary["accuracy"] * 100
    print(f"承接通过率: {summary['passed_criteria']}/{summary['total_criteria']} ({acc:.1f}%)")