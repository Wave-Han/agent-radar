/** localStorage-backed conversation history (storage name agent-radar:history).
 * Sends the last CAP entries with each /chat request; pairs stay aligned.
 * Identity is STABLE across renders (useMemo) so dependent useCallbacks
 * (useChat.send) are not recreated on every keystroke. */

import { useMemo, useRef } from "react";

const STORAGE_NAME = "agent-radar:history";
const CAP = 10;

export interface HistoryEntry {
  role: "user" | "assistant";
  content: string;
}

/** Filter a stored array down to well-formed entries — corrupt-but-legal
 * JSON (wrong shapes after manual edits or schema drift) must not poison
 * every /chat request into a 422. */
export function validateEntries(
  raw: unknown,
): HistoryEntry[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  return raw.filter(
    (e): e is HistoryEntry =>
      e !== null &&
      typeof e === "object" &&
      (e.role === "user" || e.role === "assistant") &&
      typeof e.content === "string",
  );
}

function load(): HistoryEntry[] {
  try {
    const raw = window.localStorage.getItem(STORAGE_NAME);
    return raw ? validateEntries(JSON.parse(raw)) : [];
  } catch {
    return [];
  }
}

function save(entries: HistoryEntry[]): void {
  try {
    window.localStorage.setItem(STORAGE_NAME, JSON.stringify(entries));
  } catch {
    // Storage unavailable (private mode): history simply won't persist.
  }
}

export function useHistory() {
  // Cache in a ref: re-reading localStorage on every render also broke
  // the send useCallback dependency (new object identity each time).
  const ref = useRef<HistoryEntry[] | null>(null);
  if (ref.current === null) {
    ref.current = load();
  }

  // Stable API object — dispatch-per-keystroke no longer recreates send.
  return useMemo(
    () => ({
      snapshot: (): HistoryEntry[] => (ref.current ?? []).slice(-CAP),
      appendPair: (user: string, assistant: string): HistoryEntry[] => {
        const appended: HistoryEntry[] = [
          ...(ref.current ?? []),
          { role: "user", content: user },
          { role: "assistant", content: assistant },
        ];
        ref.current = appended.slice(-CAP);
        save(ref.current);
        return ref.current;
      },
      clear: (): HistoryEntry[] => {
        ref.current = [];
        save([]);
        return ref.current;
      },
    }),
    [],
  );
}