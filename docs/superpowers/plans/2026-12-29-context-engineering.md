# 多轮上下文工程 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** REPL 与 web 的多轮对话连续化:`ConversationHistory` 累积文本对 + 超预算压缩(保近期原文 + 早期摘要),orchestrator 零改动。

**Architecture:** 调用方(CLI REPL / web 前端)各自持有 history;`ConversationHistory` 封装累积与压缩策略(summarizer 注入式,失败机械降级);`orchestrator.run/run_stream` 已有的 `history` 参数直接消费。

**Tech Stack:** Python 3.11+ 标准库,**零新依赖**;pytest;FastAPI TestClient。

**Spec:** `docs/superpowers/specs/2026-12-29-context-engineering-design.md`

## Global Constraints

- 工作分支 `feat/context-engineering`(从 master 切出),每 Task 一提交,格式 `<type>: <description>`
- `ConversationHistory(max_pairs=8, keep_pairs=3, max_chars=6000, summarizer=None)`;触发条件:`pairs > max_pairs` **或** 累计字符 `> max_chars`
- history 只存 user/assistant 文本对;摘要消息 `{"role": "user", "content": "[历史摘要] ..."}` 前置
- summarizer:`Callable[[str], str]`;为 None 或抛异常 → 机械降级 `"[历史摘要] 此前对话过长已省略(共 N 轮...)"`,**绝不向上抛**
- web 前端发最近 10 条;`ChatIn.history` 默认空(旧前端兼容)
- 代码注释英文;`/multi` `/profile` 不动

## Review Focus

1. **压缩循环放大**:压缩本身产生超长摘要 → 下轮再触发 → 需防御(摘要截断 ≤300 字,摘要不计入 pair 预算)→ Task 1 测试:连续 3 次压缩后 stats 不失控
2. **summarizer 失败炸 REPL** → Task 1 测试:抛异常 → 机械降级不抛
3. **字符预算对超长单轮的回答**:一轮 user+assistant 已超 max_chars → 立即压缩保留该轮(keep_pairs ≥1 保证)→ Task 1 测试
4. **web 旧前端不传 history** → `ChatIn.history` 默认空,不报错 → Task 3 测试
5. **REPL 第二轮收到第一轮内容**(端到端连续性)→ Task 2 测试:fake orchestrator 记录收到的 history

---

### Task 1: `conversation.py`(ConversationHistory + 压缩)

**Files:**
- Create: `agent_radar/agent/conversation.py`
- Test: `tests/agent/test_conversation.py`

**Interfaces:**
- Produces:
  - `ConversationHistory(max_pairs: int = 8, keep_pairs: int = 3, max_chars: int = 6000, summarizer=None)`
  - `append_turn(user: str, assistant: str) -> None`
  - `messages() -> list[dict]` — `[摘要消息] + 保留的近期对`
  - `stats() -> dict` — `{"pairs", "chars", "compactions"}`
  - 机械降级文案:`[历史摘要] 此前对话过长已省略(共 {N} 轮,涉及:{首 60 字})`
  - 摘要截断 300 字;被丢弃对的拼接文本全量进 summarizer(其自行节流)

**Steps(TDD)**:切分支 → 写测试(累积 round-trip / pairs 超限压缩+摘要前置 / chars 超限 / summarizer 抛异常降级 / 连续三次压缩不失控 / stats)→ RED(`ModuleNotFoundError`)→ 实现 → GREEN → 全量 → 提交 `feat: ConversationHistory with budget compaction`。

实现要点:`_dropped: list[tuple[str, str]]` 累积被丢弃对;压缩时从 `pairs` 移出除 `keep_pairs` 外的对 → 并入 `_dropped` → 摘要覆盖**全部** `_dropped`(旧摘要重新生成,不叠加)→ `messages()` 拼装;`stats()["chars"]` = 当前视图字符量(摘要消息 + 保留对),非历史总量。

### Task 2: CLI REPL 接线

**Files:**
- Modify: `agent_radar/cli.py`(run_turn 签名 + REPL 循环 + summarizer 工厂)
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: Task 1 `ConversationHistory`
- Produces:
  - `run_turn(loop, user: str, history=None)` — `loop.run(user, history=history)`;history 传 `ConversationHistory.messages()` 的结果(list[dict])或 None
  - `_build_summarizer(config) -> Callable | None` — route 层模型 + 中文摘要 prompt(`ZhipuChatClient(key, model=config.route_model or config.model)`);失败返回 None(构造期不炸)
  - REPL:成功回答后 `history.append_turn(user, ans.content)`;`stats()["compactions"]` 增长时打印一行压缩提示

**Steps(TDD)**:写测试(`run_turn` 透传 history kwarg 给 fake loop;`_build_summarizer` 无 key → None)→ RED → 实现(`run_turn` 加 history 参数;REPL 循环接线;压缩提示用 stats 差量)→ GREEN → 全量 → 提交 `feat: REPL threads conversation history with compaction`。

摘要 prompt 常量 `_SUMMARIZE_PROMPT`("用不超过150字简体中文摘要以下对话的关键信息(用户背景、已给结论、待办事项),只输出摘要:\n")。

### Task 3: web /chat history 透传 + 前端累积

**Files:**
- Modify: `agent_radar/web.py`(ChatIn + /chat + INDEX_HTML JS)
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: orchestrator.run_stream 的 history 参数(既有)
- Produces: `ChatIn(message: str, history: list = [])`;`/chat` → `run_stream(chat_in.message, history=chat_in.history)`

**Steps(TDD)**:写测试(POST 带 history → fake orchestrator 收到 kwarg;不带 → history=[] 不报错)→ RED → 实现(ChatIn 字段 + 透传;INDEX_HTML JS:`let history=[]`,发送时 `history.slice(-10)`,done 后 push assistant 累积文本、send 时 push user)→ GREEN → 全量 → 提交 `feat: web chat threads history (client-held, last-10)`。

### Task 4(收尾):文档 + 合并

learning-map 第 21 轮行 + spec → Implemented + README(可选一句)→ 全量 → 提交 → `git checkout master && git merge --no-ff feat/context-engineering` → 终审 → 推送。