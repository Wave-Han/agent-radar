import { alignEvals } from "../align";

import type { EvalRecord } from "../types";

function rec(cases: { question: string; passed?: boolean }[]): EvalRecord {
  return {
    id: "route-00000000-00000000000000",
    kind: "route",
    timestamp: "2026-12-30T00:00:00",
    models: {},
    thresholds: { route: 0.9 },
    accuracy: 0.5,
    passed_threshold: false,
    cases: cases.map((c) => ({ question: c.question, passed: c.passed })),
  };
}

test("regressions and improvements align by question text", () => {
  const a = rec([
    { question: "q1", passed: true },
    { question: "q2", passed: true },
  ]);
  const b = rec([
    { question: "q1", passed: false },   // regression
    { question: "q3", passed: true },     // added (q2 removed)
  ]);
  const d = alignEvals(a, b);
  expect(d.regressions.map((c) => c.question)).toEqual(["q1"]);
  expect(d.improvements).toEqual([]);
  expect(d.removed.map((c) => c.question)).toEqual(["q2"]);
  expect(d.added.map((c) => c.question)).toEqual(["q3"]);
  expect(d.accuracyChange).toBe(0);
});

test("improvements detected when FAIL turns PASS", () => {
  const d = alignEvals(
    rec([{ question: "q1", passed: false }]),
    rec([{ question: "q1", passed: true }]),
  );
  expect(d.improvements.map((c) => c.question)).toEqual(["q1"]);
  expect(d.regressions).toEqual([]);
});
