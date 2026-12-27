# 工具子集(Per-Expert Tool Subsets)设计文档

- 日期: 2026-12-27
- 状态: Implemented
- 关联: learning-map 中期路线最后一项

## 1. 背景

当前 Orchestrator 把完整工具注册表(6 个工具)传给每个维度专家,`experts.py` 的 `_COMMON` 块也向所有专家宣传全部工具。后果:

- 每次 LLM 调用携带 6 个工具 schema——无关工具白耗 token
- 无关工具稀释模型的选择准确率(就业专家面对 `github_stats` 会犹豫)

工具子集是生产级 agent 的标准实践,也是 learning-map 中期路线唯一未落地的一项。

## 2. 目标

每个专家只注册与其维度相关的工具;prompt 中宣传的工具与注册表严格一致。

## 3. 方案(`ToolRegistry.subset()` + 每专家允许清单)

备选与取舍:

| 方案 | 结论 |
|---|---|
| A. `registry.subset(names)` + `EXPERT_TOOLS` 字典 | ✅ 采用——AgentLoop 零改动、三入口接线零改动 |
| B. 接线时按专家各建注册表 | ❌ 3 个入口重复工厂接线,专家失去自包含 |
| C. loop 构造器加过滤参数 | ❌ 子集 concern 泄漏进通用循环,所有调用方连改 |

- `ToolRegistry.subset(names: Iterable[str]) -> ToolRegistry`:返回只含指定工具的**新**注册表(不可变风格);未知名字 fail-fast(KeyError 带清晰信息)
- `EXPERT_TOOLS: dict[str, frozenset[str]]` 放 `experts.py`,与 `EXPERT_PROMPTS` 同处(单一事实来源)
- Orchestrator 三处专家构造点(`run` / `run_stream` / `run_parallel`)统一 `self._registry.subset(EXPERT_TOOLS[dim])`

## 4. 工具分配表(保守裁剪)

原则:个性化是产品核心卖点,只裁明显无关的工具;`general` 兜底不裁。

| 专家 | 工具集 | 裁剪理由 |
|---|---|---|
| trend | read_profile, update_profile, github_stats, search_docs | 趋势问答不产记忆,裁 read/write_memory |
| jobs | read_profile, update_profile | 岗位不查仓库热度、无私有文档、不产记忆 |
| industry | read_profile, update_profile, github_stats | 开源动向属行业新闻,保留 github_stats |
| learning | read_profile, update_profile, read_memory, write_memory, search_docs | 学习路径不核实仓库热度 |
| general | 全部 6 个 | 兜底专家保留完整灵活性 |

效果:最常用的 jobs/industry 路径每次请求 schema 从 6 → 2/3 个。

## 5. Prompt 重构(防呆第一层)

`_COMMON` 拆为:

- **非工具公共段**(静态):web_search 调研、附来源链接、先结论后展开、注入防护声明
- **工具提示段**(按 EXPERT_TOOLS 生成):每个专家的 prompt 只提及自己的工具

新增一致性测试:解析每个专家 prompt 中出现的工具名,断言集合严格等于 `EXPERT_TOOLS[dim]`——杜绝"prompt 宣传了但注册表没有"导致模型空调用。

## 6. 测试

- `tests/agent/test_registry.py`:`subset()` 正常过滤 / 未知名 fail-fast / 原注册表不被修改
- `tests/agent/test_experts.py`:每维度 prompt 提及工具集 == EXPERT_TOOLS;EXPERT_TOOLS 各值 ⊆ 全量工具名
- `tests/agent/test_orchestrator.py`:专家拿到的注册表只含该维度工具(fake client 断言 tools 参数)
- 接线测试:全量注册表下 EXPERT_TOOLS 全部名字可解析(抓拼写错误)

## 7. 范围

- ✅ registry.subset、EXPERT_TOOLS、prompt 重构、orchestrator 三构造点、brief.py(若独立构造专家则同步)
- ✅ learning-map 记第 17 轮
- ❌ MCP server 不动(外部消费者仍见全部 6 工具)
- ❌ evals 不动(路由 eval 与工具子集正交;质量 eval 可事后复跑验证)
