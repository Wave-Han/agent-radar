/** Parse an SSE body stream ("data: {json}\n\n" blocks + "[DONE]") into
 * ChatEvents — resilient to chunks splitting mid-block (Review Focus 1). */

import type { ChatEvent } from "./types";

export async function* parseSSEStream(
  reader: ReadableStreamDefaultReader<Uint8Array>,
): AsyncGenerator<ChatEvent> {
  const decoder = new TextDecoder();
  let buf = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      break;
    }
    buf += decoder.decode(value, { stream: true });
    let sep: number;
    while ((sep = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, sep);
      buf = buf.slice(sep + 2);
      const ev = parseBlock(block);
      if (ev) {
        yield ev;
      }
    }
  }
}

function parseBlock(block: string): ChatEvent | null {
  for (const line of block.split("\n")) {
    if (!line.startsWith("data:")) {
      continue;
    }
    const payload = line.slice(5).trim();
    if (payload === "[DONE]") {
      return null;
    }
    try {
      return JSON.parse(payload) as ChatEvent;
    } catch {
      return null;
    }
  }
  return null;
}
