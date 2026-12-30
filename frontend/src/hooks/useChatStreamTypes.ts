/** Minimal structural type for the reader parseSSEStream consumes
 * (avoids importing DOM lib types in node-mode tests). */

export type ReadResult<T> =
  | { done: true; value: undefined }
  | { done: false; value: T };

export type ReadableStreamDefaultReader<T> = {
  readonly closed: Promise<undefined>;
  read(): Promise<ReadResult<T>>;
  releaseLock(): void;
  cancel(reason?: unknown): Promise<void>;
};