/** Compute the span depth of an event from the parent chain
 * (root spans have empty parent_id → depth 0). */

import type { TraceEvent } from "../api/types";

export function spanDepth(events: TraceEvent[], spanId: string): number {
  const bySpan = new Map(events.map((e) => [e.span_id, e] as const));
  let current = bySpan.get(spanId);
  let depth = 0;
  // Guard against cycles / unknown spans: walk at most events.length steps.
  const limit = events.length + 1;
  for (let i = 0; current && current.parent_id && i < limit; i++) {
    current = bySpan.get(current.parent_id);
    if (current) {
      depth += 1;
    } else {
      break;
    }
  }
  return depth;
}