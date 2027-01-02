# A2A 流式 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** AgentRadar 的 A2A 服务端逐块流式推送 + 客户端流式消费,回环与 demo 实测验证;顺手清 25 轮两笔挂账。

**Architecture:** 线程桥(同步生成器→asyncio.Queue→async 侧)驱动流式 executor——delta 逐块 add_artifact(稳定 artifact_id:首块 append=None、后续 True、末块 last_chunk=True);客户端仅 streaming=True 一改(BaseClient 原生协商);批式路径零改动。

**Spec:** `docs/superpowers/specs/2027-01-02-a2a-streaming-design.md`(修订版:复核实测的 5 处协议语义已折入)

## Global Constraints

- 分支 `feat/a2a-streaming`;每 Task 一提交;门禁 `pytest > file; EXIT=$?; [ $EXIT -eq 0 ] && git ...`
- spec 逐字:稳定 artifact_id + 显式 append 序列(首 None/后续 True/末 last_chunk=True);`send_message`(非 send_message_streaming);extract_answer 补 artifact_update 分支;new_text_message(非 Part);断连不断损失(明确不做)
- 批式路径(answer_fn/build_a2a_app 现有签名)零改动——2 处现有调用方(web.py:69/__main__.py:50/demo.py:70)按位置传参,不动
- 代码注释英文;SDK 语义一切以实测为准(不信文档)

## Review Focus

1. **首块协议正确性**——稳定 id + append=None 首块 → 回环中客户端真实收到多个分块(中间块 ≥ 2)→ Task 3 回环测试
2. **提取器对 artifact_update 块返回真实文本**(非空串)→ Task 2 单测:构造 StreamResponse(artifact_update=...) → 提取非空
3. **桥的事件序完整**——同步生成器 N 个事件在 async 侧按序全部到达 → Task 1 单测
4. **批式零回归**——现有 22c 批式契约测试(回环/executor FAILED)全绿不动 → Task 1 全量
5. **客户端流式累积 == 完整答案**→ Task 3 回环(流式客户端 + 流式服务端,拼接与批式全文一致)

---

### Task 1: 流式桥 + 流式 executor(TDD)

**Files:** Create `agent_radar/a2a/streaming.py`;Modify `agent_radar/a2a/server.py`;Test `tests/a2a/test_streaming.py`、`tests/a2a/test_server.py`

**Interfaces:**
- `streaming.py`:`bridge_sync_stream(sync_gen) -> AsyncGenerator`——线程(call_soon_threadsafe→Queue;("item", x)/("error", e)/("done", None) 哨兵;daemon=True)
- `server.py`:`RadarAgentExecutor(answer_fn=None, answer_stream_fn=None)`——流式注入优先;execute:流式路径(WORKING → bridge 逐事件:delta→add_artifact(artifact_id=稳定 id,append 序列);tool→状态消息;done→last_chunk + complete;error→failed)/批式路径原样(to_thread)
- `build_a2a_app(answer_fn=None, base_url="http://demo", answer_stream_fn=None)`——流式时卡片 streaming=True

**Steps:** 测试先行:①桥事件序完整保持(同步生成器 1..5 在 async 侧按序)②同步生成器抛错→async 侧 re-raise ③executor 流式:fake answer_stream_fn(route/delta×3/done)→ 队列含多个 artifact 追加块 + COMPLETED 终态 ④error 事件→failed 终态 ⑤批式既有契约(FAILED 不悬死/心跳)全绿 → RED → 实现 → GREEN → 全量(批式测试零改动)→ 提交 `feat: A2A streaming bridge + streaming executor`

### Task 2: 客户端流式 + 提取器 artifact_update 分支(TDD)

**Files:** Modify `agent_radar/cli.py`(_a2a_ask)、`agent_radar/a2a/server.py`(extract_answer);Test `tests/a2a/test_server.py`、`tests/test_cli.py`

**Interfaces:** `_a2a_ask` 只改 ClientConfig(streaming=True);extract_answer + artifact_update 分支(`chunk.artifact_update.artifact.parts[*].text` 块内拼接)

**Steps:** 测试先行:①extract_answer 对 StreamResponse(artifact_update=Artifact(parts=[text])) 返回真实文本(非空)②流式块的形态拼接(两个 artifact_update 块拼接完整)③既有形态(task/message)提取零回归 → RED → 实现 → GREEN → 全量 → 提交 `feat: streaming client + artifact_update extraction`

### Task 3: 回环流式 + demo 流式 + 真实跑

**Files:** Modify `agent_radar/a2a/demo.py`(ask_over_a2a streaming);Test `tests/a2a/test_loopback.py`(流式用例)

**Steps:** 测试先行:流式回环(build_a2a_app(answer_stream_fn=fake_run_stream) + ClientConfig(streaming=True) 客户端)→ **中间块 ≥ 2**(非一次性)+ 累积文本 == 完整答案 → RED → demo 切流式(streaming=True + 块计数)→ GREEN → **真实跑**(`python -m agent_radar.a2a.demo`,看逐块到达与全文一致)→ 提交 `feat: streaming loopback + demo validation`

### Task 4: 挂账两笔 + 文档 + 合并

**Files:** Modify `store/sessions.py`(list_sessions WHERE title != '')、`tests/store/test_sessions.py`(空行过滤断言 + updated_at 时间源打桩严格递增)、README、learning-map、spec 状态

**Steps:** 测试先行:①list_sessions 过滤无标题行(建空行会话 + 有标题会话 → 列表只有后者;**同步改 create/list 测试**——2 空会话断言改为各 1)②updated_at 严格递增(打桩 time.strftime 两次取值,断言追加后更新)→ RED → 实现 → GREEN → learning-map 26 行(实跑数)+ badge + spec Implemented → 全量三重 → 提交 → 合并 → 终审 → 处置 → 推送。