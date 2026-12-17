import { describe, expect, it } from "vitest";

import {
  createSseParser,
  MAX_EVENT_CHARS,
  StreamProtocolError,
  type SseMessage,
} from "./sse";

const WIRE =
  'event: status\ndata: {"stage":"searching"}\n\n: keep-alive\n\nevent: message\ndata: {"text":"hello"}\n\n';
const EXPECTED: SseMessage[] = [
  { event: "status", data: '{"stage":"searching"}' },
  { event: "message", data: '{"text":"hello"}' },
];

function parseAll(chunks: string[]): SseMessage[] {
  const parser = createSseParser();
  return chunks.flatMap((chunk) => parser.feed(chunk));
}

describe("SSE parser", () => {
  it("parses events delivered in one piece, ignoring heartbeat comments", () => {
    expect(parseAll([WIRE])).toEqual(EXPECTED);
  });

  it("gives the same events however the stream is split, even byte by byte", () => {
    expect(parseAll([...WIRE])).toEqual(EXPECTED);
    for (let cut = 1; cut < WIRE.length; cut += 1) {
      expect(parseAll([WIRE.slice(0, cut), WIRE.slice(cut)])).toEqual(EXPECTED);
    }
  });

  it("delivers an event only when its blank line has arrived", () => {
    const parser = createSseParser();
    expect(parser.feed('event: message\ndata: {"text":"a"}\n')).toEqual([]);
    expect(parser.feed("\n")).toEqual([
      { event: "message", data: '{"text":"a"}' },
    ]);
  });

  it("joins several data lines with a newline", () => {
    expect(
      parseAll(["event: x\ndata: first\ndata: second\ndata:\ndata: last\n\n"]),
    ).toEqual([{ event: "x", data: "first\nsecond\n\nlast" }]);
  });

  it("accepts LF, CRLF and CR line ends, also when CRLF is split between chunks", () => {
    const events = [{ event: "a", data: "1" }];
    expect(parseAll(["event: a\r\ndata: 1\r\n\r\n"])).toEqual(events);
    // A final lone CR waits for the next chunk (it could be half of a CRLF).
    expect(parseAll(["event: a\rdata: 1\r\r", ": next\n"])).toEqual(events);
    expect(parseAll(["event: a\r", "\ndata: 1\r", "\n\r", "\n"])).toEqual(
      events,
    );
  });

  it("strips one space after the colon, no more", () => {
    expect(parseAll(["event:a\ndata:  two spaces\n\n"])).toEqual([
      { event: "a", data: " two spaces" },
    ]);
  });

  it("names an event without `event:` `message`, and ignores id, retry and unknown fields", () => {
    expect(parseAll(["id: 7\nretry: 100\nfoo: bar\ndata: x\n\n"])).toEqual([
      { event: "message", data: "x" },
    ]);
  });

  it("drops an event without data and one the stream ended in the middle of", () => {
    expect(parseAll(["event: empty\n\n", "event: cut\ndata: partial"])).toEqual(
      [],
    );
  });

  it("keeps non-ASCII text intact", () => {
    expect(parseAll(['data: {"text":"café ☃ 😀"}\n\n'])[0]?.data).toBe(
      '{"text":"café ☃ 😀"}',
    );
  });

  it("refuses an event that grows without end", () => {
    const parser = createSseParser();
    expect(() =>
      parser.feed(`data: ${"x".repeat(MAX_EVENT_CHARS + 1)}`),
    ).toThrow(StreamProtocolError);
    const lines = createSseParser();
    const line = `data: ${"y".repeat(1000)}\n`;
    expect(() => {
      for (let i = 0; i < MAX_EVENT_CHARS / 1000 + 5; i += 1) lines.feed(line);
    }).toThrow(StreamProtocolError);
  });
});
