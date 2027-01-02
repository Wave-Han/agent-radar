# 会话持久化(Session Persistence)设计文档

- 日期: 2027-01-02
- 状态: Implemented(浏览器全流程验证:两轮承接/新会话/切回恢复/自动标题)
- 关联: learning-map 第 25 轮;承接第 21 轮(上下文工程)——web 端历史从客户端自持改为服务端权威

## 1. 背景

21 轮的多轮上下文在 web 端是客户端 localStorage 自持(发最近 10 条):刷新靠浏览器、换设备即丢、清缓存即失忆;历史压缩在客户端不可能(没有 LLM 摘要)。服务端权威的会话存储是补齐这块的产品化欠债:SQLite 落盘、任意设备凭 id 续聊、服务端做预算压缩。

## 2. 目标

- 会话(文本对)持久化 SQLite:列表/加载/追加/删除,级联
- web 聊天带会话 id;为空则服务端隐式新建,完成事件回传 id
- **历史由服务端从库加载**(原始对)→ 服务端预算压缩视图喂给编排器;客户端只发当前这一句
- 前端会话抽屉:列表/切换/新建/删除 + 当前会话标识;localStorage 只存上次会话 id
- 失败轮也入史,且 **error 终态事件同样回传 session_id**——首轮失败后前端拿不到 id 会话即分裂,失败对静默丢失(先例:22a 起 done 和 error 终态都带 trace_id)。失败三通道矩阵:
  - 事件型错误(达到最大推理轮数,loop 层 yield 出来):走正常转发路径 → 入史 + 回传 sid
  - 异常型错误(网络/模型异常,包装层 except 捕获):同样入史 + 回传 sid
  - 客户端断连(浏览器中断流):服务端无从感知,不入史——明确放弃

## 3. 方案(服务端权威 + 隐式建会话)

备选与取舍:

| 方案 | 结论 |
|---|---|
| A. SQLite 会话表 + 服务端权威历史(客户端只发消息) | ✅ 采用——单一真相;服务端可压缩;多设备天然 |
| B. 双写(客户端仍发历史 + 服务端存档) | ❌ 两套真相,迟早漂移;客户端压缩不可能 |
| C. JSON 文件会话 | ❌ 与既有 SQLite 存储层割裂;列表/删除语义弱 |

## 4. 组件与数据模型

**schema(store/db.py 追加两表 + 会话存储模块沿用既有直连模式)**

```sql
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,           -- uuid4().hex
    title TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS session_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    ts TEXT NOT NULL
);
```

**`agent_radar/store/sessions.py`(新)**

- `create_session(conn) -> str`(生成 id;title 空)
- `list_sessions(conn, limit=50) -> list[dict]`(id/title/updated_at,新→旧)
- `get_session(conn, sid) -> dict | None`
- `load_messages(conn, sid) -> list[{role, content}]`(时间序全量)
- `append_pair(conn, sid, user, assistant) -> None`:追加两条;**首条时 title = user 前 40 字**;updated_at 刷新
- `delete_session(conn, sid) -> None`(先删消息再删会话——无外键声明的显式级联)

**web.py**

- `ChatIn`:`{message: str, session_id: str = ""}`——**history 字段移除**(服务端权威,契约变更;前端与测试同步)
- `build_app(..., session_conn=None)`:None → 聊天无会话语义(无历史,匿名——旧测试与无 DB 场景兼容);非 None → 会话流
- `/chat` 会话流:sid 为空 → `create_session`;从库加载原始对 → `ConversationHistory(max_pairs=8, keep_pairs=3, max_chars=6000,
    summarizer=<LLM 摘要>)`——**summarizer 复用 cli 的构建(route 层便宜模型)**,
    与 REPL 同语义;服务端压缩是真压缩(LLM 摘要而非机械截断——这正是立项动机:
    客户端没有 LLM 做不了摘要)→ `orchestrator.run_stream(message, history=view)`;SSE 包装层**累积 delta 文本**,done 事件先 `append_pair` 再回传(sid + trace_id);error 事件同样入史(assistant = 已累积文本或"(本轮失败)")
- 新端点:`GET /api/sessions`(列表)/ `GET /api/sessions/{sid}`({session, messages})/ `DELETE /api/sessions/{sid}`;sid 正则 `^[0-9a-f]{32}$`,不匹配 404(防注入)
- REPL 不动(内存历史)
- **陈旧 sid 自愈**:/chat 收到库中不存在的 sid → 透明新建会话并回传新 id(客户端过期 localStorage 自动愈合;聊天绝无死路 404——404 只留给 GET/DELETE 这类显式指名);POST 层的 sid 同样正则校验,不合法视为空 → 新建
- 抽屉删除**当前会话**时:本地状态重置(清 sid + 清消息 + 清 localStorage)

**前端**

- `useChat`:发送只带 message + sessionId;done 事件存回 sessionId(localStorage 键 `agent-radar:last-session` + 状态);**前端历史配对逻辑删除**(服务端做)——`useHistory.ts` 成为死代码,连同其测试删除
- reducer:新增 `load_messages` action(整列表替换——与既有 draft 判定不冲突,独立 case);`reset` 语义改为「新会话」(清消息 + 清 sid);首次挂载顺手清掉旧键 agent-radar:history(存量浏览器残留)

- **sid 进 reducer 状态**(ChatState.sessionId);`useChat` 暴露 `{sessionId, loadMessages(id), newSession(), deleteSession(id), send}`;reset 动作同时清 sid
- **会话抽屉挂 ChatPage 局部**(header 全局层不动,/traces 与 /evals 页不显示会话入口):消息列表上方一个「会话」按钮开抽屉;抽屉项:列表(id/title/时间;点击切换→GET 消息→load_messages)/新建(reset + 清 localStorage)/删除(API;删的是当前会话则本地重置);当前会话标识(title 片段)显示在输入区上方
- 首次挂载:localStorage 有上次会话 id → GET 消息恢复(刷新连续性)

## 5. 我拍板的调用(可推翻)

- 隐式建会话(不提供显式建会话接口;聊天第一条消息即建)
- title = 第一条 user 消息前 40 字(截断不加省略号——列表显示自然截断)
- `load_messages` 全量返回(单用户规模;不分页 YAGNI)
- 服务端压缩用**默认预算**(6000 字)——常态会话该压缩就压缩,这是真实产品行为;24 轮的放宽只用于评测场景
- 失败轮入史:assistant 侧存已累积文本或"(本轮失败)";错误信息不入库(库是历史不是日志,trace 里有)
- 无会话连接(测试/无 DB)时聊天照常工作,只是无历史无会话——与 REPL 匿名语义一致

## 6. 测试

- store 单测(tmp db):建/列/取/载/追加(首条 title 生成 + updated_at 推进)/删除级联(消息同亡)
- API:三端点往返 + 正则 404 + 不存在 404
- **ChatIn.history 移除的波及**(复核实测):`test_chat_passes_history_to_orchestrator` 删除;`test_chat_without_history_defaults_to_empty` 改为断言匿名模式(无 session_conn)收到空历史;pydantic v2 默认忽略多余字段——旧请求体带 history 静默兼容(非 422),契约破坏面只有前端
- /chat 重接线:注入 session_conn 的 TestClient——首轮空 sid → done 带 id + 库里有对;次轮带 id → **fake orchestrator 收到库加载的历史**(核心契约,服务端版);error 事件入史配对
- reducer:load_messages 整列表替换 + reset 清 sid
- 前端双绿(tsc + build)+ Playwright 全流程截图验证(两轮对话 + 切会话 + 新建)

## 6.5 杂项(复核补充)

- 现有「清空」按钮改文案为「新会话」(走 reset + 清 localStorage——与抽屉的新建同义,保留按钮为可发现性)
- /chat 重接线测试的 fake orchestrator 至少 yield 一个 delta(非退化形态)
- 视觉验证走浏览器工具(Playwright MCP,同 22b 做法),不新增 package.json 依赖

## 7. 范围

- ✅ 两表 schema、会话存储模块、三 API 端点、/chat 服务端权威历史(含压缩视图)、前端抽屉与状态改造、localStorage 收缩为单键、useHistory 删除
- ✅ 浏览器全流程真实验证(截图存档)
- ❌ 多用户/认证、会话分页/搜索、REPL 会话化、导出、跨会话记忆共享