import { Link } from "react-router-dom";
import type { ChatMessage } from "../hooks/chatReducer";
import { RouteBadge } from "./RouteBadge";

interface ChatBubbleProps {
  message: ChatMessage;
}

export function ChatBubble({ message }: ChatBubbleProps) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-lg rounded-br-none border border-border bg-surface-2 px-4 py-2 text-text">
          {message.content}
        </div>
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-center gap-2">
        <span className="font-mono text-xs text-accent">AgentRadar</span>
        {message.dim && <RouteBadge dim={message.dim} />}
      </div>
      <div
        className={`max-w-[85%] whitespace-pre-wrap rounded-lg rounded-tl-none border px-4 py-2 ${
          message.failed
            ? "border-down/40 bg-down/5 text-down"
            : "border-border bg-surface text-text"
        }`}
      >
        {message.content}
      </div>
      {message.failed && message.error && (
        <div className="max-w-[85%] rounded-lg border border-down/40 bg-down/5 px-4 py-2 font-mono text-xs text-down">
          ⚠ {message.error}
        </div>
      )}
      {message.tools && message.tools.length > 0 && (
        <div className="font-mono text-xs text-text-dim">
          工具: {message.tools.join(", ")}
        </div>
      )}
      {message.traceId && (
        <Link
          className="font-mono text-xs text-accent hover:underline"
          to={`/traces?id=${message.traceId}`}
        >
          [trace {message.traceId.slice(0, 8)}]
        </Link>
      )}
    </div>
  );
}