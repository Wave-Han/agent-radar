/** Pure reducer for the chat page: SSE events + fetch failures mapped to
 * an append-only message list with a draft assistant message. */

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  dim?: string;      // routing badge (assistant)
  tools?: string[];  // tool call trace (assistant)
  traceId?: string;  // trace detail link (assistant)
  failed?: boolean;  // error-terminal turn
  error?: string;    // server-side failure reason, when provided
}

export type ChatAction =
  | { type: "user"; text: string }
  | { type: "route"; dim: string }
  | { type: "delta"; content: string }
  | { type: "tool"; name: string }
  | { type: "done"; traceId?: string }
  | { type: "error"; message?: string; traceId?: string }
  | { type: "fetch_fail" }
  | { type: "reset" }
  | { type: "load_messages"; messages: ChatMessage[]; sessionId: string }
  | { type: "session_id"; sessionId: string };

export interface ChatState {
  messages: ChatMessage[];
  streaming: boolean;
  sessionId: string;  // round 25: bound server session
}

export function initialState(): ChatState {
  return { messages: [], streaming: false, sessionId: "" };
}

function draft(messages: ChatMessage[]): ChatMessage[] {
  const last = messages.at(-1);
  if (last && last.role === "assistant" && last.failed === undefined) {
    return messages;
  }
  return [...messages, { role: "assistant", content: "" }];
}

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case "user": {
      return {
        ...state,
        streaming: true,
        messages: [
          ...state.messages,
          { role: "user", content: action.text },
        ],
      };
    }
    case "route": {
      const messages = draft(state.messages);
      const last = messages.at(-1)!;
      return { ...state, messages: [...messages.slice(0, -1), { ...last, dim: action.dim }] };
    }
    case "delta": {
      const messages = draft(state.messages);
      const last = messages.at(-1)!;
      return {
        ...state,
        messages: [...messages.slice(0, -1), { ...last, content: last.content + action.content }],
      };
    }
    case "tool": {
      const messages = draft(state.messages);
      const last = messages.at(-1)!;
      return {
        ...state,
        messages: [
          ...messages.slice(0, -1),
          { ...last, tools: [...(last.tools ?? []), action.name] },
        ],
      };
    }
    case "done": {
      const messages = draft(state.messages);
      const last = messages.at(-1)!;
      return {
        ...state,
        streaming: false,
        messages: [
          ...messages.slice(0, -1),
          { ...last, traceId: action.traceId, failed: undefined },
        ],
      };
    }
    case "error": {
      const messages = draft(state.messages);
      const last = messages.at(-1)!;
      return {
        ...state,
        streaming: false,
        messages: [
          ...messages.slice(0, -1),
          {
            ...last,
            failed: true,
            content: last.content || "(本轮失败)",
            error: action.message,
            traceId: action.traceId ?? last.traceId,
          },
        ],
      };
    }
    case "fetch_fail": {
      // Roll back an unanswered user message (mirrors the 22a contract).
      const last = state.messages.at(-1);
      if (last && last.role === "user" && state.streaming) {
        return {
          ...state,
          streaming: false,
          messages: state.messages.slice(0, -1),
        };
      }
      // Interrupted mid-stream: keep the partial as a MARKED-FAILED turn —
      // never a silently-truncated bubble that looks complete.
      if (last && last.role === "assistant" && state.streaming) {
        return {
          ...state,
          streaming: false,
          messages: [
            ...state.messages.slice(0, -1),
            { ...last, failed: true, content: last.content || "(连接中断)" },
          ],
        };
      }
      return { ...state, streaming: false };
    }
    case "reset": {
      return initialState();
    }
    case "load_messages": {
      // Session switch: wholesale replacement — independent of the
      // draft logic (a fresh draft starts on the next turn).
      return {
        messages: action.messages,
        streaming: false,
        sessionId: action.sessionId,
      };
    }
    case "session_id": {
      return { ...state, sessionId: action.sessionId };
    }
  }
}