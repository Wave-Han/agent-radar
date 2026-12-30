import { parseSSEStream } from "../sse";

import type { ChatEvent } from "../types";

function readerOf(...chunks: string[]): ReadableStreamDefaultReader<Uint8Array> {
  const enc = new TextEncoder();
  const stream = new ReadableStream({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(enc.encode(chunk));
      }
      controller.close();
    },
  });
  return stream.getReader() as ReadableStreamDefaultReader<Uint8Array>;
}

async function collect(reader: ReadableStreamDefaultReader<Uint8Array>) {
  const events: ChatEvent[] = [];
  for await (const ev of parseSSEStream(reader)) {
    events.push(ev);
  }
  return events;
}

test("parses events split across chunk boundaries", async () => {
  // Review Focus 1: the network may split a block mid-JSON.
  const events = await collect(
    readerOf(
      'data: {"type":"ro',
      'ute","dim":"jobs"}\n',
      "\n",
      'data: {"type":"delta","content":"答"}\n\n',
    ),
  );
  expect(events.map((e) => e.type)).toEqual(["route", "delta"]);
  expect((events[0] as { dim: string }).dim).toBe("jobs");
});

test("multiple blocks in one chunk and DONE termination", async () => {
  const events = await collect(
    readerOf(
      'data: {"type":"tool","name":"web_search"}\n\n',
      'data: {"type":"done","tools_used":["web_search"]}\n\n',
      "data: [DONE]\n\n",
    ),
  );
  expect(events.map((e) => e.type)).toEqual(["tool", "done"]);
  // [DONE] is a termination marker, not an event.
  expect(events.at(-1)?.type).toBe("done");
});

test("ignores malformed json lines without dying", async () => {
  const events = await collect(
    readerOf("data: not-json\n\n", 'data: {"type":"delta","content":"x"}\n\n'),
  );
  expect(events).toHaveLength(1);
});
