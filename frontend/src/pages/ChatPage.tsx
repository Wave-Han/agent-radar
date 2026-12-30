import { useEffect, useRef, useState } from "react";
import { useChat } from "../hooks/useChat";
import { ChatBubble } from "../components/ChatBubble";
import { postBrief } from "../api/client";

export function ChatPage() {
  const { messages, streaming, send, clear } = useChat();
  const listRef = useRef<HTMLDivElement>(null);

  // Auto-scroll: streaming tokens arriving below the fold are invisible
  // without this — the product's core content is long answers.
  useEffect(() => {
    const el = listRef.current;
    (el && (el.scrollTop = el.scrollHeight));
  }, [messages]);
  const [draft, setDraft] = useState("");
  const [brief, setBrief] = useState<string | null>(null);
  const [briefBusy, setBriefBusy] = useState(false);

  const submit = async () => {
    const text = draft.trim();
    if (!text) {
      return;
    }
    setDraft("");
    await send(text);
  };

  const loadBrief = async () => {
    setBriefBusy(true);
    try {
      setBrief(await postBrief());
    } catch {
      setBrief("周报生成失败,请重试。");
    } finally {
      setBriefBusy(false);
    }
  };

  return (
    <div className="mx-auto flex h-[calc(100vh-64px)] max-w-3xl flex-col">
      <div ref={listRef} className="flex-1 space-y-4 overflow-y-auto px-4 py-6">
        {messages.length === 0 && (
          <div className="mt-16 text-center font-mono text-sm text-text-dim">
            提问开始,例如:「LangChain 和 AutoGen 哪个更值得学?」
          </div>
        )}
        {messages.map((m, i) => (
          <ChatBubble key={i} message={m} />
        ))}
        {streaming &&
          messages.at(-1)?.role !== "assistant" && (
            <div className="font-mono text-xs text-text-dim">思考中…</div>
          )}
      </div>

      {brief && (
        <div className="mx-4 mb-2 max-h-56 overflow-y-auto whitespace-pre-wrap rounded-lg border border-border bg-surface px-4 py-3 font-mono text-xs text-text">
          {brief}
        </div>
      )}

      <div className="border-t border-border px-4 py-3">
        <div className="flex items-stretch gap-2">
          <input
            className="flex-1 rounded-md border border-border bg-surface px-3 py-2 font-mono text-sm text-text outline-none focus:border-accent"
            placeholder="提问,如:现在做 AI agent 该重点学什么?"
            value={draft}
            disabled={streaming}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                void submit();
              }
            }}
          />
          <button
            className="rounded-md border border-accent/50 bg-accent/10 px-4 py-2 font-mono text-sm text-accent transition-colors hover:bg-accent/20 disabled:opacity-50"
            disabled={streaming || !draft.trim()}
            onClick={() => void submit()}
          >
            发送
          </button>
          <button
            className="rounded-md border border-border bg-surface px-3 py-2 font-mono text-sm text-text-dim transition-colors hover:border-accent hover:text-accent disabled:opacity-50"
            disabled={briefBusy}
            onClick={() => void loadBrief()}
          >
            {briefBusy ? "生成中…" : "周报"}
          </button>
          <button
            className="rounded-md border border-border bg-surface px-3 py-2 font-mono text-sm text-text-dim transition-colors hover:border-down hover:text-down disabled:opacity-50"
            disabled={streaming}
            onClick={clear}
            title="清空会话历史"
          >
            清空
          </button>
        </div>
      </div>
    </div>
  );
}