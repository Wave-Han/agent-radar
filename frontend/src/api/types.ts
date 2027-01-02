/** Backend data contracts (mirror web.py JSON shapes). */

export interface TraceEvent {
  ts: number;
  event: string;
  span_id: string;
  parent_id: string;
  name: string;
  data: Record<string, unknown>;
}

export interface Trace {
  trace_id: string;
  name: string;
  started_at: number;
  duration_ms: number;
  events: TraceEvent[];
}

export interface TraceListItem {
  trace_id: string;
  name: string;
  summary: string;
  started_at: number;
}

export interface EvalCase {
  question: string;
  passed?: boolean;
  expected?: string;
  actual?: string;
  answer_preview?: string;
  judge?: { passed: number; total: number; results?: (boolean | null)[] };
  tools_used?: string[];
  total_tokens?: number;
}

export interface EvalRecord {
  id: string;
  kind: "route" | "quality" | "multi_turn";
  timestamp: string;
  models: Record<string, string>;
  thresholds: Record<string, number>;
  accuracy: number;
  passed_threshold: boolean;
  cases: EvalCase[];
}

export interface EvalListItem {
  id: string;
  kind: string;
  timestamp: string;
  accuracy: number;
  passed_threshold?: boolean;  // verdict from the backend record
}

/** SSE events emitted by POST /chat. */
export type ChatEvent =
  | { type: "route"; dim: string }
  | { type: "delta"; content: string }
  | { type: "tool"; name: string }
  | { type: "error"; message: string; trace_id?: string;
      session_id?: string }
  | { type: "done"; tools_used: string[]; trace_id?: string;
      session_id?: string };
