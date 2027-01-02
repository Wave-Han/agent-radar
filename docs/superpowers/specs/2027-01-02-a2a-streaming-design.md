# A2A 流式(Streaming)设计文档

- 日期: 2027-01-02
- 状态: Implemented(真实流式验证:150 增量块;2 复核 HIGH 修正为稳定 id + 原生协商)
- 关联: learning-map 第 26 轮;22c 轮(A2A 双向)的流式补全——外可消费方此前只能批式拿全文

## 1. 背景

22c 的 A2A 服务端是批式:executor 调 `answer_fn`(同步阻塞)→ 一次性 add_artifact → COMPLETED。外部 A2A 客户端等到答案生成完才看到第一个字——长回答的体验差距。协议本身有流式面(SendStreamingMessage + artifact 分块追加),卡片声明里 `streaming=False` 一直空着。本轮把它补全:服务端逐 token 推、客户端逐块收。

## 2. 目标

- 服务端流式 executor:编排器的 run_stream 事件(delta/tool/done/error)映射为 A2A 协议事件流——**逐块 artifact 追加 + 状态消息 + 终态**
- 客户端流式:ask_agent 底层切 `send_message_streaming`,逐块累积文本到终态
- 卡片能力声明随注入动态(streaming=True/False)
- 回环流式测试 + demo 真实流式验证
- 顺手清 25 轮两笔挂账(空会话行过滤 + updated_at 测试恒真)

## 3. 方案(线程桥 + 流式 executor + 双模式共存)

备选与取舍:

| 方案 | 结论 |
|---|---|
| A. 线程+asyncio.Queue 桥(同步生成器→异步)+ 流式 executor(按注入可选) | ✅ 采用——22c 教训(阻塞冻结事件循环)的流式版;批式路径零改动 |
| B. 直接在 async executor 里迭代同步生成器(逐 next() 阻塞) | ❌ 每个 chunk 冻结事件循环——正是 22c 终审抓过的问题的流式版 |
| C. 只做客户端流式(服务端批式) | ❌ 半套:流式的核心价值在服务端逐 token 推 |

## 4. 组件与数据模型

**`agent_radar/a2a/streaming.py`(新)——同步→异步流桥**

- `bridge_sync_stream(sync_gen, loop=None) -> AsyncGenerator`:生产者线程逐事件经 `loop.call_soon_threadsafe` 塞 asyncio.Queue;async 侧逐个 yield;生成器抛错→async 侧 re-raise;产完→哨兵终止。可独立单测(同步生成器的事件序在 async 侧完整保持;异常传播;生产者不卡死)

**`agent_radar/a2a/server.py` 扩展**

- `RadarAgentExecutor(answer_fn=None, answer_stream_fn=None)`:流式注入优先
  - 流式执行:WORKING 状态 → `bridge_sync_stream(answer_stream_fn(message))` 逐事件:
    - `delta` → executor **自行生成稳定 artifact_id(uuid4().hex),每块显式传入** `updater.add_artifact(artifact_id=<稳定id>, parts=[new_text_part(delta)])`:首块 `append=None`(proto3 未设→创建分支),后续块 `append=True`(同 id 合并 parts),末块 `last_chunk=True`。复核实测:SDK 默认生成器每块生成新 uuid,首块 append=True 且无同 id 项时 task_manager 直接抛 InvalidAgentResponseError——稳定 id + 显式 append 序列是唯一可行形态
    - `tool` → `update_status(WORKING, message=new_text_message(f"[调用工具:{name}]"))`(Message 而非 Part——update_status 的 message 参数要 Message,批式代码同款)
    - `route` → 初始 WORKING 状态消息的一部分(dim 信息)
    - `done` → 最后一块 `last_chunk=True` + `complete()`
    - `error` → `failed(message=...)`
  - 批式执行(既有路径零改动):answer_fn 照旧(to_thread)
- `build_a2a_app(answer_fn=None, base_url=..., answer_stream_fn=None)`:注入流式源时用流式 executor + 卡片 `AgentCapabilities(streaming=True)`;批式路径(22c 的 build_a2a_app(answer_fn, base_url))签名兼容(两参数均为可选)
- 卡片:`AgentCapabilities(streaming=bool(answer_stream_fn))`

**`agent_radar/cli.py` 扩展——客户端流式**

- `_a2a_ask` 切流式:仅 `ClientConfig(streaming=False)` → `streaming=True`;**调用仍是 `client.send_message(request)`**(复核实测:`send_message_streaming` 只在 transport 层,Client 公共面没有;BaseClient 在 `config.streaming && card.capabilities.streaming` 同真时自动切流式传输,不支持时自动回落非流式并包装单块——协商由 SDK 原生处理,无回退代码);每块 `extract_answer` 累积;终态后返回全文
- `ask_agent` 工具接口不变(同步返回全文——工具模型只关心最终文本)

**demo 流式**

- `ask_over_a2a` 切 `streaming=True`(逐块收集,验证分块真实到达——中间块计数 ≥ 2)→ 打印最终全文 + 块数

## 5. 我拍板的调用(可推翻)

- 双模式共存:web 挂载(web.py `/a2a`)与独立服务(a2a `__main__.py`)本轮**继续批式**——它们的 answer_fn 是 orchestrator.run(content) 包装;流式接入这两个入口留待真实需求(本轮交付的是 executor/协议层能力 + demo 证明)。**web/standalone 切流式是一行注入的事**(build_a2a_app 传 answer_stream_fn=lambda q: orchestrator.run_stream(q))——记录为可选项,不在本轮强行铺开
- 工具事件→状态消息而非 artifact(工具调用是过程叙事,artifact 是内容流)
- 桥的生产者线程 daemon=True(仅决定解释器退出不等待——**不是断连即回收**:客户端断连时 SDK 取消 async 侧,同步生成器(工作线程)继续跑完整条流到自然耗尽——与批式 to_thread 同性质,非本轮回归;断连止损需 stop 标志,明确不做,与 22c 同款边界)
- **extract_answer 补 artifact_update 分支**(复核实测:流式 delta 块的形态是 `StreamResponse.artifact_update`,现有提取器对该形态恒返回空串——原断言"已能解"为假):读 `chunk.artifact_update.artifact.parts[*].text`,块内拼接,块间由调用方 `+=` 累积

## 6. 测试

- 桥单测:同步生成器事件序在 async 侧完整保持;异常传播(async 侧 re-raise);同步侧抛错的生成器
- 流式 executor 单测:fake answer_stream_fn(yield route/delta×3/done)→ 队列收到 ≥2 个 artifact 追加块 + 终态 COMPLETED;error 事件 → FAILED 终态;bridge 在 WORKING 状态之后启动(顺序)
- 回环流式(核心契约):`build_a2a_app(answer_stream_fn=fake_run_stream, ...)` + 流式客户端(send_message_streaming)→ **中间块 ≥ 2 个**(逐块到达,非一次性)+ 累积文本 == 完整答案
- 客户端 _a2a_ask:流式累积(同上复用);工具层接口不变
- 卡片:streaming 能力位随注入翻转(两条断言)
- 25 轮挂账:空会话行过滤(list_sessions 不返回无标题行,store 测试);updated_at 严格递增(时间源打桩,store 测试)

## 7. 范围

- ✅ 流式桥、流式 executor、客户端流式、卡片能力位、demo 流式、回环流式测试、挂账两笔
- ✅ 真实流式验证(demo 实跑:逐块到达 + 全文一致)
- ❌ web/standalone 入口切流式(一行注入已备好,留待真实需求);SSE → 前端的 A2A 桥(React 聊天走内部 /chat 不动);push-notification 配置(协议另一面,YAGNI)