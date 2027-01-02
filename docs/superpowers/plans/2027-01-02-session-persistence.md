# 会话持久化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** web 会话落盘 SQLite(服务端权威历史 + 压缩视图 + 前端抽屉),刷新/换设备凭 id 续聊。

**Architecture:** 两表 schema + store/sessions.py;web 三端点 + /chat 重接线(sid 自愈、done/error 双通道入史回传);前端 sid 进 reducer、抽屉局部、useHistory 删除。

**Spec:** `docs/superpowers/specs/2027-01-02-session-persistence-design.md`(修订版:复核 8 差距已折入)

## Global Constraints

- 分支 `feat/session-persistence`;每 Task 一提交;门禁 `pytest > file; EXIT=$?; [ $EXIT -eq 0 ] && git ...`
- 前端每 Task 双绿:`npx tsc --noEmit` + `npm run build`(vitest 全绿)
- spec 逐字:失败三通道矩阵/陈旧 sid 自愈(POST 层正则校验,不合法视为空)/summarizer 复用 cli 的 _build_summarizer/sid 进 ChatState/抽屉挂 ChatPage 局部/「清空」→「新会话」/旧键 agent-radar:history 首挂清理/load_messages 全量
- uuid4().hex 会话 id(32 位小写 hex);`_SESSION_ID_RE = ^[0-9a-f]{32}$`;GET/DELETE 端点不匹配 404
- 测试波及:`test_chat_passes_history_to_orchestrator` 删、`test_chat_without_history_defaults_to_empty` 改匿名断言
- 代码注释英文;spec §4 签名逐字

## Review Focus

1. **首轮失败会话不分裂**——error 事件(事件型 + 异常型)都带 sid 且入史 → Task 2 双通道测试
2. **陈旧 sid 自愈**——不存在/非法格式 → 透明新建回传新 id → Task 2 测试
3. **服务端压缩真发生**——长历史 + 注入 summarizer → 编排器视图带摘要(非机械截断)→ Task 2 测试
4. **次轮编排器收到库载历史**(核心契约服务端版)→ Task 2 测试
5. **删当前会话 → 本地三清**(sid/消息/localStorage)→ Task 3 reducer 测试 + 浏览器验证

---

### Task 1: 会话存储(TDD)

**Files:** Modify `agent_radar/store/db.py`(+2 表);Create `agent_radar/store/sessions.py`;Test `tests/store/test_sessions.py`

**Interfaces(spec §4 逐字):** create_session/list_sessions(limit=50)/get_session/load_messages(时间序全量)/append_pair(首条 title=user 前 40 字 + updated_at 推进)/delete_session(先消息后会话显式级联)

**Steps:** 测试先行(tmp db fixture 沿用 tests/store 惯例):create→list 新→旧;append 首条 title 生成 + updated_at 推进;load 顺序 user→assistant;delete 级联(消息同亡);get 不存在 None → RED → 实现 → GREEN → 全量 → 提交 `feat: session store (SQLite, cascade delete)`

### Task 2: API 三端点 + /chat 重接线(TDD)

**Files:** Modify `agent_radar/web.py`;Test `tests/test_web.py`

**Interfaces:**
- `ChatIn {message: str, session_id: str = ""}`(history 移除)
- `build_app(..., session_conn=None, session_summarizer=None)`——None 全匿名(无历史无会话)
- `GET /api/sessions` 列表 / `GET /api/sessions/{sid}`({session, messages}) / `DELETE /api/sessions/{sid}`——sid 正则不匹配 404
- /chat 会话流:校验+自愈(非法/不存在→新建)→ 库载历史 → ConversationHistory(默认预算+summarizer)→ run_stream(history=view)→ SSE 累积 delta;done/error 双通道 append_pair + 事件盖 sid 戳;except 异常型同样入史 + error 事件带 sid;断连不入史
- sid 盖戳方式:yield 前 `ev = {**ev, "session_id": sid}`(不改原字典)

**Steps:** 测试先行:三端点往返 + 404(正则/不存在)/首轮空 sid→done 带 id + 库里有对/次轮带 id→**fake orchestrator 收到库载历史**(核心契约)/error 双通道(事件型/异常型)都带 sid 且入史/陈旧 sid 自愈→新 id/长历史 + fake summarizer→视图含摘要(非机械)/匿名模式(无 session_conn)→编排器收到 None 历史 + 无 sid → RED → 实现 → GREEN(含测试波及同步)→ 全量 → 提交 `feat: server-authoritative sessions (API + /chat rewiring)`

### Task 3: 前端状态 + 抽屉(TDD reducer)

**Files:** Modify `frontend/src/hooks/chatReducer.ts`(ChatState.sessionId + load_messages + reset 清 sid)、`useChat.ts`(简化:send {message, session_id};done/error 存 sid;loadMessages/newSession/deleteSession)、`ChatPage.tsx`(会话按钮+抽屉+当前标识);Delete `frontend/src/hooks/useHistory.ts` + 其测试;Test `chatReducer.test.ts`

**Interfaces:**
- ChatState: `{messages, streaming, sessionId: string}`
- actions:+ `{type:"load_messages", messages: ChatMessage[], sessionId: string}` / reset 清 sid
- useChat: `{sessionId, messages, streaming, send(text), loadMessages(id), newSession(), deleteSession(id)}`
- ChatPage:消息列表上方「会话」按钮开抽屉;localStorage 键 `agent-radar:last-session`;首挂恢复上次会话 + 清旧键

**Steps:** reducer 测试先行(load_messages 整列表替换 + sid 设置/reset 清 sid)→ RED → 实现 reducer + useChat + ChatPage 抽屉 + 删 useHistory → vitest GREEN + tsc + build 双绿 → 提交 `feat: frontend session drawer + server-side history`

### Task 4: 浏览器全流程验证 + 文档 + 合并

**Files:** README/learning-map/spec 状态

**Steps:** 起服务(真实 config)→ 浏览器全流程:两轮对话(次轮承接首轮)→ 抽屉列表 → 新会话 → 切回旧会话(历史恢复)→ 删会话 → 截图存档 `frontend/docs/screenshots/` → learning-map 25 行(实跑测试数)+ badge + spec Implemented → 全量三重 → 提交 → 合并 → 终审 → 处置 → 推送。