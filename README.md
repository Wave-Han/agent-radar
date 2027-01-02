# AgentRadar

![CI](https://github.com/Wave-Han/agent-radar/actions/workflows/ci.yml/badge.svg)
![Tests](https://img.shields.io/badge/tests-273%20passed-brightgreen)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)

对话式 AI agent:实时追踪 AI agent 领域的**行情与趋势**(技术生态 / 就业 / 行业动态),并基于你的个人画像给出**强个性化学习方向**建议。

## 能力(多 agent 架构)

`Orchestrator` 自动识别问题维度,路由给对应的**维度专家**:
- **技术趋势专家** — 框架 / 模型 / 方向热度(`web_search` + `github_stats`)
- **就业行情专家** — 岗位 / 薪资(定性近似)/ 技能 / 城市 / 趋势 → 就业行情卡
- **行业动态专家** — 融资 / 新品 / 开源动向 / 趋势 → 行业动态简报
- **学习方向专家** — 基于画像的分阶段学习路径
- **通用专家** — 综合问题 / 兜底

其他:
- 用户画像 + 对话记忆(SQLite 持久化)
- **自动容错** — GLM 失败时自动切换 DeepSeek 兜底(见下)

## 安装

```bash
python -m venv .venv
source .venv/Scripts/activate      # Windows Git Bash;cmd 用 .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # 填入 ZHIPU_API_KEY
```

## 运行

```bash
python -m agent_radar.cli
```
首次运行会引导填写背景;之后直接提问(Orchestrator 自动路由到对应专家),例如:
- "现在做 AI agent,LangChain 和 AutoGen 哪个更值得学?" → 趋势专家
- "AI agent 相关岗位现在就业行情怎么样?" → 就业专家
- "最近 AI agent 行业有什么值得注意的动态?" → 行业专家
- "我是 Java 后端 3 年,想转 AI agent,给我一条学习路径。" → 学习专家

输入 `/profile` 查看画像,Ctrl+C 退出。

## Web UI(可选)

```bash
python -m agent_radar.web
```
网页打开 http://127.0.0.1:8000 — React 单页应用(暗色终端风,三页):**聊天**(流式输出 + 专家路由徽章 + 工具轨迹 + trace 链接 + 周报 + **服务端会话持久化**——SQLite 落盘、刷新/换设备凭会话 id 续聊、会话抽屉),**traces**(运行列表 + span 事件树详情)、**evals**(回归评测历史 + case 级明细 + 两版对比)。前端开发热重载:`cd frontend && npm run dev`(Vite 5173,代理到 8000)。(配置同 `.env`)。

> 隐私边界:`/traces` 存档含用户**原始提问前 100 字**与全部事件数据(含工具参数)的**每字符串 200 字裁剪**;eval 存档含固定评测题与回答前 200 字摘要。默认仅绑回环(127.0.0.1)安全;绑 `0.0.0.0` 后同网段可读,请自担风险。

## 模型与容错(可选)

- 默认用**智谱 GLM-5.3**(专家)/ **GLM-5.3-Flash**(路由分层),实时搜索以 `web_search` 函数工具形式提供(智谱独立搜索 API)。
- 在 `.env` 配置 `DEEPSEEK_API_KEY` 后,GLM 调用失败(429 / 余额 / 网络)会**自动切换 DeepSeek** 兜底,会话内继续;`web_search` 等全部工具在兜底下依然可用。

## A2A 协议(agent 间互操作)

- **服务端**:AgentRadar 本身是一个标准 A2A agent——五维专家注册为 skills,`python -m agent_radar.a2a` 独立运行(默认 8001,卡片在 `.well-known/agent-card.json`);Web 设置 `AGENT_RADAR_A2A_PUBLIC_URL`(对外通告的卡片地址)后挂载 `/a2a`;任何 A2A 客户端可发现并咨询

  > 隐私边界:A2A 服务**无认证**,默认只绑回环(127.0.0.1);绑 `AGENT_RADAR_HOST=0.0.0.0` 暴露后,同网段可消耗你的 API 配额并通过专家工具修改画像/记忆,请自担风险
- **客户端**:`.env` 配置 `AGENT_RADAR_A2A_URL=<agent 地址>` 后,`ask_agent` 工具可用——学习/通用专家可咨询任意外部 A2A agent
- **流式**:服务端逐 token 推 artifact 分块(稳定 id + append 序列),demo 已实测**150 个增量块**全链路到达;`build_a2a_app(answer_stream_fn=...)` 一行注入即可流式
- **回环演示**:`python -m agent_radar.a2a.demo "问题"`——进程内完整协议往返(card 解析→流式应答提取),已实测带实时数据的全链路
- 与 MCP(工具协议,7 工具)构成**双协议**完整叙事

## 测试

Eval 回归门禁:eval 结果落盘 `eval_results/`,`python -m agent_radar.eval_report` 可 list / diff(对比最近两次,case 级回归标注)/ gate(阈值红牌);GitHub Actions `eval` 工作流(手动触发)一键真实回归,报告附 run artifact。

```bash
python -m pytest -v
```

## 架构

多 agent(`Orchestrator` 路由 + 维度专家):

```
用户 (CLI) → Orchestrator.route(轻量 LLM 分类维度)
           → 维度专家 AgentLoop(专属 system_prompt)
           → ResilientClient → 模型 (GLM 主,DeepSeek 兜底)
              ↘ tools: web_search / github_stats / read_profile / update_profile / read_memory / write_memory
```

- `agent_radar/agent/orchestrator.py` — 路由分类 + 调度专家
- `agent_radar/agent/experts.py` — 5 维度专家 prompt
- `agent_radar/agent/loop.py` — ReAct 循环 + SYSTEM_PROMPT + 输出模板
- `agent_radar/agent/tools/` — 各工具(SPEC 描述符 + 工厂)
- `agent_radar/llm/client.py` — GLM / DeepSeek 客户端 + ResilientClient(自动兜底)
- `agent_radar/store/` — SQLite 画像与记忆
- `agent_radar/cli.py` — 接线与 REPL

设计与实现文档见 `docs/superpowers/`。
