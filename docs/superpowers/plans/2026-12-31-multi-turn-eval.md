# 多轮上下文评测 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `multi_turn` kind 第三类 eval:两轮用例(turn1 铺垫、turn2 承接)、judge 判承接质量、全链路进 store/gate/web/前端/workflow。

**Architecture:** 新 `agent_radar/eval_multi.py` 镜像 eval_quality(runner 纯逻辑、judge 复用 `judge_answer` 签名 + 新 `MULTI_JUDGE_PROMPT` 两轮分节模板);`ConversationHistory(max_chars=20000)` 防压缩假红牌;`passed` 派生在 main 落盘前。spec:`docs/superpowers/specs/2026-12-31-multi-turn-eval-design.md`(修订版,含 9 个复核修正——正则/append_turn/judge 装配/存量测试同步)。

**Tech Stack:** 现有栈零新依赖。

## Global Constraints

- spec §4 逐条(含修订):`_EVAL_ID_RE` 扩展、cmd_gate 两处 kind 列表 + 动态绿牌文案、`_seed` thresholds 补 multi_turn、types.ts kind union、workflow env 镜像、`max_chars=20000`
- 阈值 `multi_turn: 0.7`,env `AGENT_RADAR_EVAL_MULTI_THRESHOLD`
- 分支 `feat/multi-turn-eval`;每 Task 一提交;门禁 `pytest > file; EXIT=$?; [ $EXIT -eq 0 ] && git ...`(教训①)
- 前端:改后 `npx tsc --noEmit` + `npm run build` 双绿才算完
- 3 case × 2 轮;真实跑一次(约 9 次 agent 调用)作为 Task 3 的真实验证
- 代码注释英文

## Review Focus

1. **turn2 拿到的是 turn1 原文对**(fake orchestrator 的 history kwarg 断言)→ Task 1 核心契约测试
2. **judge 转录分节可读**(两轮分界明确,不判错轮)→ Task 1 judge 输入测试断言分节标记存在
3. **3 类缺一红牌**(gate 三类齐全才绿)→ Task 2 gate 测试(seed 三类)
4. **multi_turn 详情页 404 回归**(正则扩展后必须放行)→ Task 2 web 放行用例
5. **压缩假红牌**(turn1 超长回答触发压缩)→ `max_chars=20000` 落地 + 测试可注(用 ConversationHistory 默认值外的显式参数)

---

### Task 1: `eval_multi.py` 核心(runner + 用例 + judge 装配,TDD)

**Files:** Create `agent_radar/eval_multi.py`;Test `tests/test_eval_multi.py`

**Interfaces:**
- `MULTI_TURN_CASES: list[dict]`(spec §4 的形状:turn1.question / turn2.question / turn2.criteria 非空)
- `MULTI_JUDGE_PROMPT`(两轮分节:第一轮问/答、第二轮问/答,judge 判 turn2 criteria)
- `build_transcript(turn1_q, turn1_a, turn2_q, turn2_a) -> str`(分节标记)
- `run_multi_turn_evals(orchestrator, client, cases=None) -> dict`(签名镜像 run_quality_evals;cases 返回 `question=turn2.question`、`answer_preview=turn2 answer[:200]`、`judge` 原始数据;**不做** passed 派生——main 做)
- judge 调用:`judge_answer(client, question=build_transcript(...), criteria=turn2.criteria, answer=turn2_answer)`(导入自 eval_quality)

**Steps(TDD):** 测试先行——①用例形状(每 case turn1.question/turn2.question/turn2.criteria 非空)②核心契约:fake orchestrator 记录 kwargs,断言 **turn2 收到含 turn1 user/assistant 对的 history**、turn1 history=None ③build_transcript 分节标记(两轮问/答都在 + "第一轮"/"第二轮"分节)④runner summary 结构(answer_preview 200 截断/judge 原始数据)⑤ConversationHistory 以 max_chars=20000 构造(fake 断言 kwargs 或实现核对)→ RED → 实现 → GREEN → 全量 → 提交 `feat: multi-turn eval runner (context continuity contract)`。

### Task 2: kind 全链路 + 存量测试同步

**Files:** Modify `eval_store.py`(default_thresholds)、`eval_report.py`(cmd_gate 两处 + 动态绿牌)、`web.py`(_EVAL_ID_RE)、`frontend/src/api/types.ts`、`.github/workflows/eval.yml`、`.env.example`;Test `tests/test_eval_store.py`、`tests/test_eval_report.py`、`tests/test_web.py`、`tests/test_eval_multi.py`(放行用例放 web)

**Interfaces:** `default_thresholds()` 返回三类;`cmd_gate` kinds 三类 + 绿牌文案动态;`_EVAL_ID_RE` 三前缀;`EvalRecord.kind` 三联合

**Steps(TDD):** 测试先行——①default_thresholds 三类(env 覆盖)②gate 缺 multi_turn 红三类、三类齐全+达标绿(seed 三类)③`test_gate_green`/`test_gate_finds_old_route...` 同步 seed 三类 + `_seed` thresholds 补 multi_turn ④web:multi_turn 前缀 200 放行 + 老 404 仍 404 → RED → 实现 → GREEN(全量 pytest + tsc + build 双绿)→ 提交 `feat: multi_turn kind across store/gate/web/frontend/workflow`。

### Task 3: main + 真实跑 + 文档 + 合并

**Files:** Modify `eval_multi.py`(main,镜像 eval_quality 装配 + passed 派生 + save_eval)、`README.md`、`docs/learning-map.md`、spec 状态;Test `tests/test_eval_multi.py`(main monkeypatch 落盘)

**Steps(TDD):** main 测试先行(monkeypatch run_multi_turn_evals + load_config + build_client,断言落盘 kind=multi_turn + passed 派生)→ RED → 实现(含 `python -m agent_radar.eval_multi` 入口)→ GREEN → **真实跑一次**(`python -m agent_radar.eval_multi`,约 9 次 agent 调用)看真实承接通过率 → learning-map 24 行 + badge(实跑数)+ spec Implemented → 全量三重 → 提交 → 合并 → 终审(派 agent)→ 处置 → 推送。