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

# Structured transcript fed through judge_answer's `question` slot:
# turn 1 IN FULL (question + answer — the continuity reference), turn 2
# QUESTION ONLY — the turn-2 answer goes in judge_answer's answer slot,
# otherwise it would appear twice and double the judge tokens.
MULTI_JUDGE_PROMPT = (
    "【第一轮】\n用户:{turn1_q}\n回答:{turn1_a}\n\n"
    "【第二轮的问题(待判回答见下方回答栏)】\n用户:{turn2_q}"
)


def build_transcript(turn1_q: str, turn1_a: str, turn2_q: str) -> str:
    """Assemble the judge transcript: turn 1 in full (continuity
    reference) + the turn-2 question. The turn-2 ANSWER travels in
    judge_answer's answer slot — not duplicated here."""
    return MULTI_JUDGE_PROMPT.format(
        turn1_q=turn1_q, turn1_a=turn1_a, turn2_q=turn2_q,
    )


def run_multi_turn_evals(orchestrator, client, cases=None) -> dict:
    """Run each case as a two-turn conversation; judge turn 2 for
    context continuity. `passed` derivation happens in main (mirror
    eval_quality timing) — this runner returns raw judge data."""
    cases = MULTI_TURN_CASES if cases is None else cases
    summaries = []
    for case in cases:
        # Fresh history per case. The verbatim guarantee for a 2-turn case
        # comes from the compaction FLOOR-OF-1 (a single pair is never
        # compacted at any max_chars), not from this explicit budget —
        # max_chars=20000 is belt-and-suspenders for future 3+ turn cases.
        history = ConversationHistory(max_pairs=8, keep_pairs=3,
                                       max_chars=20_000)
        q1 = case["turn1"]["question"]
        ans1 = orchestrator.run(q1)
        history.append_turn(q1, ans1.content)
        q2 = case["turn2"]["question"]
        ans2 = orchestrator.run(q2, history=history.messages())
        transcript = build_transcript(q1, ans1.content, q2)
        judge = judge_answer(
            client, transcript, case["turn2"]["criteria"], ans2.content)
        previews = (ans2.content[:200] + "...") if len(ans2.content) > 200 else ans2.content
        turn1_preview = (
            ans1.content[:200] + "...") if len(ans1.content) > 200 else ans1.content
        summaries.append({
            "question": q2,
            # Turn-1 context travels with the record: a red continuity
            # flag must be auditable without re-running the eval.
            "turn1_question": q1,
            "turn1_preview": turn1_preview,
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

def main() -> None:
    """Run the multi-turn evals against the real wiring and archive them.

    `passed` per case is derived HERE (from the judge data) before
    saving — the runner stays pure (mirror eval_quality timing)."""
    import os

    from agent_radar.config import ensure_utf8_stdout, load_config
    from agent_radar.eval_store import (
        EVAL_RESULTS_DIR, default_thresholds, save_eval,
    )

    ensure_utf8_stdout()
    from agent_radar.agent.orchestrator import Orchestrator
    from agent_radar.cli import build_client, build_registry
    from agent_radar.data.github_client import GitHubClient
    from agent_radar.data.search_client import ZhipuSearchClient
    from agent_radar.llm.client import ZhipuEmbeddingClient
    from agent_radar.store.db import get_connection, init_db

    config = load_config()
    if not config.zhipu_api_key:
        raise SystemExit("缺少 ZHIPU_API_KEY,请在 .env 中配置(参考 .env.example)。")

    conn = get_connection(config.db_path)
    init_db(conn)
    client = build_client(config)
    embedder = ZhipuEmbeddingClient(config.zhipu_api_key)
    searcher = ZhipuSearchClient(config.zhipu_api_key)
    registry = build_registry(conn, GitHubClient(token=config.github_token),
                              embedder=embedder, searcher=searcher)
    orchestrator = Orchestrator(client, registry,
                                 max_iterations=config.max_iterations,
                                 trace_dir="traces")

    print(f"多轮评测:共 {len(MULTI_TURN_CASES)} 组 × 2 轮"
          f"(承接质量;每组两次完整 run + 一次 judge)...\n")
    summary = run_multi_turn_evals(orchestrator, client)
    # Derive per-case `passed` from the judge verdicts (main-level, so the
    # runner returns raw data and stays pure).
    for case in summary["cases"]:
        judge = case["judge"]
        case["passed"] = (
            judge["passed"] == judge["total"]
            if judge["total"] else False)
    print_multi_report(summary)
    results_dir = os.environ.get("AGENT_RADAR_EVAL_RESULTS_DIR",
                                 EVAL_RESULTS_DIR)
    models = {"model": config.model,
              "route_model": config.route_model or "",
              "deepseek_model": config.deepseek_model}
    eval_id = save_eval("multi_turn", summary, models=models,
                        thresholds=default_thresholds(),
                        results_dir=results_dir)
    print(f"\n已存档 eval: {eval_id}")


if __name__ == "__main__":
    main()
