# 工具子集(Per-Expert Tool Subsets)Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 每个维度专家只注册与其维度相关的工具,prompt 宣传的工具与注册表严格一致。

**Architecture:** `ToolRegistry.subset(names)` 返回过滤后的新注册表;`EXPERT_TOOLS` 允许清单与 `EXPERT_PROMPTS` 同放 `experts.py`(单一事实来源);Orchestrator 三处构造点与 brief.py 的独立构造统一套用 subset。AgentLoop、三个入口(cli/web/mcp_server)零改动。

**Tech Stack:** Python 3.11+(无新依赖),pytest

**Spec:** `docs/superpowers/specs/2026-12-27-tool-subsets-design.md`

## Global Constraints

- 工作分支:`feat/tool-subsets`(从 master 切出),每 Task 一提交
- 工具全名固定 6 个(子串匹配测试依赖):`github_stats` `search_docs` `read_profile` `update_profile` `read_memory` `write_memory`
- `EXPERT_TOOLS` 类型 `dict[str, frozenset[str]]`,键与 `EXPERT_PROMPTS` 完全一致
- 分配表(spec §4):trend={read_profile, update_profile, github_stats, search_docs};jobs={read_profile, update_profile};industry={read_profile, update_profile, github_stats};learning={read_profile, update_profile, read_memory, write_memory, search_docs};general=全部 6 个
- 代码注释英文;prompt 文案简体中文(项目既有惯例)
- `web_search` 是 GLM 内置能力不是注册表工具,prompt 可自由提及(不在 6 工具一致性检查内)
- 提交格式:`<type>: <description>`

## Review Focus

1. **prompt 宣传了子集没有的工具** → 模型空调用,`registry.execute` 的 `self._tools[name]` 在 try 外,KeyError 直接崩 REPL → Task 2 一致性测试锁死
2. **EXPERT_TOOLS 里拼错工具名** → 运行到该维度才 KeyError,启动期无感 → Task 2 的 ⊆ 全量名测试(硬编码 6 名)抓拼写
3. **run_parallel 用基础注册表构造专家** → 并行路径漏套 subset → Task 3 并行捕获测试
4. **brief.py 绕过 Orchestrator 独立构造专家** → 周报路径漏套 subset → Task 3 brief 捕获测试
5. **subset 原地修改共享注册表** → 后续专家拿到被裁剪的注册表 → Task 1 不可变测试

---

### Task 1: `ToolRegistry.subset()`

**Files:**
- Modify: `agent_radar/agent/registry.py`
- Test: `tests/agent/test_registry.py`

**Interfaces:**
- Consumes: 现有 `ToolRegistry.register/get/to_tools_param/execute/names`
- Produces: `ToolRegistry.subset(self, names: Iterable[str]) -> ToolRegistry` — 返回只含指定工具的新注册表(共享原有 `Tool` 对象);任何未知名抛 `KeyError`,信息含未知名列表

- [ ] **Step 1: 切分支**

```bash
git checkout -b feat/tool-subsets master
```

- [ ] **Step 2: 写失败测试**(追加到 `tests/agent/test_registry.py`,文件顶部补 `import pytest`)

```python
def test_subset_returns_filtered_registry():
    reg = ToolRegistry()
    reg.register(_spec("a"), lambda **kw: "A")
    reg.register(_spec("b"), lambda **kw: "B")
    sub = reg.subset(["b"])
    assert sub.names() == ["b"]
    assert sub.execute("b", {}) == "B"
    assert [s["function"]["name"] for s in sub.to_tools_param()] == ["b"]


def test_subset_fail_fast_on_unknown_name():
    reg = ToolRegistry()
    reg.register(_spec("a"), lambda **kw: "A")
    with pytest.raises(KeyError):
        reg.subset(["a", "nope"])


def test_subset_does_not_mutate_original():
    reg = ToolRegistry()
    reg.register(_spec("a"), lambda **kw: "A")
    reg.register(_spec("b"), lambda **kw: "B")
    reg.subset(["a"])
    assert reg.names() == ["a", "b"]
```

- [ ] **Step 3: 跑测试确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/agent/test_registry.py -v`
Expected: 3 FAIL(`AttributeError: ... no attribute 'subset'`)

- [ ] **Step 4: 实现 `subset()`**(加在 `names()` 之前)

签名 `def subset(self, names) -> "ToolRegistry":`。先算 `unknown = [n for n in names if n not in self._tools]`,`unknown` 非空即 `raise KeyError(f"unknown tool names in subset: {unknown}; registered: {self.names()}")`;再新建 `ToolRegistry` 把对应 `Tool` 对象逐一放入并返回。不复制 Tool 本体(共享只读)。

- [ ] **Step 5: 跑测试确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/agent/test_registry.py -v`
Expected: 全 PASS

- [ ] **Step 6: 提交**

```bash
git add agent_radar/agent/registry.py tests/agent/test_registry.py
git commit -m "feat: ToolRegistry.subset() with fail-fast on unknown names"
```

---

### Task 2: `EXPERT_TOOLS` 允许清单 + prompt 一致性重构

**Files:**
- Modify: `agent_radar/agent/experts.py`(全文重写 prompt 组装)
- Modify: `agent_radar/agent/loop.py:34-52`(SYSTEM_PROMPT 补记忆工具条目)
- Test: `tests/agent/test_experts.py`

**Interfaces:**
- Consumes: Task 1 的 `subset()`(本 task 不用,Task 3 用)
- Produces:
  - `EXPERT_TOOLS: dict[str, frozenset[str]]`(experts.py,键=DIMENSIONS)
  - `_TOOL_HINTS: dict[str, str]`(tool 名 → 中文提示语,含工具名字面量)
  - `_COMMON_STATIC: str`(非工具公共段)+ `_tool_hint(names: frozenset[str]) -> str`
  - `EXPERT_PROMPTS` 对外签名不变(dict[str, str]),消费方(orchestrator/brief/tests)无需改动

- [ ] **Step 1: 写失败测试**(追加到 `tests/agent/test_experts.py`,顶部 `from agent_radar.agent.experts import DIMENSIONS, EXPERT_PROMPTS, EXPERT_TOOLS`)

```python
_ALL_TOOLS = {"github_stats", "search_docs", "read_profile",
              "update_profile", "read_memory", "write_memory"}


def test_expert_tools_keys_match_prompt_dims():
    assert set(EXPERT_TOOLS) == set(DIMENSIONS)


def test_expert_tools_are_subset_of_all_tools():
    for names in EXPERT_TOOLS.values():
        assert names <= _ALL_TOOLS


def test_general_keeps_all_tools():
    assert EXPERT_TOOLS["general"] == _ALL_TOOLS


def test_prompt_mentions_exactly_its_tools():
    for dim, prompt in EXPERT_PROMPTS.items():
        mentioned = {t for t in _ALL_TOOLS if t in prompt}
        assert mentioned == set(EXPERT_TOOLS[dim]), f"drift in {dim}"
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/agent/test_experts.py -v`
Expected: FAIL(`ImportError: cannot import name 'EXPERT_TOOLS'`)

- [ ] **Step 3: 重写 `experts.py` 的 prompt 组装**

- 新增 `EXPERT_TOOLS`(分配表见 Global Constraints,frozenset)
- 新增 `_TOOL_HINTS`(插入序即生成序:read_profile → update_profile → github_stats → search_docs → read_memory → write_memory;每条提示语含工具名字面量,如 `"read_profile 了解用户背景"`)
- `_COMMON` 拆为 `_COMMON_STATIC`:保留 web_search 调研、附来源与时效、先结论后展开、注入防护声明;删去全部具体工具宣传
- 新增 `_tool_hint(names)`:`";".join(text for tool, text in _TOOL_HINTS.items() if tool in names) + "。"`
- 每个 `EXPERT_PROMPTS[dim]` = 原角色文本 + 模板段(如有,原样保留)+ `_COMMON_STATIC` + `"\n可用工具:" + _tool_hint(EXPERT_TOOLS[dim])`
- trend 角色句中"用 github_stats 核实仓库热度"可保留(github_stats ∈ trend 集);learning 的 workflow 段原样保留(其提及的工具均在 learning 集内)

- [ ] **Step 4: `loop.py` SYSTEM_PROMPT 补记忆条目**

编号列表第 4 条(github_stats)后插入一条:`"5. 可用 read_memory 回顾近期记忆、write_memory 记录值得长期保留的背景与决定。"`,原 5/6/7 顺延为 6/7/8。general 集 = 全部 6 个,一致性测试因此要求 SYSTEM_PROMPT 提及记忆双件(现状只提 4 个,此步补齐)。

- [ ] **Step 5: 跑测试确认通过(含全量回归)**

Run: `.venv/Scripts/python.exe -m pytest -q`
Expected: 全 PASS(既有 test_experts 若断言 `_COMMON` 文案需同步修正——保持断言意图,更新到新文案)

- [ ] **Step 6: 提交**

```bash
git add agent_radar/agent/experts.py agent_radar/agent/loop.py tests/agent/test_experts.py
git commit -m "feat: per-expert tool subsets (EXPERT_TOOLS) with prompt consistency"
```

---

### Task 3: Orchestrator / brief 接线

**Files:**
- Modify: `agent_radar/agent/orchestrator.py`(run / run_stream / run_parallel 三处专家构造)
- Modify: `agent_radar/brief.py:18-24`(generate_brief 的专家构造)
- Test: `tests/agent/test_orchestrator.py`、`tests/test_brief.py`

**Interfaces:**
- Consumes: Task 1 `subset(names)`;Task 2 `EXPERT_TOOLS`
- Produces: 无新接口——`Orchestrator.run/run_stream/run_parallel` 与 `generate_brief` 签名不变

- [ ] **Step 1: 写失败测试**(追加到 `tests/agent/test_orchestrator.py`)

文件内新增捕获客户端与全量注册表 helper:

```python
class _CaptureToolsClient:
    """chat() returns plain text; records tools of every non-empty-tools call."""
    def __init__(self, label):
        self._label = label
        self.tool_batches = []

    def chat(self, messages, tools, tool_choice="auto"):
        if tools:
            self.tool_batches.append({t["function"]["name"] for t in tools})
        if not self.tool_batches and not tools:
            return ChatResponse(content=self._label)  # router turn
        return ChatResponse(content="expert-answer")


def _full_registry():
    reg = ToolRegistry()
    for name in ["github_stats", "search_docs", "read_profile",
                 "update_profile", "read_memory", "write_memory"]:
        reg.register({"type": "function", "function": {
            "name": name, "parameters": {"type": "object", "properties": {}}}},
            lambda **kw: "ok")
    return reg
```

```python
from agent_radar.agent.experts import EXPERT_TOOLS  # top of file


def test_run_expert_gets_only_its_tools():
    for dim in ["trend", "jobs", "industry", "learning", "general"]:
        client = _CaptureToolsClient(dim)
        orch = Orchestrator(client, _full_registry())
        orch.run("问题")
        assert client.tool_batches == [set(EXPERT_TOOLS[dim])]


def test_run_parallel_experts_get_only_their_tools():
    client = _CaptureToolsClient("jobs")
    orch = Orchestrator(client, _full_registry())
    orch.run_parallel("问题", dims=["trend", "jobs"])
    assert client.tool_batches == [set(EXPERT_TOOLS["trend"]),
                                   set(EXPERT_TOOLS["jobs"])]
```

注意 `_CaptureToolsClient` 的路由/专家区分逻辑:路由调用 `tools=[]` 不入 `tool_batches` 且首返 label;专家调用 `tools` 非空。run_parallel 的 synthesize 调用 `tools=[]`,天然不入批。

再追加到 `tests/test_brief.py`(复用其既有 fixture 风格;若无合适 fixture 则同样新建捕获 client + `_full_registry`):

```python
def test_brief_experts_get_only_their_tools():
    client = _CaptureToolsClient(...)   # 每次 chat 直接返回 ChatResponse(content="要点")
    brief = generate_brief(client, _full_registry())
    assert "就业行情" in brief
    assert client.tool_batches == [set(EXPERT_TOOLS[d]) for d, _ in REPORT_DIMS]
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/agent/test_orchestrator.py tests/test_brief.py -v`
Expected: 新增用例 FAIL(专家拿到全部 6 个工具)

- [ ] **Step 3: 实现接线**

- `orchestrator.py` 第 2 行导入补 `EXPERT_TOOLS`;`run` / `run_stream` / `run_parallel` 三处 `AgentLoop(...)` 的 registry 实参改为 `self._registry.subset(EXPERT_TOOLS[dim])`(run_parallel 在 `run_expert` 内部)
- `brief.py` 头部导入 `EXPERT_TOOLS`,`generate_brief` 循环体内同样套 `registry.subset(EXPERT_TOOLS[dim])`

- [ ] **Step 4: 跑测试确认通过(含全量回归)**

Run: `.venv/Scripts/python.exe -m pytest -q`
Expected: 全 PASS(120 + 新增)

- [ ] **Step 5: 提交**

```bash
git add agent_radar/agent/orchestrator.py agent_radar/brief.py tests/agent/test_orchestrator.py tests/test_brief.py
git commit -m "feat: orchestrator and brief build experts with tool subsets"
```

---

### Task 4: 文档收尾

**Files:**
- Modify: `docs/learning-map.md`(迭代表加第 17 轮;§六中期路线"工具子集"标记完成)
- Modify: `docs/superpowers/specs/2026-12-27-tool-subsets-design.md`(状态改 Implemented)

**Interfaces:** 无代码接口;纯文档

- [ ] **Step 1: 更新 learning-map**

迭代表追加行:`| 17 | 工具子集 | 每专家只注册相关工具(EXPERT_TOOLS + subset) | prompt/注册表强一致测试、schema 6→2/3 省 token | <新总数> |`(测试数以实跑为准);§六中期路线该条划掉或标 ✅。

- [ ] **Step 2: 全量验证**

Run: `.venv/Scripts/python.exe -m pytest -q`
Expected: 全 PASS,记录测试总数填入 Step 1

- [ ] **Step 3: 提交并合并**

```bash
git add docs/learning-map.md docs/superpowers/specs/2026-12-27-tool-subsets-design.md
git commit -m "docs: learning map round 17 (per-expert tool subsets)"
git checkout master && git merge --no-ff feat/tool-subsets
```
