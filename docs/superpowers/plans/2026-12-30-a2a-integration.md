# A2A 双向集成 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** AgentRadar 成为标准 A2A agent(AgentCard + 端点)+ 可咨询外部 A2A agent(ask_agent 工具)+ 协议级回环演示。

**Architecture:** 官方 `a2a-sdk` 1.x;服务端 `DefaultRequestHandler + RadarAgentExecutor(orchestrator)` → Starlette ASGI(挂 FastAPI `/a2a` 或独立 8001);客户端 `create_client` → `send_message`;ask_agent 工具内 `asyncio.run` 桥接 async。

**Tech Stack:** a2a-sdk(项目首个非标准库依赖,Pin 版本);Python 3.11+;pytest;FastAPI TestClient。

**Spec:** `docs/superpowers/specs/2026-12-30-a2a-integration-design.md`

## Global Constraints

- 分支 `feat/a2a`;每 Task 一提交;格式 `<type>: <description>`
- SDK API(侦察自官方 samples,tutorial + helloworld 源码,逐字):
  - Card:`AgentCard(name, description, version, default_input_modes=['text/plain'], default_output_modes=['text/plain'], capabilities=AgentCapabilities(streaming=False), supported_interfaces=[AgentInterface(protocol_binding='JSONRPC', url=...)], skills=[AgentSkill(id, name, description, tags, examples)])`(全在 `a2a.types`)
  - 服务端:`DefaultRequestHandler(agent_executor, task_store=InMemoryTaskStore(), agent_card)` + `create_agent_card_routes(card)` + `create_jsonrpc_routes(handler, '/')`(`a2a.server.request_handlers`/`a2a.server.routes`/`a2a.server.tasks`)
  - Executor:继承 `AgentExecutor`(`a2a.server.agent_execution`),`async execute(context: RequestContext, event_queue: EventQueue)`;helpers(`a2a.helpers`):`get_message_text(context.message)`、`new_task_from_user_message`、`TaskUpdater(event_queue, task_id, context_id)`、`update_status(TaskState.TASK_STATE_WORKING/COMPLETED, message=new_text_message(...))`、`add_artifact(parts=[new_text_part(text=..., media_type='text/plain')])`;`cancel` 抛 `NotImplementedError`
  - 客户端:`A2ACardResolver(httpx_client=AsyncClient(), base_url)` → `get_agent_card()`;`create_client(agent=card, client_config=ClientConfig(streaming=False))`(`a2a.client`);`client.send_message(SendMessageRequest(message=new_text_message(text, role=Role.ROLE_USER)))` → async 迭代 chunks;`await client.close()`
- ask_agent 进 `EXPERT_TOOLS["learning"|"general"]`(6→7 名);`_TOOL_HINTS` 加行;一致性测试自动守护
- executor 内同步调 orchestrator(async 直调,单用户阻塞可接受——spec §5)
- ask_agent 工具内 `asyncio.run(...)` 桥接(每次调用新事件循环;工具调用频率低,可接受)
- 代码注释英文;SDK 靠 pydantic 类型,不猜字段——编译期报错为准

## Review Focus

1. **A2A 卡片技能与专家维度漂移**(加第 6 维专家忘了加 skill)→ Task 2 测试:`build_agent_card` 的 skills id 集合 == DIMENSIONS
2. **executor 吞异常致 EventQueue 悬死**(orchestrator.run 抛 → 无 COMPLETED → 客户端永远等)→ Task 2 测试:executor 内 try/except,异常转 FAILED 状态消息
3. **ask_agent 客户端泄漏**(asyncio.run 每次建循环,httpx client 未关)→ Task 4:一个 ask 一次 `async with` 全闭环,测内存对象不累积(简化:实现全路径 finally close)
4. **挂载路径下 card 路由冲突**(`/a2a` 子应用 vs 主 app catch-all SPA)→ Task 3 测试:`/a2a/.well-known` 可达且主 SPA 不受影响
5. **回环 chunk 文本提取**(响应可能是 Task(artifact)或 Message,形态不定)→ Task 3 写 `extract_answer(chunk)` 提取器 + 测试,不猜形态

---

### Task 1: 依赖安装 + SDK 冒烟

**Files:** `requirements.txt`(pin)

**Steps:** `pip install a2a-sdk` → 记录解析版本 → requirements pin(`a2a-sdk==<ver>`)→ import 冒烟(`python -c "from a2a.types import AgentCard"`)→ 提交 `chore: add a2a-sdk dependency`。

### Task 2: AgentCard + Executor + build_a2a_app(TDD)

**Files:** Create `agent_radar/a2a/__init__.py`、`agent_radar/a2a/server.py`;Test `tests/a2a/test_server.py`

**Interfaces:**
- Produces:
  - `build_agent_card(base_url: str) -> AgentCard`(skills = 5 维,中文 name/description 映射 EXPERT_PROMPTS 维度)
  - `RadarAgentExecutor(AgentExecutor)`(构造注入 `answer_fn: Callable[[str], str]`——同步函数,避免依赖 orchestrator 具体类型;execute 内 `answer_fn(query)` 包 try/except → FAILED)
  - `build_a2a_app(answer_fn, base_url) -> Starlette`(DefaultRequestHandler + card routes + jsonrpc routes)
  - `extract_answer(chunk) -> str`(Task artifact / Message 文本两形态提取器)

**Steps:** 测试先行:card↔DIMENSIONS 一致性(skill ids == 五维)→ RED(`ModuleNotFoundError`)→ 实现 → executor 单测(fake answer_fn 正常/抛异常 → COMPLETED/FAILED 两路)→ `extract_answer` 单测(构造 Task-with-artifact 与纯 Message 两种 chunk 形态)→ GREEN → 全量 → 提交 `feat: A2A server (card, executor, app)`。

### Task 3: 独立模式 + web 挂载 + 协议回环(TDD)

**Files:** Create `agent_radar/a2a/__main__.py`(独立端口);Modify `agent_radar/web.py`(mount `/a2a`);Test `tests/a2a/test_loopback.py`、`tests/test_web.py`

**Interfaces:**
- `python -m agent_radar.a2a_server` → 端口 8001(`AGENT_RADAR_A2A_PORT` env),base_url 自举
- `web.build_app(..., a2a_base_url: str | None = None)`——非 None 时 mount `/a2a`;主 app catch-all 与 card 路由共存
- 回环测试:a2a-sdk `A2ACardResolver + create_client + send_message`(httpx ASGI transport,不真起端口)→ `build_a2a_app(fake answer_fn)` → 断言应答文本过完整协议回到客户端;再断言 `/a2a/.well-known` 路径下 card 可达 + 主 SPA `/evals` 不受影响

**Steps:** 回环测试先行 RED → 实现(mount 用 Starlette sub-app `app.mount("/a2a", a2a_asgi)`;`create_jsonrpc_routes(handler, '/')` 相对路径语义在子应用内成立)→ GREEN → web 集成测试 → 全量 → 提交 `feat: A2A mount + standalone mode + protocol loopback`。

### Task 4: ask_agent 工具 + 子集 + 接线(TDD)

**Files:** Create `agent_radar/agent/tools/ask_agent.py`;Modify `agent_radar/agent/experts.py`(EXPERT_TOOLS learning/general + _TOOL_HINTS)、`agent_radar/cli.py`(build_registry 注入 a2a_client);Test `tests/agent/tools/test_ask_agent_tool.py`、`tests/test_cli.py`

**Interfaces:**
- SPEC:`ask_agent(question: str, agent_url: str)`——`agent_url` 无默认(模型显式传;默认站内地址由 cli 接线层注入闭包捕获 env `AGENT_RADAR_A2A_URL`)
- `make_tool(ask_fn: Callable[[str, str], str])`——同步注入;cli 侧 `ask_fn = lambda q, url: asyncio.run(_a2a_ask(q, url))` 包装 httpx client + resolver + create_client + send_message + extract_answer,finally close
- 无 env URL → 不注册工具(cli 优雅降级,同 searcher 模式)

**Steps:** 工具单测先行(fake ask_fn 正常/异常/空答)→ RED → 实现 → cli 接线测试(build_registry 带 ask_fn 注册、不带则不注册)→ experts 子集更新(既有一致性测试自动护住)→ GREEN 全量 → 提交 `feat: ask_agent tool (A2A client) + expert wiring`。

### Task 5: 回环演示 + Docker/CI/docs + 合并

**Files:** Create `agent_radar/a2a_demo.py`;Modify README、learning-map(22c 行)、spec 状态;Test `tests/a2a/test_demo.py`

**Steps:** `a2a_demo.py`:`python -m agent_radar.a2a_demo "问题"`——真实 main 流程(config/conn/client/registry)→ 进程内 httpx ASGI 打自家 `/a2a` 挂载(或起 8001 后真实 TCP 回环——ASGI 直连即可)→ 打印往返;demo 测试用 fake answer_fn 走同一路径 → README(双协议段:A2A 端点/ask_agent/演示命令)+ learning-map 22c 行(测试数实跑)+ spec Implemented → 全量三重(pytest + npm + build)→ 提交 → 合并 master → 终审 → 推送。