/** Chat hook: server-authoritative sessions (round 25).
 *
 * The client sends only the current message + its session id; history
 * lives in the DB, compaction happens server-side. The done AND error
 * terminal events both carry the session id — a first-turn failure
 * must not split the session. */

import { useCallback, useEffect, useReducer, useRef } from "react";
import type { ReadableStreamDefaultReader } from "./useChatStreamTypes";
import { chatReducer, initialState } from "./chatReducer";
import type { ChatMessage } from "./chatReducer";
import {
  deleteSession, getSession, getSessions,
  type SessionSummary,
} from "../api/client";
import { parseSSEStream } from "../api/sse";

const LAST_SESSION_KEY = "agent-radar:last-session";
// Legacy client-held history key (pre round 25) — cleaned on mount.
const LEGACY_HISTORY_KEY = "agent-radar:history";

function rememberSession(sessionId: string): void {
  try {
    window.localStorage.setItem(LAST_SESSION_KEY, sessionId);
  } catch {
    // Storage unavailable: session continuity simply won't persist.
  }
}

function forgetSession(): void {
  try {
    window.localStorage.removeItem(LAST_SESSION_KEY);
  } catch {
    // best-effort
  }
}

export function useChat() {
  const [state, dispatch] = useReducer(chatReducer, undefined, initialState);
  const inFlight = useRef(false);
  // Mirror of the reducer's sessionId for send()'s closure (state inside
  // a useCallback closure goes stale between renders).
  const sessionIdRef = useRef(state.sessionId);
  useEffect(() => {
    sessionIdRef.current = state.sessionId;
  }, [state.sessionId]);

  const send = useCallback(
    async (text: string): Promise<void> => {
      const message = text.trim();
      if (!message || inFlight.current) {
        return;
      }
      inFlight.current = true;
      dispatch({ type: "user", text: message });
      let errored: { message?: string } | undefined;
      try {
        const resp = await fetch("/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            message,
            session_id: sessionIdRef.current,
          }),
        });
        if (!resp.ok || !resp.body) {
          throw new Error(`POST /chat → ${resp.status}`);
        }
        const reader = resp.body.getReader() as ReadableStreamDefaultReader<Uint8Array>;
        for await (const ev of parseSSEStream(reader)) {
          if (ev.type === "route") {
            dispatch({ type: "route", dim: ev.dim });
          } else if (ev.type === "delta") {
            dispatch({ type: "delta", content: ev.content });
          } else if (ev.type === "tool") {
            dispatch({ type: "tool", name: ev.name });
          } else if (ev.type === "error") {
            errored = { message: ev.message };
          } else if (ev.type === "done") {
            dispatch({ type: "done", traceId: ev.trace_id });
          }
          // Both terminal channels bind the session id — the server
          // heals/creates on its side and tells us which id to use.
          if ("session_id" in ev && ev.session_id) {
            dispatch({ type: "session_id", sessionId: ev.session_id });
            sessionIdRef.current = ev.session_id;
            rememberSession(ev.session_id);
          }
        }
        if (errored) {
          dispatch({ type: "error" });
        }
      } catch {
        dispatch({ type: "fetch_fail" });
      } finally {
        inFlight.current = false;
      }
    },
    [],
  );

  const loadMessages = useCallback(async (
    sessionId: string,
  ): Promise<SessionSummary | null> => {
    // Guard: switching sessions mid-stream would replace the visible
    // history under a running answer and desync the client from the
    // session the server is actually writing to.
    if (inFlight.current) {
      return null;
    }
    const { session, messages } = await getSession(sessionId);
    dispatch({
      type: "load_messages",
      messages: messages as ChatMessage[],
      sessionId: session.id,
    });
    sessionIdRef.current = session.id;
    rememberSession(session.id);
    return session;
  }, []);

  const newSession = useCallback(() => {
    // Guard: resetting mid-stream would orphan the running turn.
    if (inFlight.current) {
      return;
    }
    dispatch({ type: "reset" });
    sessionIdRef.current = "";
    forgetSession();
  }, []);

  const removeSession = useCallback(
    async (sessionId: string) => {
      // Guard: deleting the CURRENT session mid-stream orphans the
      // running turn's append (dead sid) — wait for the stream.
      if (inFlight.current && sessionIdRef.current === sessionId) {
        return;
      }
      await deleteSession(sessionId);
      if (sessionIdRef.current === sessionId) {
        // Deleted the current session: local state resets too.
        dispatch({ type: "reset" });
        sessionIdRef.current = "";
        forgetSession();
      }
    },
    [],
  );

  const listSessions = useCallback(async () => getSessions(), []);

  // First mount: heal legacy storage keys + restore the last session.
  useEffect(() => {
    try {
      window.localStorage.removeItem(LEGACY_HISTORY_KEY);
    } catch {
      // best-effort
    }
    const last = window.localStorage.getItem(LAST_SESSION_KEY);
    if (last) {
      void loadMessages(last).catch(() => forgetSession()); // stale → forget
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return {
    sessionId: state.sessionId,
    messages: state.messages,
    streaming: state.streaming,
    send,
    loadMessages,
    newSession,
    removeSession,
    listSessions,
  };
}