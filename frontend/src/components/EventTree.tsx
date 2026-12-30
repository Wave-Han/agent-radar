import { useState } from "react";
import type { TraceEvent } from "../api/types";
import { spanDepth } from "./spanDepth";

interface EventTreeProps {
  events: TraceEvent[];
}

function dataPreview(data: Record<string, unknown>): string {
  const parts = Object.entries(data)
    .slice(0, 4)
    .map(([k, v]) => `${k}=${String(v).slice(0, 80)}`);
  return parts.join("  ");
}

function EventRow({ ev, depth }: { ev: TraceEvent; depth: number }) {
  const [open, setOpen] = useState(false);
  const isToolResult = ev.event === "tool.result";
  const preview = dataPreview(ev.data);
  const hasMore = Boolean(ev.data && Object.keys(ev.data).length > 0);
  return (
    <div
      className="flex cursor-pointer items-baseline gap-2 rounded px-2 py-1 hover:bg-surface-2"
      style={{ marginLeft: `${depth * 24}px` }}
      onClick={() => hasMore && setOpen(!open)}
      role={hasMore ? "button" : undefined}
    >
      <span
        className={`font-mono text-xs ${
          ev.event === "run.done"
            ? "text-accent"
            : ev.event === "tool.call"
              ? "text-warn"
              : "text-text-dim"
        }`}
      >
        {ev.event}
      </span>
      <span className="font-mono text-xs text-text">
        {ev.name || ev.span_id}
      </span>
      {preview && !isToolResult && (
        <span className="truncate font-mono text-xs text-text-dim">
          {preview}
        </span>
      )}
      {isToolResult && (
        <span className="font-mono text-xs text-text-dim">
          {open ? "(收起)" : "(展开结果)"}
        </span>
      )}
      {open && (
        <pre className="absolute left-40 z-10 max-w-xl overflow-x-auto rounded border border-border bg-surface p-3 font-mono text-xs text-text-dim">
          {JSON.stringify(ev.data, null, 2)}
        </pre>
      )}
    </div>
  );
}

export function EventTree({ events }: EventTreeProps) {
  return (
    <div className="rounded-lg border border-border bg-surface p-3">
      {events.map((ev, i) => (
        <EventRow
          key={`${ev.span_id}-${i}`}
          ev={ev}
          depth={spanDepth(events, ev.span_id)}
        />
      ))}
    </div>
  );
}