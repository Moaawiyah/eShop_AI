import "server-only";

import { AsyncLocalStorage } from "node:async_hooks";
import { subscribe } from "node:diagnostics_channel";
import type { Socket } from "node:net";

/**
 * How far a backend read got, from the diagnostics channels of Node and of its `fetch`:
 * `queued` (no connection yet), `lookup` (resolving the name), `connect`, `answer` (sent as far
 * as this process can tell, waiting for the headers). Reading the body follows the headers.
 */
export type ReadTrace = {
  phase: "queued" | "lookup" | "connect" | "answer";
  /** False when the last attempt went out on a kept-alive connection. */
  newConnection: boolean;
  repeated: boolean;
};

const traces = new AsyncLocalStorage<ReadTrace>();
/** Events of a kept-alive connection run in the context of the read that opened it. */
const byRequest = new WeakMap<object, ReadTrace>();

subscribe("undici:request:create", (message) => {
  const trace = traces.getStore();
  if (!trace) return;
  byRequest.set((message as { request: object }).request, trace);
  trace.phase = "queued";
  trace.newConnection = false;
});

subscribe("net.client.socket", (message) => {
  const trace = traces.getStore();
  if (!trace) return;
  const { socket } = message as { socket: Socket };
  trace.phase = "lookup";
  trace.newConnection = true;
  // An IP address needs no lookup and has no such event, but is `connecting` all the same.
  socket.on("lookup", (error: Error | null) => {
    if (!error && trace.phase === "lookup") trace.phase = "connect";
  });
});

subscribe("undici:client:sendHeaders", (message) => {
  const trace = byRequest.get((message as { request: object }).request);
  if (trace) trace.phase = "answer";
});

/** Runs a read and records its progress in `trace`. */
export function traceRead<T>(
  trace: ReadTrace,
  read: () => Promise<T>,
): Promise<T> {
  return traces.run(trace, read);
}

export const newTrace = (): ReadTrace => ({
  phase: "queued",
  newConnection: false,
  repeated: false,
});

/** Notes that the current read, if it is traced, is sent a second time. */
export function markRepeated(): void {
  const trace = traces.getStore();
  if (trace) trace.repeated = true;
}
