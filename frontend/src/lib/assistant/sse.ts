/** Incremental parser for `text/event-stream` (WHATWG HTML, "Server-sent events"). */

export type SseMessage = { event: string; data: string };

/** The stream is not what the protocol allows; callers treat it as a failure. */
export class StreamProtocolError extends Error {
  constructor(reason: string) {
    super(`Invalid event stream (${reason})`);
    this.name = "StreamProtocolError";
  }
}

/** One event (all its lines) larger than this is refused: no unbounded buffers. */
export const MAX_EVENT_CHARS = 256 * 1024;
const LINE_END = /\r\n|\n|\r/g;

/**
 * Feed decoded text in any chunking; complete events come back. Comments
 * (`:` lines, the heartbeats) and fields other than `event` and `data` are
 * ignored; several `data` lines join with a newline. An event the stream ends
 * in the middle of is never delivered.
 */
export function createSseParser() {
  let buffer = "";
  let event = "";
  let data: string[] = [];
  let size = 0;

  function line(text: string, out: SseMessage[]): void {
    size += text.length;
    if (size > MAX_EVENT_CHARS)
      throw new StreamProtocolError("event too large");
    if (text === "") {
      if (data.length > 0)
        out.push({ event: event || "message", data: data.join("\n") });
      event = "";
      data = [];
      size = 0;
      return;
    }
    if (text.startsWith(":")) return;
    const colon = text.indexOf(":");
    const field = colon === -1 ? text : text.slice(0, colon);
    let value = colon === -1 ? "" : text.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
  }

  return {
    feed(chunk: string): SseMessage[] {
      buffer += chunk;
      const out: SseMessage[] = [];
      let position = 0;
      LINE_END.lastIndex = 0;
      for (;;) {
        LINE_END.lastIndex = position;
        const match = LINE_END.exec(buffer);
        if (match === null) break;
        // A trailing CR may be the first half of a CRLF split across chunks.
        if (match[0] === "\r" && match.index + 1 === buffer.length) break;
        line(buffer.slice(position, match.index), out);
        position = match.index + match[0].length;
      }
      buffer = buffer.slice(position);
      if (buffer.length + size > MAX_EVENT_CHARS) {
        throw new StreamProtocolError("event too large");
      }
      return out;
    },
  };
}
