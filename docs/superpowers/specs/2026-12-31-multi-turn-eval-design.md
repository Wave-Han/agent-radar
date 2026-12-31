# 多轮上下文评测(Multi-Turn Eval)设计文档

- 日期: 2026-12-31
- 状态: Implemented(真实跑 9/9 ×3 次:降级态/满血态/终审修复态;终审后修正:judge 转录去重(turn2 答案只进 answer 槽)、存档携带 turn1 上下文、绿牌文案/gate kind 动态化、徽章映射表、floor-of-1 才是防压缩真守护)
- 关联: learning-map 第 24 轮;补第 21 轮(上下文工程)的评测覆盖缺口;复用第 20 轮 eval_store/gate 基建

## 1. 背景

21 轮交付了多轮上下文工程(ConversationHistory + 压缩 + history 线程化),但它是全项目**唯一没有数字守护的核心能力**:压缩策略、prompt 措辞、摘要质量改坏了,没有任何 eval 会变红。EDD 哲学("把感觉还行变成数字")在自己项目上留了一块空白。现有的 `QUALITY_CASES` 全是单轮题,`run_quality_evals` 每问独立调用 orchestrator,无法测出"答案是否承接上文"。

## 2. 目标

- 多轮用例(每 case 两轮:turn1 铺垫上下文,turn2 依赖上文发问)+ judge 判**承接质量**(答案是否引用了第一轮的具体内容)
- 落盘为新 kind `multi_turn`,进 eval_store/gate/report 全链路——与 route/quality 并列为第三类门禁
- CLI 入口 `python -m agent_radar.eval_multi` + CI eval 工作流加此步骤
- 纯逻辑(fake orchestrator)单测覆盖核心契约:**turn 2 的调用必须收到 turn 1 的 user/assistant 对**

## 3. 方案(新 kind + eval_multi 模块,复用全部既有基建)

备选与取舍:

| 方案 | 结论 |
|---|---|
| A. 新 kind `multi_turn` + 独立 `eval_multi.py`(镜像 eval_quality 结构) | ✅ 采用——三类 eval 泾渭分明;基建(store/gate/report)全复用 |
| B. 塞进 QUALITY_CASES(case 加 turns 字段) | ❌ 单轮与多轮混跑,runner 分支复杂化;judge 判据形态不同(承接 vs 独立质量) |
| C. 压缩专项触发评测(>N 轮强制压缩后评) | ❌ 强依赖 token 成本高的长对话,YAGNI;先测"2 轮承接"这一层 |

## 4. 组件与数据模型

**`agent_radar/eval_multi.py`(新,镜像 eval_quality 的结构)**

- `MULTI_TURN_CASES`:每 case 形如
  ```python
  {
      "turn1": {"question": "我是 Java 后端 3 年,主要写 Spring 微服务,想转 AI agent 开发,给我一个分阶段路径。"},
      "turn2": {
          "question": "在你刚才给的方案基础上,细化第二阶段:给出具体的学习清单和每周时间安排。",
          "criteria": [
              "答案承接了第一轮(明确提到 Java/Spring 或先前方案的具体阶段)",
              "细化的是先前方案的第二阶段(而非另起炉灶)",
              "给出了具体的学习清单(可执行条目)",
          ],
      },
  }
  ```
  2-3 个 case(每 case 两轮,成本约 2-3 次 agent 运行 + 1 次 judge)
- `run_multi_turn_evals(orchestrator, client, cases=None) -> dict`(签名与 `run_quality_evals` 同构):
  - 每 case:新建 `ConversationHistory`(不传 summarizer——评测不依赖真实 LLM 压缩,2 轮不触发预算);turn1 `orchestrator.run(q1, history=None)`;`history.append_turn(q1, ans1.content)`;turn2 `orchestrator.run(q2, history=history.messages())`
  - **judge 装配(明确指定)**:新建 `MULTI_JUDGE_PROMPT` 模板——显式标注两轮结构
    (第一轮问/答在上,第二轮问/答在下),judge 判 turn2 的 criteria;不把两轮拼成一团
    文本(结构化分节措辞 → 判定更稳)。`judge_answer(client, question=transcript_text,
    criteria, answer)` 签名复用,transcript 由 runner 组装(明确两轮分节)
  - **passed 派生在 main 落盘前**(镜像 eval_quality 的 main 时序:runner 返回 judge
    原始数据,main 为每个 case 派生 `passed = judge.passed == judge.total` 后落盘)
  - 返回 summary 结构与 quality 同形(`cases` 含 question=turn2 问题、answer_preview、judge),`passed` 派生同 22c 后的规则
- `main()`:装配同 eval_quality(config/conn/registry/orchestrator)→ `save_eval("multi_turn", ...)` → 打印报告 + eval id

**改动点(全链路第三类 kind)**

- `eval_store.default_thresholds()`:+ `"multi_turn": 0.7`(env
    `AGENT_RADAR_EVAL_MULTI_THRESHOLD` 可覆盖)
- **`web.py` 的 `_EVAL_ID_RE`**:`(route|quality)-...` → `(route|quality|multi_turn)-...`
    ——否则 `/api/evals/{id}` 对 multi_turn 记录 404,前端详情与对比视图全坏
    (复核 Gap 1;spec 原"无 kind 硬编码处"断言有误,特此更正)
- `eval_report.cmd_gate`:kind 列表 (`"route"`, `"quality"`) → 三类
    (eval_report.py:96 与 :106 两处);缺类照旧红牌报错(三类都要跑过才绿);
    绿牌文案 `PASS(绿牌): route 与 quality 均达阈值` 改为动态拼 kind 列表
- `eval_report`/前端:`multi_turn` 的 kind 徽章颜色(现有 `route?info:warn` 三元→映射表)
- `frontend/src/api/types.ts`:`EvalRecord.kind` 联合类型补 `"multi_turn"`
    (运行时 cast 不破坏,类型契约过时会误导穷举处理)
- `.github/workflows/eval.yml`:quality 步骤后加 `python -m agent_radar.eval_multi`
    (env 映射镜像 quality 步骤:ZHIPU_API_KEY + GITHUB_TOKEN——multi main 同样缺 key 即 SystemExit)
- `.env.example`:阈值 env 注释追加

## 5. 我拍板的调用(可推翻)

- **turn1 不评**(只铺垫):2 轮成本已经×2,而"承接"判据本质测的是 turn2 对上下文的利用;turn1 失败会传染到 turn2 判据(承接不了上文),已有间接守护
- judge 输入给**两轮完整转录**(不只给 turn2)——承接性必须对照上文才能判
- **3 个 case × 2 轮**,真实跑一次成本约 **9 次 agent 调用**(每 turn 一次完整 run,
    每 case 一次 judge)
- eval 侧 `ConversationHistory(max_pairs=8, keep_pairs=3, max_chars=20000)` 显式放宽
    字符预算——默认 6000 时若 turn1 真实回答超 6000 字,append 后立即压缩,turn2 收到
    机械摘要 → 承接判据全 FAIL 假红牌(对数预算 1<8 不触发;字符预算不必然)
- 前端 `_EVAL_ID_RE` 不受影响(eval id 前缀由 save_eval 的 kind 决定,multi_turn 合法);`list_evals(kind=...)`/对比/EvalPage 全部天然兼容(无 kind 硬编码处——核对执行)

## 6. 测试

- 纯逻辑单测(fake orchestrator):`run_multi_turn_evals` 的核心契约——**turn2 收到的 history 含 turn1 的 user/assistant 对**(fake 记录 kwargs);judge 输入含两轮文本(拆解 judge 调用参数);summary 结构/failed 派生
- eval_store:`multi_turn` kind 落盘 round-trip + `default_thresholds` 三类齐全
- eval_report:缺 `multi_turn` → gate 红牌(缺类报错文案含 multi_turn);三类齐全 + 达标 → 绿
- **存量测试同步(复核 Gap 4)**:`test_gate_green` 与
    `test_gate_finds_old_route_among_many_quality_runs` 均要 seed 三类;`_seed`
    helper 的 thresholds 字典补 `multi_turn`(缺它 → gate() 对未知 kind 返回
    False,accuracy 1.0 也红——排查陷阱)
- `test_web.py`:eval detail 正则扩展后补 multi_turn 前缀的放行用例
- main:monkeypatch 落盘(镜像 eval_quality 的 main 测试模式)
- 用例集形状测试:每 case 有 turn1.question/turn2.question/turn2.criteria(非空)

## 7. 范围

- ✅ MULTI_TURN_CASES、run_multi_turn_evals、multi_turn kind 全链路(store 阈值/gate 三类/report 徽章)、CLI 入口、workflow 步骤、.env 注释
- ✅ 真实跑一次验证(成本约 5-6 次 agent 调用)
- ❌ >2 轮的用例、压缩触发专项评测、会话持久化、eval 对比 UI 的 multi_turn 特化(通用对比已覆盖)