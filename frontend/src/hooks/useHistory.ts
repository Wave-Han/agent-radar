/** localStorage-backed conversation history (storage name agent-radar:history).
 * Sends the last CAP entries with each /chat request; pairs stay aligned. */

const STORAGE_NAME = "agent-radar:history";
const CAP = 10;

export interface HistoryEntry {
  role: "user" | "assistant";
  content: string;
}

function load(): HistoryEntry[] {
  try {
    const raw = window.localStorage.getItem(STORAGE_NAME);
    const parsed = raw ? (JSON.parse(raw) as HistoryEntry[]) : [];
    return Array.isArray(parsed) ? parsed : [];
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
  let entries: HistoryEntry[] = load();

  const snapshot = (): HistoryEntry[] => entries.slice(-CAP);
  const appendPair = (user: string, assistant: string): HistoryEntry[] => {
    const appended: HistoryEntry[] = [
      ...entries,
      { role: "user", content: user },
      { role: "assistant", content: assistant },
    ];
    entries = appended.slice(-CAP);
    save(entries);
    return entries;
  };
  const clear = (): HistoryEntry[] => {
    entries = [];
    save(entries);
    return entries;
  };
  return { snapshot, appendPair, clear };
}