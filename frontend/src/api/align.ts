/** Case-level eval alignment, keyed by question text (never by index). */

import type { EvalRecord } from "./types";

export interface EvalDiff {
  regressions: { question: string }[];
  improvements: { question: string }[];
  added: { question: string }[];
  removed: { question: string }[];
  accuracyChange: number;
}

export function alignEvals(a: EvalRecord, b: EvalRecord): EvalDiff {
  const aByQ = new Map(a.cases.map((c) => [c.question, c] as const));
  const bByQ = new Map(b.cases.map((c) => [c.question, c] as const));
  const regressions: { question: string }[] = [];
  const improvements: { question: string }[] = [];
  for (const [q, acase] of aByQ) {
    const bcase = bByQ.get(q);
    if (!bcase) {
      continue;
    }
    if (acase.passed && !bcase.passed) {
      regressions.push(bcase);
    } else if (!acase.passed && bcase.passed) {
      improvements.push(bcase);
    }
  }
  return {
    regressions,
    improvements,
    added: [...bByQ.keys()].filter((q) => !aByQ.has(q)).map((q) => bByQ.get(q)!),
    removed: [...aByQ.keys()]
      .filter((q) => !bByQ.has(q))
      .map((q) => aByQ.get(q)!),
    accuracyChange: b.accuracy - a.accuracy,
  };
}
