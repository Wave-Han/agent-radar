/** Chat hook: POST /chat, stream SSE into the reducer, pair into history. */

import { useCallback, useReducer, useRef } from "react";
import { parseSSEStream } from "../api/sse";
import { chatReducer, initialState } from "./chatReducer";
import { useHistory } from "./useHistory";
import type { ReadableStreamDefaultReader } from "./useChatStreamTypes";

export function useChat() {
  const [state, dispatch] = useReducer(chatReducer, undefined, initialState);
  const history = useHistory();
  const inFlight = useRef(false);

  const send = useCallback(
    async (text: string): Promise<void> => {
      const message = text.trim();
      if (!message || inFlight.current) {
        return;
      }
      inFlight.current = true;
      dispatch({ type: "user", text: message });
      let assistant = "";
      let errored: { message?: string; traceId?: string } | undefined;
      try {
        const resp = await fetch("/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            message,
            history: history.snapshot(),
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
            assistant += ev.content;
            dispatch({ type: "delta", content: ev.content });
          } else if (ev.type === "tool") {
            dispatch({ type: "tool", name: ev.name });
          } else if (ev.type === "error") {
            errored = { message: ev.message, traceId: ev.trace_id };
          } else if (ev.type === "done") {
            dispatch({ type: "done", traceId: ev.trace_id });
          }
        }
        if (errored) {
          dispatch({ type: "error" });
        }
        history.appendPair(message, assistant || (errored ? "(本轮失败)" : ""));
      } catch {
        dispatch({ type: "fetch_fail" });
        // Mid-stream interruption: pair the partial answer so history
        // stays aligned (the reducer marked the draft failed).
        if (assistant) {
          history.appendPair(message, assistant);
        }
      } finally {
        inFlight.current = false;
      }
    },
    [history],
  );

  const clear = useCallback(() => {
    // Guard: resetting mid-stream would orphan the running turn (ghost
    // bubble from the next delta + history rewritten at stream end).
    if (inFlight.current) {
      return;
    }
    // Clear BOTH storage and visible bubbles — clearing storage alone left
    // the screen showing context the model could no longer see.
    history.clear();
    dispatch({ type: "reset" });
  }, [history]);

  return {
    messages: state.messages,
    streaming: state.streaming,
    send,
    clear,
  };
}