# 多轮上下文工程(Context Engineering)设计文档

- 日期: 2026-12-29
- 状态: Implemented(实现后同步:字符地板、尾部切片、注入防护)
- 关联: learning-map 第 21 轮;补齐 REPL/web 的多轮对话能力缺口

## 1. 背景(能力缺口)

`orchestrator.run/run_stream` 早有 `history` 参数,但**没有任何调用方传它**:CLI REPL 每轮 `loop.run(user)`(history=None),web `/chat` 同样。用户每问一句,专家拿到全新对话——"接着刚才说"从不可能。跨轮连续性全靠 memory 工具的显式读写,这是 agent 工程的核心缺口,也是 2026 年 agent 领域最热的方向(context engineering)。

## 2. 目标

- 多轮对话连续:REPL 与 web 每轮携带完整 history,专家能看到"刚才聊了什么"
- 超预算自动压缩(compaction):近期轮保原文,早期轮压缩成一条摘要;压缩可观测(终端提示 + 统计)
- history 只存 user/assistant **文本对**,不存工具调用轮(避免工具结果膨胀)
- 注入式 summarizer(LLM 摘要)+ 机械降级(摘要失败时一行注明),可 mock 可测

## 3. 方案(调用方持有 history + 注入式压缩器)

备选与取舍:

| 方案 | 结论 |
|---|---|
| A. 调用方(REPL/web)持有 history,`ConversationHistory` 封装累积+压缩,orchestrator 零改动 | ✅ 采用——web 多会话并行天然正确(orchestrator 无状态),复用既有 history 参数 |
| B. Orchestrator 自持会话状态(`self._history`) | ❌ 有状态 orchestrator:web 多会话/并发直接串话 |
| C. 只传不压(完整历史无上限) | ❌ token 成本随轮数线性涨,长会话必然爆上下文——本轮的学习点正是 compaction |

## 4. 组件与数据模型

**`agent_radar/agent/conversation.py`(新)**

- `ConversationHistory(max_pairs: int = 8, keep_pairs: int = 3, max_chars: int = 6000, summarizer=None)`
  - `summarizer`: 可调用 `Callable[[str], str]`(输入被丢弃轮的拼接文本,输出摘要);`None` = 机械降级
  - `append_turn(user: str, assistant: str)` — 追加一对;**超预算立即压缩**(`len(pairs) > max_pairs` 或 `sum(pairs chars) > max_chars` → 压缩)
  - 压缩策略:保留最近 `keep_pairs` 对原文;其余交给 summarizer 产出一条 `{"role": "user", "content": "[历史摘要] ..."}` 前置消息(注:摘要以 user 角色携带 system 语义,GLM 4.x API 对 system 之外消息角色宽松,且与现有 history 消息结构一致)
  - `messages() -> list[dict]` — 当前视图(`[摘要] + 近期对`),供传给 orchestrator
  - `stats() -> dict` — `{pairs, chars, compactions}`(终端提示/调试用)
- 机械降级(summarizer=None 或其抛异常):`"[历史摘要] 此前对话过长已省略(共 N 轮,涉及:……首 60 字……)"`——摘要失败绝不炸 REPL

**改动点**

- `cli.py` REPL:循环内建 `ConversationHistory`;`run_turn(loop, user, history)` 传 `history.messages()`;成功回答后 `history.append_turn(user, ans.content)`;压缩发生时打印一行提示
- `web.py`:`ChatIn` 增加 `history: list[dict] = []`;`/chat` 透传 `orchestrator.run_stream(chat_in.message, history=chat_in.history)`;INDEX_HTML 的 JS 端累积 `{role, content}` 数组随请求发送(客户端只发最近 10 条,服务端压缩负责其余)
- summarizer 接线(cli):`ZhipuChatClient(route_model)` + 简短中文摘要 prompt——复用"路由用便宜模型"的分层哲学,摘要是低价值高量调用
- `/multi` 与 `/profile` 不动(并行分析/查画像不是对话轮)

## 5. 我拍板的调用(可推翻)

- history 只存文本对:工具调用轮(system prompt 里的工具语义每轮都在,不进 history)——避免 trace 里看到的 tool_result 大 JSON 膨胀上下文
- 压缩阈值:轮数优先(`8 对`触发)、字符兜底(`6000 字`)——双保险防长回答单边膨胀
- 字符路径地板为 1:至少保留最近一对原文(超预算单轮也不丢,允许一次有界超额)(终审后修正)
- summarizer 输入取丢弃轮拼接的**尾部** 3000 字(保最新压缩轮)+ system 防注入声明 + 空输出降级机械摘要(终审后修正)
- web 端 history 上限 10 条(客户端截断)——服务端压缩兜底,双环
- 压缩用 route 层便宜模型(glm-5.3-flash),失败机械降级
- 不做多会话持久化(history 在内存;刷新即重置)——持久会话属未来轮次(与前端翻新天然同轮)

## 6. 测试

- conversation 单元:append/messages 累积;超 `max_pairs` 触发压缩(保 `keep_pairs` 原文 + 摘要前置);`max_chars` 单边触发;summarizer 异常 → 机械降级不炸;stats 计数
- cli 集成:fake orchestrator 断言第二轮收到第一轮的 user/assistant 消息;压缩提示行打印(capsys)
- web:`/chat` 带 history payload → fake orchestrator 收到;不带 → 默认空历史(兼容旧前端)

## 7. 范围

- ✅ ConversationHistory(累积/压缩/降级/stats)、REPL 与 web 接线、summarizer 注入、前端 JS 累积
- ❌ 会话持久化落盘、多会话管理/隔离、token 精确计数(按字符估算)、eval 多轮用例(下一轮可与前端一并做)