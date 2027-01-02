import { useEffect, useRef, useState } from "react";
import { useChat } from "../hooks/useChat";
import { ChatBubble } from "../components/ChatBubble";
import { postBrief } from "../api/client";
import type { SessionSummary } from "../api/client";

export function ChatPage() {
  const {
    sessionId, messages, streaming,
    send, loadMessages, newSession, removeSession, listSessions,
  } = useChat();
  const listRef = useRef<HTMLDivElement>(null);

  // Auto-scroll: streaming tokens arriving below the fold are invisible
  // without this — the product's core content is long answers.
  useEffect(() => {
    const el = listRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [messages]);
  const [draft, setDraft] = useState("");
  const [brief, setBrief] = useState<string | null>(null);
  const [briefBusy, setBriefBusy] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  // Derived from the first user bubble — the same 40-char rule the
  // backend uses for titles; no manual syncing, no stale closures.
  const currentTitle = messages[0]?.content?.slice(0, 40) ?? "";

  const submit = async () => {
    const text = draft.trim();
    if (!text) {
      return;
    }
    setDraft("");
    setDrawerOpen(false);  // the drawer competes with streaming for state
    await send(text);
    // Unconditional refresh: a NEW session's first turn is exactly when
    // the list needs the fresh row (the old `if (sessionId)` closure
    // read the pre-send value and skipped it).
    void listSessions().then(setSessions).catch(() => undefined);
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

  const openDrawer = async () => {
    setDrawerOpen(true);
    try {
      setSessions(await listSessions());
    } catch {
      setSessions([]);
    }
  };

  const switchSession = async (id: string) => {
    // Guarded mid-stream (loadMessages returns null): stay put.
    const session = await loadMessages(id);
    if (session) {
      setDrawerOpen(false);
    }
  };

  const refreshAfterDelete = async (id: string) => {
    await removeSession(id);
    setSessions(await listSessions().catch(() => []));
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

      {drawerOpen && (
        <div className="mx-4 mb-2 max-h-64 overflow-y-auto rounded-lg border border-border bg-surface px-4 py-3">
          <div className="mb-2 flex items-center justify-between">
            <span className="font-mono text-xs text-text-dim">会话历史</span>
            <button
              className="font-mono text-xs text-accent hover:underline"
              onClick={() => setDrawerOpen(false)}
            >
              收起
            </button>
          </div>
          {sessions.length === 0 && (
            <div className="py-2 text-center font-mono text-xs text-text-dim">
              暂无历史会话
            </div>
          )}
          <div className="space-y-1">
            {sessions.map((s) => (
              <div
                key={s.id}
                className="flex items-center justify-between gap-2 rounded border border-border bg-bg px-3 py-2"
              >
                <button
                  className="flex-1 truncate text-left font-mono text-xs text-text hover:text-accent"
                  onClick={() => void switchSession(s.id)}
                  title={s.title}
                >
                  {s.title || "(无标题)"}
                </button>
                <span className="font-mono text-xs text-text-dim">
                  {s.updated_at}
                </span>
                <button
                  className="font-mono text-xs text-text-dim hover:text-down"
                  onClick={() => void refreshAfterDelete(s.id)}
                  title="删除会话"
                >
                  删除
                </button>
              </div>
            ))}
          </div>
          <button
            className="mt-2 w-full rounded border border-accent/50 bg-accent/10 px-3 py-2 font-mono text-xs text-accent transition-colors hover:bg-accent/20"
            onClick={() => {
              if (streaming) {
                return;  // newSession itself no-ops mid-stream
              }
              newSession();
              setDrawerOpen(false);
            }}
          >
            + 新会话
          </button>
        </div>
      )}

      <div className="border-t border-border px-4 py-3">
        {currentTitle && (
          <div className="mb-2 truncate font-mono text-xs text-text-dim">
            当前会话:{currentTitle}
          </div>
        )}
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
            className="rounded-md border border-border bg-surface px-3 py-2 font-mono text-sm text-text-dim transition-colors hover:border-accent hover:text-accent disabled:opacity-50"
            disabled={streaming}
            onClick={() => void openDrawer()}
            title="会话列表"
          >
            会话
          </button>
          <button
            className="rounded-md border border-border bg-surface px-3 py-2 font-mono text-sm text-text-dim transition-colors hover:border-down hover:text-down disabled:opacity-50"
            disabled={streaming}
            onClick={() => {
              newSession();
            }}
            title="开始新会话"
          >
            新会话
          </button>
        </div>
      </div>
    </div>
  );
}