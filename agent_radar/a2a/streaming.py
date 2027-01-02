"""Sync-to-async stream bridge (round 26).

The orchestrator's run_stream is a SYNC generator (network calls inside
each next()); A2A executors are async. Iterating it directly inside the
executor would freeze the event loop per chunk (the 22c lesson in its
streaming form). A producer thread feeds an asyncio.Queue via
call_soon_threadsafe; the async side yields items in order, re-raises
producer errors, and stops on the sentinel.

The producer thread is daemon=True: it only affects interpreter-exit
behavior. On client disconnect the SDK cancels the async side, but the
sync generator keeps running to natural exhaustion (same property as
the batch to_thread path — accepted boundary, same as round 22c)."""

import asyncio
import threading
from collections.abc import AsyncIterator, Generator


def bridge_sync_stream(sync_gen: Generator) -> AsyncIterator:
    """Bridge a sync generator into an async one (order preserved)."""

    async def _consumer() -> AsyncIterator:
        running_loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()

        def _put(kind: str, item: object = None) -> None:
            # During interpreter shutdown the loop may already be closed:
            # call_soon_threadsafe raises RuntimeError, which must not
            # cascade through except/finally into orphan excepthook
            # traces (round-26 review finding #2).
            try:
                running_loop.call_soon_threadsafe(
                    queue.put_nowait, (kind, item))
            except RuntimeError:
                pass  # loop closed mid-shutdown: nothing to deliver to

        def produce() -> None:
            try:
                for item in sync_gen:
                    _put("item", item)
            except Exception as e:  # noqa: BLE001 - surfaced on async side
                _put("error", e)
            finally:
                _put("done", None)

        threading.Thread(target=produce, daemon=True).start()
        while True:
            kind, item = await queue.get()
            if kind == "item":
                yield item
            elif kind == "error":
                raise item
            else:
                break

    return _consumer()