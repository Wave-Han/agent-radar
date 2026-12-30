# 前端翻新(React 重写)设计文档

- 日期: 2026-12-30
- 状态: Implemented
- 关联: learning-map 第 22b 轮;消费第 19 轮 trace、第 20 轮 eval_store、第 21 轮 history 数据

## 1. 背景

数据层全齐(trace/eval/history/路由事件),但 Web UI 还是第 7 轮时代的内嵌字符串单页——所有积累都看不见。本轮以 React 重写前端,把三个数据资产变成三个页面,并让产品获得"终端感"的视觉身份。

## 2. 目标

- 三页:**聊天**(流式+路由徽章+工具轨迹)、**Traces**(列表+事件树详情)、**Eval 报告**(历史+case 级明细+两版对比)
- 暗色金融终端视觉身份(设计 token 化)
- 部署形态不变:单镜像单进程(FastAPI serve 前端构建产物)
- 会话历史 localStorage 持久化(刷新不丢)

## 3. 视觉系统(暗色金融终端)

**设计 token(CSS custom properties + Tailwind theme 映射,不许裸色值散落)**:

```css
:root {
  --bg: #0b0f14;          /* 应用底色 */
  --surface: #11161d;     /* 卡面 */
  --surface-2: #171e26;   /* 悬浮/hover 面 */
  --border: #232c36;
  --text: #d6dee8;        --text-dim: #8b98a5;
  --accent: #4fd18b;      /* 终端绿:涨/PASS/链接 */
  --down: #f2555a;        /* 红:跌/FAIL/错误 */
  --info: #62b0f0;        /* 蓝:路由/中性数据 */
  --warn: #f0b429;
  --mono: "JetBrains Mono", ui-monospace, monospace;   /* 数据区 */
  --sans: "Noto Sans SC", system-ui, sans-serif;       /* 行文区 */
}
```

**规则**:数据区(事件树/eval 表/日志行)全部等宽字体;语义色只做状态(涨跌/PASS-FAIL),不做装饰;hover/focus 态必须设计(surface-2 提升 + accent 下划线);层级靠字号与亮度,不靠多色。中文排版 `Noto Sans SC`(Google Fonts 或 npm 包自托管,不依赖外链运行时)。

## 4. 架构与构建

```
frontend/                    # Vite + React 18 + TypeScript + Tailwind
  src/api/client.ts          # 类型化 API 客户端(fetch 封装)
  src/api/types.ts           # TraceEvent/Trace/EvalRecord 等接口定义
  src/hooks/useChat.ts       # SSE 流处理(state machine: route→delta→tool→done/error)
  src/pages/ChatPage.tsx      # 聊天(默认路由)
  src/pages/TracesPage.tsx    # trace 列表
  src/pages/TraceDetailPage.tsx # 事件树(span 父子缩进渲染)
  src/pages/EvalPage.tsx     # eval 历史 + 对比
  src/components/             # RouteBadge / ChatBubble / EventTree / EvalCaseTable...
  src/styles/tokens.css      # 设计 token
vite.config.ts               # dev proxy: /api、/chat、/brief → 127.0.0.1:8000
```

- **开发态**:`npm run dev`(Vite 5173)+ `python -m agent_radar.web`(8000),proxy 转发
- **生产态**:`npm run build` → `frontend/dist/` → FastAPI `StaticFiles` 挂在 `/`(SPA fallback 到 index.html)
- **web.py 改造**:`INDEX_HTML` 字符串与旧 HTML 端点(`/traces`、`/traces/{id}`)移除,新增 4 个 JSON API + StaticFiles 挂载;`ChatIn.history`、SSE、`/brief` 协议不动
- **Dockerfile**:两阶段(node:20 构建前端 → python 运行态拷 dist);CI 加 frontend job(install→build,红即红)
- `.gitignore` += `frontend/node_modules/`、`frontend/dist/`

## 5. 后端新增 JSON 端点(薄包装,TDD)

| 端点 | 响应 | 复用 |
|---|---|---|
| `GET /api/traces` | `[{trace_id, name, summary, started_at}]`(最近 50) | `list_traces` |
| `GET /api/traces/{id}` | 完整 trace 对象(events 数组含 span/parent) | `load_trace`;id 正则校验(沿用第 19 轮防注入) |
| `GET /api/evals` | `[{id, kind, timestamp, accuracy}]` | `list_evals` |
| `GET /api/evals/{id}` | 完整 eval 记录(cases 含 passed) | `load_eval`;id 正则 `^(route\|quality)-[0-9a-f]{8}-\d{14}$`(分组防 alternation 优先级坑) |

## 6. 前端行为要点

- **聊天**:POST `/chat` 读 SSE 流——route 事件→徽章(中文维度名);delta→逐字追加;tool→工具行(名称+等待态);done→trace 链接 + 计入 history;error→红字 + history 配对(沿用 22a 语义);fetch 失败回滚 user 消息;history 发送最近 10 条,localStorage 持久(键 `agent-radar:history`)
- **事件树**:span 深度 = parent 链长度;每行 `name · event · 关键 data`;tool.result 行展开显示 preview(折叠态 200 字)
- **Eval 报告页**:列表(id/kind/accuracy/时间);点击→case 表(每题 PASS/FAIL+judge 明细);顶部"对比最近两次"按钮→逐 case 对齐视图(回归红标/改善绿标,复用 diff 语义在前端重渲染或后端加 `/api/evals/diff`——**前端做对齐**,case 键=question,不新增后端端点)
- **路由**:`react-router` 三页(/、/traces、/evals;trace 详情为 /traces 下的列表-详情切换,不用单独路由)

## 7. 我拍板的调用(可推翻)

- TypeScript(非 JS):Java 背景的类型亲和 + 重构安全
- 状态管理:纯 hooks + context(不引 Redux/Zustand——YAGNI)
- 测试:后端端点 pytest(TDD);前端 vitest 只测纯逻辑(api 客户端/SSE 解析/history 对齐);视觉验收用 Playwright 浏览器截图(evidence);不上 component 快照测试(YAGNI)
- 旧 `/traces` HTML 端点直接移除(React 替代);`/api/*` 是新权威
- 字体:`@fontsource-variable/jetbrains-mono` + `@fontsource-variable/noto-sans-sc` npm 自托管(运行时零外链)

## 8. 测试与验收

- pytest:web.py 新端点(TestClient;trace_dir/eval_results_dir 均可注入 tmp)— RED→GREEN
- vitest:`api/client.ts` 解析、`useChat` 的 SSE 事件序列(history 配对/回滚)、eval 对齐纯函数
- Playwright 截图:三页关键态(聊天流式中/trace 树展开/eval 对比),存档 evidence
- 人工验收:`npm run dev` + 后端联调

## 9. 范围

- ✅ 三页、4 个 JSON 端点、构建链(Vite/Docker/CI)、暗色 token 系统、localStorage 历史
- ❌ 多会话管理、用户认证、移动端专项、i18n、趋势图表、实时推送(WebSocket)