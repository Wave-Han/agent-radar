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
