# Eval 回归门禁设计文档

- 日期: 2026-12-28
- 状态: Implemented(实现后同步:排序字段、文件名前缀、quality case 级 passed 派生)
- 关联: learning-map 第 20 轮;消费第 19 轮 tracing 的"可观测"思路延伸到 eval 结果

## 1. 背景

两类 eval(路由 `evals.py` / 质量 `eval_quality.py`)目前跑完即打印,不留记录——回归与否全靠记忆。tracing 轮让**单次运行**可观测,本轮让**eval 历史**可追溯、可对比、可门禁。

## 2. 目标

- 每次 eval 落盘结构化 JSON(`eval_results/`),含模型配置与阈值判定
- `python -m agent_radar.eval_report`:list 历史 / show 单次 / diff 最近两次(case 级 ±,回归标 ⚠️)
- GitHub Actions `workflow_dispatch` 工作流 `eval`:网页一键真实跑两类 eval,报告与结果作为 run artifact;阈值不达标 exit 1(红牌)
- 阈值可配置:route 准确率 ≥ 0.9,quality 通过率 ≥ 0.7(默认;env 可覆盖)

## 3. 方案(落盘 + 报告模块 + 手动触发工作流)

备选与取舍:

| 方案 | 结论 |
|---|---|
| A. JSON 文件落盘 + eval_report CLI + workflow_dispatch | ✅ 采用——零持续成本、报告可追溯、一键回归 |
| B. nightly 定时 | ❌ 持续 API 成本(每轮几万 token);A 上线后改一行 `on: schedule` 即可升级 |
| C. 纯本地脚本无 CI | ❌ 无一键回归,报告只有本机可见 |
| D. PR 阻塞门禁 | ❌ 单人仓库过重 |

## 4. 组件与数据模型

**`agent_radar/eval_store.py`(新)**

- `EVAL_RESULTS_DIR = "eval_results"`(gitignore;CI 上传为 artifact)
- `save_eval(kind: str, summary: dict, models: dict, thresholds: dict, results_dir=...) -> str`:写 `<dir>/{kind}-{uuid8}-{ts14}.json`(实现裁定:无统一 eval- 前缀);返回 id
  - 记录含排序字段 `epoch`(wall-clock float)与 `seq`(进程内单调号,Windows time.time() 15.6ms 粒度的 tie-break)
- `load_eval(id) / list_evals(limit=50, results_dir=...) -> list[dict]`(新→旧,含 id/kind/timestamp/accuracy)
- `diff_evals(a: dict, b: dict) -> dict`:case 级对比(`question` 对齐;passed 变化列出;新增/移除 case 标注;总分变化)
- `gate(latest: dict) -> bool`:accuracy ≥ thresholds[kind],不达标返回 False

**落盘 schema**:

```json
{
  "id": "route-ab12cd34-20261228120000",
  "kind": "route",            // route | quality
  "timestamp": "...",
  "models": {"model": "glm-5.3", "route_model": "...", "deepseek_model": "..."},
  "epoch": 1798459102.7, "seq": 42,  # ordering keys (implementation)
  "thresholds": {"route": 0.9, "quality": 0.7},
  "accuracy": 1.0,
  "passed_threshold": true,
  "cases": [ ... ]            // run_evals / run_quality_evals 的既有结构
}
```

**改动点**

- `evals.py` main:跑完后 `save_eval("route", summary, models, thresholds)` + 打印 id;**`run_evals` 纯逻辑不动**
- `eval_quality.py` main:同上(`save_eval("quality", ...)`)
- `eval_report.py`(新)CLI:`list` / `show <id>` / `diff`(默认最近两次)/ `gate`(读最新两次各 kind,阈值判定,exit 非 0 即红牌)
- `.github/workflows/eval.yml`(新):`on: workflow_dispatch`;步骤 = checkout → py3.11 → 安装依赖 → `python -m agent_radar.evals` → `python -m agent_radar.eval_quality`(env 注入 `ZHIPU_API_KEY` = secret)→ `python -m agent_radar.eval_report gate`(红牌即 fail)→ upload-artifact(`eval_results/`)
- `.gitignore` += `eval_results/`

## 5. 我拍板的调用(可推翻)

- `evals.py` 的 `run_evals`/`print_report` 签名不动(纯逻辑已被单测覆盖,落盘只发生在 main)
- 落盘含完整 per-case(路由题全量;质量题含 answer_preview,已是 200 字截断)
- diff 按 question 文本对齐(两套 eval 的 case 集是固定的;题面变了即视为"新增/移除"而非误配)
- CI 需要 `ZHIPU_API_KEY` 配为 Actions secret;`GITHUB_TOKEN` 虽由 Actions 自动供给 context,但需在步骤 env 里**显式映射**成环境变量(config 读的是 `os.environ`,不是 Actions context)——不映射则 github_stats 匿名限流,CI 分数与本地不可比

## 6. 测试

- eval_store 单元:save/load/list/diff(含回归 case ⚠️ 判定)/gate 阈值边界
- evals/eval_quality main:monkeypatch 后跑 main,断言 `eval_results/` 落盘且 schema 正确(tmp_path 重定向)
- eval_report CLI:diff 输出含 ± 与 ⚠️ 标注;gate 红牌 exit code(capsys + SystemExit 断言)
- workflow YAML:配置文件(TDD 例外);推送后 `gh workflow run` 真实触发一次验证(用户加好 secret 后)

## 7. 范围

- ✅ 落盘/报告/diff/gate、workflow_dispatch 工作流、阈值配置、artifact 上传
- ❌ nightly 定时(留一行升级路径)、PR 阻塞、eval 结果对比页面(终端报告即可)、历史趋势图表