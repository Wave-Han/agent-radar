# Agent 可观测性(Tracing)设计文档

- 日期: 2026-12-28
- 状态: Implemented
- 关联: learning-map 第 19 轮;第 18 轮 web_search 三轮排查的直接诉求

## 1. 背景

第 18 轮的质量 eval 调试走了三轮弯路:web_search 工具每次调用失败,但错误被两层静默吞掉,直到加了 stderr 打印才定位到接线 bug。若当时每次运行有结构化 trace(哪个专家、哪一轮、调了什么工具、结果如何、耗时多少),定位是"打开一个文件"的事。可观测性是 demo agent 与生产 agent 的分水岭,也是三个驱动力(学习/产品化/面试叙事)的全高分项。

## 2. 目标

- 每次 agent 运行(orchestrator 或直接 AgentLoop)产生一条完整 trace:路由 → 专家 → 每轮对话 → 每次工具调用,含时长、token、结果摘要
- trace 以 JSONL 落盘,可查、可 grep
- Web 端可浏览最近 trace 与单条详情;CLI 每次回答后打印单行摘要
- **零新依赖**(不引 OpenTelemetry;自定义轻量事件回调)

## 3. 方案(事件回调 + JSONL 落盘)

备选与取舍:

| 方案 | 结论 |
|---|---|
| A. 自定义事件回调 + JSONL 文件 | ✅ 采用——零依赖、与项目 DI 风格一致、文件可 grep |
| B. OpenTelemetry SDK | ❌ 重依赖;单机单进程用不上分布式语义(YAGNI),后续需要再加导出器 |
| C. SQLite 新表 | ❌ trace 是 append-only 日志,JSONL 免迁移、可直接文本工具分析 |

## 4. 组件与数据模型

**`agent_radar/agent/tracing.py`(新)**

- `TraceEvent` dataclass:`ts, event, span_id, parent_id, name, data`(扁平事件 + 父子 id,渲染时组树)
- `TraceCollector`:接收事件(**内部加锁**——run_parallel 的专家线程并发发事件);`finish()` 时把整条 trace(含 `trace_id, started_at, duration_ms, summary`)写入 `traces/<trace_id>.jsonl`(目录惰性创建);web 列表端点**直接扫描 trace 目录**取最近 50 条(不依赖进程内存,重启不丢列表)
- `summarize(trace) -> str`:单行摘要(维度、工具序列、token、耗时)
- **trace_id 传递**:`Answer` 增加可选字段 `trace_id`;orchestrator 在 run 完成时填入(CLI 摘要行 / web 聊天响应携带);`run_stream` 的 `done` 事件携带

事件序列(一次 orchestrator.run 为例):

```
run.start(name="orchestrator.run", data={question 前 100 字})
├─ route.done(name="route", data={dim, duration_ms, model})
├─ expert.turn(name="turn-1", data={tools 数, content 长度, tokens})
│   ├─ tool.call(name="web_search", data={args})
│   └─ tool.result(name="web_search", data={ok, 结果前 200 字, duration_ms})
└─ run.done(data={answer 长度, total_tokens, total_duration_ms})
```

**改动点**

- `loop.py`:`AgentLoop.__init__` 增加可选 `on_event: Callable | None`;run/run_stream 在每轮/每个工具调用前后发事件(不发原始 prompt/完整回答,只发长度与摘要——控制体积)
- `orchestrator.py`:`run/run_stream/run_parallel` 创建 collector,发 route/expert 事件,`on_event` 透传给 AgentLoop;run_parallel 每专家一个子 span 分支
- `web.py`:`GET /traces`(最近 50 条列表,摘要行)+ `GET /traces/{id}`(详情页:事件树渲染);聊天响应附 `trace_id`
- `cli.py`:接线 collector,回答后打印单行摘要(含 trace_id);`brief.py`/`eval_quality.py` 构造 orchestrator/AgentLoop 时各自创建 collector(brief 一份贯穿 3 专家;eval 每题一份)

## 5. 我拍板的调用(可推翻)

- 工具结果只存**前 200 字符**(调试够用、体积可控、避免敏感内容全量落盘)
- trace 目录 `traces/`(gitignore),文件名 = trace_id(uuid4 前 8 位 + 时间戳)
- 内存保留最近 50 条元数据供列表;详情从文件读
- 不记完整 prompt/回答正文(记长度);`question` 只存前 100 字

## 6. 测试

- tracing 单元:collector 事件收集/JSONL 写入/summary 格式
- loop:fake client 下 run 发出完整事件序列(turn/tool 成对)
- orchestrator:route.done → expert 事件顺序;run_parallel 各分支 span
- web:`/traces` 列表与 `/traces/{id}` 详情(TestClient + 临时 trace 目录)
- CLI:摘要行输出(capsys)

## 7. 范围

- ✅ 事件回调、JSONL 落盘、web 两端点、CLI 摘要、run/stream/parallel 全路径
- ❌ OpenTelemetry/外部导出、trace UI 美化(图表)、多用户隔离、持久化查询语言
