import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AssistantReply, StreamProgress } from "@/lib/assistant/models";
import { eventResponse, turnWire } from "@/lib/assistant/stream-support";
import { StreamFailedError } from "@/lib/assistant/stream-transport";
import {
  assistantProduct,
  assistantReply,
} from "@/lib/assistant/test-fixtures";
import type { AssistantTransport, SendInput } from "@/lib/assistant/transport";

import { AssistantChat } from "./assistant-chat";

const box = () => screen.getByLabelText("Ask the shopping assistant");
const LAPTOP = assistantProduct();

/** The pending turn's status line (the composer has its own, outside the conversation). */
const statusLine = () =>
  within(screen.getByRole("log", { name: "Conversation" })).getByRole("status");

function progress(over: Partial<StreamProgress> = {}): StreamProgress {
  return { stage: null, text: "", products: [], comparison: null, ...over };
}

/** A transport whose turn the test drives by hand. */
function controlled() {
  const calls: SendInput[] = [];
  let finish: (reply: AssistantReply) => void = () => undefined;
  let fail: (error: unknown) => void = () => undefined;
  const transport: AssistantTransport = {
    send: vi.fn(
      (input: SendInput) =>
        new Promise<AssistantReply>((resolve, reject) => {
          calls.push(input);
          finish = resolve;
          fail = reject;
          input.signal?.addEventListener("abort", () =>
            reject(new DOMException("aborted", "AbortError")),
          );
        }),
    ),
    reset: vi.fn().mockResolvedValue(undefined),
  };
  return {
    transport,
    calls,
    push: (p: StreamProgress) => act(() => calls.at(-1)?.onProgress?.(p)),
    finish: (reply: AssistantReply) => act(() => finish(reply)),
    fail: (error: unknown) => act(() => fail(error)),
  };
}

async function ask(user: ReturnType<typeof userEvent.setup>, text: string) {
  await user.type(box(), `${text}{Enter}`);
}

afterEach(() => vi.unstubAllGlobals());

describe("streamed answer", () => {
  it("shows the stage in one polite status line and updates it only when the stage changes", async () => {
    const turn = controlled();
    const user = userEvent.setup();
    render(<AssistantChat transport={turn.transport} streaming />);
    await ask(user, "a laptop");

    // Before the first event: the generic typing status.
    expect(statusLine()).toHaveTextContent(/typing/);
    await turn.push(progress({ stage: "understanding" }));
    const status = statusLine();
    expect(status).toHaveTextContent("Understanding your request…");
    expect(
      within(screen.getByRole("log", { name: "Conversation" })).getAllByRole(
        "status",
      ),
    ).toHaveLength(1);

    const changes = vi.fn();
    new MutationObserver(changes).observe(status, {
      childList: true,
      characterData: true,
      subtree: true,
    });
    for (let n = 1; n <= 10; n += 1) {
      await turn.push(
        progress({ stage: "understanding", text: "word ".repeat(n) }),
      );
    }
    await Promise.resolve();
    expect(changes).not.toHaveBeenCalled(); // chunks never touch the live region

    await turn.push(progress({ stage: "searching" }));
    expect(statusLine()).toHaveTextContent("Searching the catalog…");
    await turn.push(progress({ stage: "comparing" }));
    expect(statusLine()).toHaveTextContent("Comparing products…");
    await turn.push(progress({ stage: "writing" }));
    expect(statusLine()).toHaveTextContent("Writing the answer…");
  });

  it("shows the partial answer as plain text in a region screen readers are not told about", async () => {
    const turn = controlled();
    const user = userEvent.setup();
    render(<AssistantChat transport={turn.transport} streaming />);
    await ask(user, "a laptop");
    await turn.push(
      progress({
        stage: "writing",
        text: "Two laptops <b>that</b> suit editing",
        products: [LAPTOP],
      }),
    );

    const partial = screen.getByRole("list", { name: "Answer in progress" });
    expect(partial).toHaveAttribute("aria-live", "off");
    expect(
      within(partial).getByText(/Two laptops <b>that<\/b>/),
    ).toBeInTheDocument();
    expect(partial.querySelector("b")).toBeNull(); // text, never markup
    const card = within(partial).getByRole("article");
    expect(within(card).getByText("$1,299.99")).toBeInTheDocument(); // from the product data
    expect(statusLine()).not.toHaveTextContent("laptops");
  });

  it("replaces the partial answer by the final reply, announced once", async () => {
    const turn = controlled();
    const user = userEvent.setup();
    render(<AssistantChat transport={turn.transport} streaming />);
    await ask(user, "a laptop");
    await turn.push(
      progress({ stage: "writing", text: "Partial", products: [LAPTOP] }),
    );
    await turn.finish(assistantReply({ message: "The final answer." }));

    expect(await screen.findByText("The final answer.")).toBeInTheDocument();
    expect(screen.queryByText("Partial")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("list", { name: "Answer in progress" }),
    ).toBeNull();
    expect(screen.queryByRole("button", { name: /Stop/ })).toBeNull();
    expect(
      screen.getAllByRole("list", { name: "Recommended products" }),
    ).toHaveLength(1);
    expect(box()).not.toBeDisabled();
  });

  it("stops with the keyboard: aborts the request, says so, and is ready for the next question", async () => {
    const turn = controlled();
    const user = userEvent.setup();
    render(<AssistantChat transport={turn.transport} streaming />);
    await ask(user, "a laptop");
    await turn.push(progress({ stage: "searching" }));

    const stop = screen.getByRole("button", { name: /Stop/ });
    stop.focus();
    expect(stop).toHaveFocus();
    await user.keyboard("{Enter}");

    expect(turn.calls[0]?.signal?.aborted).toBe(true);
    expect(screen.getByText(/You stopped this answer/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Stop/ })).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull(); // stopping is not an error
    expect(box()).toHaveFocus();

    // A reply that still arrives after Stop is not added to the conversation.
    await turn.finish(assistantReply({ message: "Too late." }));
    expect(screen.queryByText("Too late.")).not.toBeInTheDocument();

    await ask(user, "again");
    expect(turn.transport.send).toHaveBeenCalledTimes(2);
    expect(turn.calls[1]?.conversationId).toBeNull();
    await turn.finish(assistantReply({ message: "Second answer." }));
    expect(await screen.findByText("Second answer.")).toBeInTheDocument();
  });

  it("stops with the mouse and with the space key as well", async () => {
    const turn = controlled();
    const user = userEvent.setup();
    render(<AssistantChat transport={turn.transport} streaming />);
    await ask(user, "a laptop");
    await user.click(screen.getByRole("button", { name: /Stop/ }));
    expect(turn.calls[0]?.signal?.aborted).toBe(true);

    await ask(user, "again");
    screen.getByRole("button", { name: /Stop/ }).focus();
    await user.keyboard(" ");
    expect(turn.calls[1]?.signal?.aborted).toBe(true);
  });

  it("shows a retryable error when the stream fails, without the partial answer", async () => {
    const turn = controlled();
    const user = userEvent.setup();
    render(<AssistantChat transport={turn.transport} streaming />);
    await ask(user, "a laptop");
    await turn.push(
      progress({ stage: "writing", text: "Half an ans", products: [LAPTOP] }),
    );
    await turn.fail(new StreamFailedError());

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The assistant could not answer right now");
    expect(screen.queryByText(/Half an ans/)).not.toBeInTheDocument();
    expect(
      screen.queryByRole("list", { name: "Recommended products" }),
    ).toBeNull();

    await user.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(turn.calls[1]?.message).toBe("a laptop");
  });

  it("starts a new conversation while nothing is pending, and clears progress on reset", async () => {
    const turn = controlled();
    const user = userEvent.setup();
    render(<AssistantChat transport={turn.transport} streaming />);
    await ask(user, "a laptop");
    await turn.push(progress({ stage: "writing", text: "Partial" }));
    await user.click(screen.getByRole("button", { name: "New conversation" }));
    await waitFor(() =>
      expect(screen.queryByText("Partial")).not.toBeInTheDocument(),
    );
    expect(turn.calls[0]?.signal?.aborted).toBe(true);
    expect(screen.queryByRole("button", { name: /Stop/ })).toBeNull();
  });
});

describe("streaming flag", () => {
  function stubFetch(streamResponse: () => Response) {
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input);
        if (path.endsWith("/auth/csrf")) {
          return Response.json({ csrf_token: "csrf-1" });
        }
        if (path.endsWith("/messages/stream")) return streamResponse();
        expect(init?.method).toBe("POST");
        return Response.json(assistantReply({ message: "plain POST answer" }));
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }

  it("streams through the CSRF-protected API client when the flag is on", async () => {
    const reply = assistantReply({ message: "Streamed answer." });
    const fetchMock = stubFetch(() => eventResponse(turnWire(reply)));
    const user = userEvent.setup();
    render(<AssistantChat streaming />);
    await ask(user, "a laptop");

    expect(await screen.findByText("Streamed answer.")).toBeInTheDocument();
    const call = fetchMock.mock.calls.find(([path]) =>
      String(path).endsWith("/messages/stream"),
    );
    const headers = new Headers(call?.[1]?.headers);
    expect(call?.[1]?.method).toBe("POST");
    expect(headers.get("x-csrf-token")).toBe("csrf-1");
    expect(headers.get("accept")).toBe("text/event-stream");
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({
      conversation_id: null,
      message: "a laptop",
    });
  });

  it("falls back to the plain POST when the stream route is not available", async () => {
    const fetchMock = stubFetch(() =>
      Response.json(
        { code: "streaming_disabled", title: "Off", status: 404 },
        {
          status: 404,
          headers: { "Content-Type": "application/problem+json" },
        },
      ),
    );
    const user = userEvent.setup();
    render(<AssistantChat streaming />);
    await ask(user, "a laptop");

    expect(await screen.findByText("plain POST answer")).toBeInTheDocument();
    const paths = fetchMock.mock.calls.map(([path]) => String(path));
    expect(paths.filter((p) => p.endsWith("/messages/stream"))).toHaveLength(1);
    expect(paths.filter((p) => p.endsWith("/assistant/messages"))).toHaveLength(
      1,
    );
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows a retryable error, and no second request, when the stream fails with a 502", async () => {
    const fetchMock = stubFetch(
      () => new Response("Bad gateway", { status: 502 }),
    );
    const user = userEvent.setup();
    render(<AssistantChat streaming />);
    await ask(user, "a laptop");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "could not answer",
    );
    const paths = fetchMock.mock.calls.map(([path]) => String(path));
    expect(paths.some((p) => p.endsWith("/assistant/messages"))).toBe(false); // no double charge
  });

  it("uses the plain POST only when the flag is off", async () => {
    const fetchMock = stubFetch(() => eventResponse([]));
    const user = userEvent.setup();
    render(<AssistantChat />);
    await ask(user, "a laptop");

    expect(await screen.findByText("plain POST answer")).toBeInTheDocument();
    expect(
      fetchMock.mock.calls.some(([p]) =>
        String(p).endsWith("/messages/stream"),
      ),
    ).toBe(false);
  });
});
