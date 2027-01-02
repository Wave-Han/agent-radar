/** Typed API client for the FastAPI JSON endpoints. */

import type { EvalListItem, EvalRecord, Trace, TraceListItem } from "./types";

async function getJSON<T>(url: string): Promise<T> {
  const resp = await fetch(url);
  if (!resp.ok) {
    throw new Error(`GET ${url} → ${resp.status}`);
  }
  return resp.json() as Promise<T>;
}

export const getTraces = () => getJSON<TraceListItem[]>("/api/traces");

// ── Sessions (round 25: server-authoritative chat history) ──────────
export interface SessionSummary {
  id: string;
  title: string;
  updated_at: string;
}

export interface SessionDetail {
  session: SessionSummary & { created_at: string };
  messages: { role: string; content: string }[];
}

export const getSessions = () => getJSON<SessionSummary[]>("/api/sessions");

export async function getSession(id: string): Promise<SessionDetail> {
    return getJSON<SessionDetail>(`/api/sessions/${id}`);
}

export async function deleteSession(id: string): Promise<void> {
    const resp = await fetch(`/api/sessions/${id}`, { method: "DELETE" });
    if (!resp.ok) {
        throw new Error(`DELETE /api/sessions/${id} → ${resp.status}`);
    }
}
export const getTrace = (id: string) => getJSON<Trace>(`/api/traces/${id}`);
export const getEvals = () => getJSON<EvalListItem[]>("/api/evals");
export const getEval = (id: string) => getJSON<EvalRecord>(`/api/evals/${id}`);

export async function postBrief(): Promise<string> {
  const resp = await fetch("/brief", { method: "POST" });
  if (!resp.ok) {
    throw new Error(`POST /brief → ${resp.status}`);
  }
  const data = (await resp.json()) as { brief: string };
  return data.brief;
}
