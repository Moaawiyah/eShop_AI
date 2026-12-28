import { createServer, type RequestListener } from "node:http";
import type { AddressInfo, Socket } from "node:net";

/**
 * Test support: a real backend on a real socket that can close a kept-alive connection at the
 * moment the next request arrives on it, as a backend that is shutting down does.
 */
export async function startTestBackend() {
  const requests: {
    method: string;
    id: string | undefined;
    reused: boolean;
  }[] = [];
  const used = new WeakSet<Socket>();
  const open = new Set<Socket>();
  const ok: RequestListener = (_, response) => {
    response.writeHead(200, { "content-type": "application/json" });
    response.end('{"items":[]}');
  };
  const state = { handler: ok };
  const server = createServer((request, response) => {
    const { socket, method = "" } = request;
    const id = request.headers["x-request-id"] as string | undefined;
    requests.push({ method, id, reused: used.has(socket) });
    used.add(socket);
    // The body is read first, so the close is about the answer and not about unread data.
    request.resume();
    request.on("end", () => state.handler(request, response));
  });
  server.on("connection", (socket) => {
    open.add(socket);
    socket.on("close", () => open.delete(socket));
  });
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  return {
    url: `http://127.0.0.1:${(server.address() as AddressInfo).port}`,
    requests,
    ok,
    /** Replaces the answer to every following request. */
    use: (handler: RequestListener) => void (state.handler = handler),
    /** Closes the connections of the next `count` requests unanswered, then answers again. */
    closeNext(count: number, delayMs = 0) {
      let left = count;
      state.handler = (request, response) => {
        if (left-- <= 0) return ok(request, response);
        setTimeout(() => request.socket.destroy(), delayMs);
      };
    },
    /** Lets `fetch` return an answered connection to its pool, so the next request reuses it. */
    settle: () => new Promise<void>((done) => setTimeout(done, 20)),
    /** Every connection at once, the idle ones too: the end of a backend process. */
    closeAll: () => open.forEach((socket) => socket.destroy()),
    async stop() {
      server.closeAllConnections();
      await new Promise((done) => server.close(done));
    },
  };
}

export type TestBackend = Awaited<ReturnType<typeof startTestBackend>>;
