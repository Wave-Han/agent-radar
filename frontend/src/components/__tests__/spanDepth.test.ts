import { spanDepth } from "../spanDepth";

import type { TraceEvent } from "../../api/types";

function ev(
  event: string,
  span_id: string,
  parent_id: string,
  name = "",
): TraceEvent {
  return { ts: 0, event, span_id, parent_id, name, data: {} };
}

test("root events (empty parent) get depth 0", () => {
  const events = [ev("run.start", "root", "", "orchestrator.run")];
  expect(spanDepth(events, "root")).toBe(0);
});

test("depth follows the parent chain", () => {
  const events = [
    ev("run.start", "run", "", "orchestrator.run"),
    ev("route.done", "r1", "run", "route"),
    ev("expert.start", "e1", "run", "expert:jobs"),
    ev("turn.start", "t1", "e1", "turn-1"),
    ev("tool.call", "w1", "t1", "web_search"),
  ];
  expect(spanDepth(events, "w1")).toBe(3);   // run → expert → turn → tool
  expect(spanDepth(events, "t1")).toBe(2);
  expect(spanDepth(events, "e1")).toBe(1);
});

test("unknown span falls back to 0 (no crash)", () => {
  const events = [ev("run.start", "run", "")];
  expect(spanDepth(events, "ghost")).toBe(0);
});
