# 前端翻新(React 重写)Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** React+TS+Tailwind 三页前端(聊天/Traces/Eval),暗色金融终端视觉,单进程部署形态不变;后端仅增 4 个 JSON 薄端点。

**Architecture:** `frontend/` 子目录(Vite dev proxy → FastAPI;prod build → StaticFiles);旧 INDEX_HTML 与 HTML 端点在最后接线任务移除(分支内全程可用);前端纯 hooks + typed API client;eval 对比前端做。

**Tech Stack:** React 18 + TypeScript + Vite 5 + Tailwind 3 + react-router 6 + vitest;后端零新依赖。

**Spec:** `docs/superpowers/specs/2026-12-30-frontend-rewrite-design.md`

## Global Constraints

- 视觉:token 全部走 `src/styles/tokens.css` 变量 + Tailwind 映射(§3 的 12 个变量逐字),**禁止裸色值散落**;数据区等宽(JetBrains Mono),行文 Noto Sans SC;npm 自托管字体
- 分支 `feat/frontend-rewrite`(master 切出);每 Task 一提交,格式 `<type>: <description>`
- 后端 SSE/`ChatIn.history`/`/brief` 协议不动;`run_evals` 等纯逻辑不动
- trace_id 正则 `^[0-9a-f]{8}-\d{14}$`;eval id 正则 `^(route|quality)-[0-9a-f]{8}-\d{14}$`(404 防注入)
- 每个前端 Task 完成时 `npm run build`(含 tsc)必须零错误才算完
- 历史 localStorage 键 `agent-radar:history`,发最近 10 条
- 代码注释英文;测试命令 `npm test`(vitest run)

## Review Focus

1. **SSE 解析跨 chunk 截断** — 事件块可能被网络分片切断(useChat 的 reader 按行缓冲)→ Task 3 vitest:把一个事件块拆成两个 chunk 喂解析器
2. **旧前端用户(无 history 字段)POST /chat** → 已有 pytest 兜着(ChatIn default)→ Task 1 回归
3. **SPA 刷新深链(/evals 直开)404** → Task 6:SPA fallback 到 index.html 的 pytest
4. **eval 对比 question 变化错配** → 前端 alignEvals 按 question 文本键(非索引),vitest 钉住 added/removed
5. **token 泄漏(裸色值混入组件)** → Task 6 终验:`grep -rE "#[0-9a-fA-F]{6}" src/` 只允许命中 tokens.css(注释/无内容处除外)

---

### Task 1: 后端 4 个 JSON 端点(TDD)

**Files:** Modify `agent_radar/web.py`;Test `tests/test_web.py`

**Interfaces:**
- Produces:`GET /api/traces -> list[{trace_id,name,summary,started_at}]`;`GET /api/traces/{id} -> trace dict|404`;`GET /api/evals -> list[{id,kind,timestamp,accuracy}]`;`GET /api/evals/{id} -> record|404`;`build_app(orchestrator, brief_fn, trace_dir="traces", eval_results_dir="eval_results")` 新增第 4 参数
- 旧 `/traces` HTML 端点**暂不删**(Task 6 一并)

**Steps(TDD)**:切分支 → 测试(四端点 happy path + 两类 404:非法 id 正则、文件不存在;trace/eval 目录均注入 tmp)→ RED → 实现(闭包持两目录;正则校验;`load_trace/load_eval/list_traces/list_evals` 包装)→ GREEN → 全量 → `git commit -m "feat: JSON API endpoints for traces and evals"`

### Task 2: 前端脚手架 + tokens + API client(vitest)

**Files:** Create `frontend/`(package.json、vite.config.ts、tsconfig.json、tailwind.config.ts、postcss、index.html、src/main.tsx、src/App.tsx、styles/tokens.css、api/types.ts、api/client.ts、api/sse.ts、test/setup);.gitignore 增补

**Interfaces:**
- `api/types.ts`:`TraceEvent {ts,event,span_id,parent_id,name,data}`,`Trace`,`EvalRecord`,`EvalCase`
- `api/sse.ts`:`parseSSEStream(reader: ReadableStreamDefaultReader) -> AsyncGenerator<AgentEvent>`(按 `\n\n` 分块、行过滤 `data:`、`[DONE]` 终止)
- `api/client.ts`:`getTraces/getTrace/getEvals/getEval/postChat(body)/postBrief`(fetch 包装,返回类型化)
- `alignEvals(a, b) -> {regressions, improvements, added, removed}`(question 键)
- vitest:sse 跨 chunk 截断、alignEvals、client mock(fetch 全局 stub)

**Steps:** `npm create` 手工脚手架(react/react-dom/react-router-dom/tailwind/vite/vitest/@types、@fontsource-variable 两个字体)→ tokens.css + Tailwind 映射 → types/sse/client/align → `npm test` RED→GREEN → `npm run build` 零错误 → 提交 `feat: frontend scaffold, tokens, typed API client`

### Task 3: 聊天页

**Files:** Create `src/pages/ChatPage.tsx`、`src/hooks/useChat.ts`、`src/components/ChatBubble.tsx`、`RouteBadge.tsx`、`ToolLine.tsx`、`src/hooks/useHistory.ts`(localStorage);Modify `App.tsx`(路由 `/`)

**Interfaces:** `useChat()` → `{messages, sending, send(text), historyRef}`;SSE 事件流 state machine:route→badge,delta→append,tool→行,done→trace 链接+入史,error→配对+红字;fetch 失败回滚 user;`useHistory` load/save/append/cap(10)/clear

**Steps(TDD)**:vitest 先测 useChat reducer 纯函数(事件序列→消息列表;error 配对;回滚)→ RED → 实现 reducer + 页面/组件 → GREEN → build → 提交 `feat: chat page with streaming, badges, history`

### Task 4: Traces 页(列表+事件树)

**Files:** Create `src/pages/TracesPage.tsx`、`TraceDetailPage.tsx`、`src/components/EventTree.tsx`;App 路由 `/traces`

**Interfaces:** 列表行点击展开详情(同页 state,非独立路由);`EventTree` 算 span 深度(parent 链),每行 name·event·关键 data,tool.result 可折叠展开 preview

**Steps:** vitest 测深度计算纯函数(`spanDepth(events, span_id)` 纯函数单测:根=0、链深=3)→ RED → 实现 → build → 提交 `feat: traces list and event tree page`

### Task 5: Eval 报告页

**Files:** Create `src/pages/EvalPage.tsx`、`src/components/EvalCaseTable.tsx`、`EvalDiffView.tsx`;App 路由 `/evals`

**Interfaces:** 列表(kind 徽章/accuracy/时间)→ 点击展开 case 表(PASS/FAIL 徽章 + judge 明细);顶部"对比最近两次"(kind 同组)→ EvalDiffView(回归红/改善绿/增删)

**Steps:** vitest:EvalDiffView 渲染数据(alignEvals 已在 T2 钉)→ 实现三组件 → build → 提交 `feat: eval report page with case detail and diff`

### Task 6: 生产接线 + Docker/CI + 文档 + 验收

**Files:** Modify `agent_radar/web.py`(删 INDEX_HTML/旧 HTML 端点,挂 StaticFiles+SPA fallback)、`Dockerfile`、`.github/workflows/ci.yml`、`.gitignore`、README、learning-map、spec 状态;Test `tests/test_web.py`(更新)

**Steps(TDD):** 先写 SPA fallback pytest(深链 `/evals` 直开 → 200 且是 index.html;`/api/*` 不受 fallback 影响;旧 `/traces` HTML 端点测试删除)→ RED → 实现(StaticFiles mount `dist`,`StaticFiles(html=True)` + catch-all 404 → index.html;dist 不存在时的 dev 提示)→ GREEN 全量 → `npm run build` 产物在位 → Dockerfile 两阶段(node build → dist COPY)+ CI frontend job → Playwright 三页截图存档(`frontend/docs/screenshots/`,gitignore 或提交均可)→ 全量 pytest + `npm test` + `npm run build` → 提交 `feat: production wiring, docker, ci (round 22b)` → 合并 master

**验收判定**:三页截图 + 208 pytest + vitest 全绿 + build 零错;README Web 段更新(三页截图/链接);learning-map 22b 行。