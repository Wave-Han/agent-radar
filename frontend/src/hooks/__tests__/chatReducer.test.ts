import { chatReducer, initialState } from "../chatReducer";

import type { ChatMessage } from "../chatReducer";

test("user send + streaming delta builds a draft assistant message", () => {
  let s = chatReducer(initialState(), { type: "user", text: "q1" });
  s = chatReducer(s, { type: "route", dim: "jobs" });
  s = chatReducer(s, { type: "delta", content: "答" });
  s = chatReducer(s, { type: "delta", content: "案" });
  const msgs = s.messages;
  expect(msgs).toHaveLength(2);
  expect(msgs[0]).toMatchObject({ role: "user", content: "q1" });
  expect(msgs[1]).toMatchObject({ role: "assistant", content: "答案", dim: "jobs" });
  expect(s.streaming).toBe(true);
});

test("tool event tracks tool names on the draft", () => {
  let s = chatReducer(initialState(), { type: "user", text: "q" });
  s = chatReducer(s, { type: "route", dim: "trend" });
  s = chatReducer(s, { type: "tool", name: "web_search" });
  s = chatReducer(s, { type: "tool", name: "github_stats" });
  expect(s.messages[1].tools).toEqual(["web_search", "github_stats"]);
});

test("done finalizes the draft with trace id and stops streaming", () => {
  let s = chatReducer(initialState(), { type: "user", text: "q" });
  s = chatReducer(s, { type: "delta", content: "答" });
  s = chatReducer(s, { type: "done", traceId: "abcd1234-20261230000000" });
  expect(s.messages[1]).toMatchObject({
    role: "assistant",
    content: "答",
    traceId: "abcd1234-20261230000000",
  });
  expect(s.streaming).toBe(false);
});

test("error pairs the turn with fallback content", () => {
  let s = chatReducer(initialState(), { type: "user", text: "q" });
  s = chatReducer(s, { type: "error" });
  expect(s.messages[1]).toMatchObject({ role: "assistant", failed: true });
  expect(s.messages[1].content).toContain("失败");
});

test("error preserves partial content when deltas arrived", () => {
  let s = chatReducer(initialState(), { type: "user", text: "q" });
  s = chatReducer(s, { type: "delta", content: "半截答案" });
  s = chatReducer(s, { type: "error" });
  expect(s.messages[1].content).toContain("半截答案");
});

test("fetch failure rolls back the unanswered user message", () => {
  let s = chatReducer(initialState(), { type: "user", text: "倒霉的问题" });
  s = chatReducer(s, { type: "fetch_fail" });
  expect(s.messages).toHaveLength(0);
});

test("message view type is stable for history payload", () => {
  const m: ChatMessage = { role: "user", content: "x" };
  expect(m.role).toBe("user");
});


test("error carries server message and trace id (visibility contract)", () => {
  // Round-22b review finding: the SSE error terminal carries a message
  // (why: 429 / max-iterations / network) and a trace_id since round 22a —
  // silently dropping both is a never-swallow-errors violation.
  let s = chatReducer(initialState(), { type: "user", text: "q" });
  s = chatReducer(s, { type: "delta", content: "半截" });
  s = chatReducer(s, {
    type: "error",
    message: "达到最大推理轮数",
    traceId: "ab12cd34-20261230000000",
  });
  const m = s.messages[1];
  expect(m.failed).toBe(true);
  expect(m.error).toBe("达到最大推理轮数");
  expect(m.traceId).toBe("ab12cd34-20261230000000");
  expect(m.content).toContain("半截"); // partial content preserved
});


test("reset clears messages and stops streaming", () => {
  let s = chatReducer(initialState(), { type: "user", text: "q" });
  s = chatReducer(s, { type: "reset" });
  expect(s.messages).toHaveLength(0);
  expect(s.streaming).toBe(false);
});

test("fetch_fail mid-stream marks the draft failed, not a clean bubble", () => {
  // 22b deferred trio: an interrupted stream must leave a marked-failed
  // partial (never a silently-truncated bubble that looks complete).
  let s = chatReducer(initialState(), { type: "user", text: "q" });
  s = chatReducer(s, { type: "delta", content: "半截回答" });
  s = chatReducer(s, { type: "fetch_fail" });
  expect(s.messages).toHaveLength(2);
  expect(s.messages[1].failed).toBe(true);
  expect(s.messages[1].content).toContain("半截回答");
});


test("load_messages replaces the list and sets the session id", () => {
  // Round 25: session switching loads a stored conversation wholesale
  // and binds the client to that session's id.
  let s = chatReducer(initialState(), { type: "user", text: "旧消息" });
  s = chatReducer(s, {
    type: "load_messages",
    messages: [
      { role: "user", content: "会话一问" },
      { role: "assistant", content: "会话一答" },
    ],
    sessionId: "ab".repeat(16),
  });
  expect(s.sessionId).toBe("ab".repeat(16));
  expect(s.messages.map((m) => m.content)).toEqual([
    "会话一问", "会话一答",
  ]);
});

test("reset clears both messages and the session id", () => {
  let s = chatReducer(initialState(), {
    type: "load_messages",
    messages: [{ role: "user", content: "x" }],
    sessionId: "cd".repeat(16),
  });
  s = chatReducer(s, { type: "reset" });
  expect(s.messages).toHaveLength(0);
  expect(s.sessionId).toBe("");
});
