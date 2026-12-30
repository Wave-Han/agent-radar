import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import type { Trace, TraceListItem } from "../api/types";
import { getTrace, getTraces } from "../api/client";
import { EventTree } from "../components/EventTree";

function formatStart(epoch: number): string {
  const date = new Date(epoch * 1000);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleString("zh-CN");
}

function TraceDetail({ traceId }: { traceId: string }) {
  const [trace, setTrace] = useState<Trace | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    setTrace(null);
    setFailed(false);
    getTrace(traceId)
      .then((t) => alive && setTrace(t))
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, [traceId]);

  if (failed) {
    return (
      <div className="mt-4 font-mono text-sm text-down">
        trace {traceId} 加载失败(文件不存在或损坏)
      </div>
    );
  }
  if (!trace) {
    return (
      <div className="mt-4 font-mono text-sm text-text-dim">加载中…</div>
    );
  }
  return (
    <div className="mt-4 space-y-3">
      <div className="flex items-baseline gap-4 font-mono text-xs text-text-dim">
        <span className="text-accent">{trace.name}</span>
        <span>{trace.duration_ms}ms</span>
        <span>{trace.events.length} events</span>
      </div>
      <EventTree events={trace.events} />
    </div>
  );
}

export function TracesPage() {
  const [traces, setTraces] = useState<TraceListItem[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [params, setParams] = useSearchParams();
  const selected = params.get("id");

  useEffect(() => {
    let alive = true;
    getTraces()
      .then((items) => alive && setTraces(items))
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, []);

  if (failed) {
    return (
      <div className="px-6 py-6 font-mono text-sm text-down">
        trace 列表加载失败 — 先运行一次对话生成 trace(本地默认目录 traces/)
      </div>
    );
  }
  if (!traces) {
    return <div className="px-6 py-6 font-mono text-sm text-text-dim">加载中…</div>;
  }

  return (
    <div className="mx-auto max-w-4xl px-6 py-6">
      <h2 className="font-mono text-base text-text">运行追踪(traces)</h2>
      {traces.length === 0 && (
        <div className="mt-4 font-mono text-sm text-text-dim">
          暂无记录 — 在聊天页发起一次对话后,这里会出现完整事件树。
        </div>
      )}
      <div className="mt-4 space-y-1">
        {traces.map((t) => (
          <button
            key={t.trace_id}
            className={`block w-full rounded border px-3 py-2 text-left font-mono text-xs transition-colors ${
              selected === t.trace_id
                ? "border-accent/50 bg-surface-2"
                : "border-border bg-surface hover:border-accent/40 hover:bg-surface-2"
            }`}
            onClick={() =>
              setParams(selected === t.trace_id ? {} : { id: t.trace_id })
            }
          >
            <span className="text-accent">{t.name}</span>
            <span className="ml-2 text-text-dim">
              {formatStart(t.started_at)}
            </span>
            <span className="ml-2 text-text-dim">{t.summary}</span>
          </button>
        ))}
      </div>
      {selected && <TraceDetail traceId={selected} />}
    </div>
  );
}