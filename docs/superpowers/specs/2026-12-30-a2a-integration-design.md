# A2A 双向集成(22c)设计文档

- 日期: 2026-12-30
- 状态: Implemented
- 关联: learning-map 第 22c 轮(22 系列收官);与 MCP 轮(2026-10-05)凑成"工具协议 + agent 协议"双协议叙事

## 1. 背景(生态调研结论)

A2A 在 2026-12 的真实状态:**150+ 支持组织、1.0 稳定规范(2026-03)、主要云平台落地、企业生产采用**(Linux Foundation 治理,2026-08 归入 Agentic AI Foundation);官方 `a2a-sdk`(PyPI,Starlette/ASGI 架构,可挂进 FastAPI),AgentCard 在 `.well-known/agent.json`。生态健康,不是炒作残留。

## 2. 目标

- **服务端**:AgentRadar 成为标准 A2A agent——AgentCard(5 维专家注册为 skills)+ A2A 端点(`message/send` → orchestrator 路由应答)——任何 A2A 客户端可发现并咨询
- **客户端**:AgentRadar 可咨询**外部** A2A agent——新增 `ask_agent` 工具(给定 agent URL,取 Card、发问题、回收答)
- **互操作演示**:协议级回环(自家 A2A 客户端 ↔ 自家 A2A 服务端)+ 一键演示命令

## 3. 方案(官方 a2a-sdk 双向)

备选与取舍:

| 方案 | 结论 |
|---|---|
| A. 官方 `a2a-sdk`(1.x):A2AStarletteApplication + AgentExecutor + SDK 客户端 | ✅ 采用——1.0 稳定协议的久经考验实现;ASGI 与 FastAPI 同根,可挂载共存 |
| B. 手写 JSON-RPC(messages/send 是 JSON-RPC 2.0) | ❌ 协议握手/错误码/Content 结构全手写 = 反 YAGNI;学习价值在协议概念,不在重复造轮子 |
| C. 仅服务端 | ❌ 用户明确选了双向全做 |

## 4. 组件与数据模型

**`agent_radar/a2a/server.py`(新)**

- `build_agent_card(base_url: str) -> AgentCard`:5 skills(`trend/jobs/industry/learning/general`,中文 name/description 映射专家维度),`AGENT_RADAR` name
- `RadarAgentExecutor(AgentExecutor)`:包装 orchestrator——`message/send` 到来 → 取文本 → `orchestrator.run(text)` → 应答包装为 Message/Artifact(实现期按 a2a-sdk 1.x 实际 API 落地,Task 1 先做 SDK 文档侦察)
- `build_a2a_app(orchestrator) -> ASGIApp`:A2AStarletteApplication + executor + card;挂进 FastAPI(`/a2a`)或独立端口运行(`python -m agent_radar.a2a_server`,默认 8001)
- executor 内**同步调用** orchestrator(async 签名内直接调,单用户规模可接受;与 ReAct 慢同理)

**`agent_radar/agent/tools/ask_agent.py`(新工具)**

- SPEC:`ask_agent(question: str, agent_url: str = 默认)`——描述:"咨询另一个 A2A agent(标准协议),返回其应答全文"
- `make_tool(a2a_client)`:client 可注入(SDK 客户端或薄 JSON-RPC 封装);失败返回错误观察串(工具层永不抛)
- **工具子集分配**:加入 `learning` + `general`(咨询型专家);`EXPERT_TOOLS` 相应更新 + prompt 提示行 + 一致性测试自动守护
- 默认 agent_url:env `AGENT_RADAR_A2A_URL`(空则必须显式传)

**接线**

- `web.py`:挂 A2A ASGI 子应用到 `/a2a` 路径(与 JSON API/SPA catch-all 共存);`.well-known/agent.json` 由主 app 提供(或 A2A app 自带路由,以 SDK 实际为准)
- `cli.py`:`build_registry` 增 `a2a_client` 参数(为 None 不注册 ask_agent——同 searcher 的优雅降级模式);`main` 构造客户端(env 有 URL 即注册)
- `a2a_demo.py` 或 `a2a/__main__.py`:**一键回环演示**——进程内起 A2A app(临时端口),A2A 客户端发"问题",协议走完整循环(orchestrator 真实应答),打印往返

## 5. 我拍板的调用(可推翻)

- ask_agent 进 learning+general 两个工具子集(咨询型专家;trend/jobs/industry 主查数据不咨询)
- executor 同步调用(不 thread off);单用户工具,阻塞语义 = ReAct 慢
- 依赖:`a2a-sdk==<安装时锁定版本>` 进 requirements.txt(**项目首个非标准库依赖**——协议实现复用正解;tracing/eval 手写是因为没有依赖可用,此处不同)
- 演示/回环测试在 orchestrator 边界 mock(fake orchestrator 应答),协议层(a2a-sdk 序列化/路由)真实走通
- 独立端口模式(8001)与挂载模式(/a2a)都支持:挂载=同进程单镜像不变;独立=多 agent 拓扑演示

## 6. 测试

- AgentCard 单测:skills 与 DIMENSIONS 对齐(一致性守护,防 drift)
- RadarAgentExecutor 单测:fake orchestrator → 应答文本回流到 A2A Message 结构
- ask_agent 工具单测:fake client(正常/失败/空应答)
- 回环集成:ASGI TestClient 或 SDK 客户端 → build_a2a_app(fake orchestrator)→ 协议真实走通 message/send + 应答
- 子集一致性:ask_agent 加入 EXPERT_TOOLS 后既有测试自动覆盖 prompt↔registry 守护

## 7. 范围

- ✅ AgentCard、A2A 端点、ask_agent 工具、回环演示、挂载+独立双模式、Docker/CI/文档
- ❌ A2A streaming/push-notification、认证(仅本地回环)、公共外部 agent 真实对接(回环代替)、A2A 多 agent 拓扑编排