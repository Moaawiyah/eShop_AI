import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import {
  assistantProduct,
  assistantReply,
  fakeTransport,
  problem,
} from "@/lib/assistant/test-fixtures";

import { AssistantChat } from "./assistant-chat";

const box = () => screen.getByLabelText("Ask the shopping assistant");

async function ask(user: ReturnType<typeof userEvent.setup>, text: string) {
  await user.type(box(), `${text}{Enter}`);
}

describe("AssistantChat", () => {
  it("says that the replies come from a mock while the assistant is on", () => {
    const transport = fakeTransport(assistantReply());
    const { unmount } = render(<AssistantChat transport={transport} />);
    expect(screen.getByText(/built-in mock/)).toBeInTheDocument();
    unmount();

    render(<AssistantChat transport={transport} assistantEnabled={false} />);
    expect(screen.queryByText(/built-in mock/)).not.toBeInTheDocument();
  });

  it("shows the empty state with starter questions that send when picked", async () => {
    const transport = fakeTransport(assistantReply());
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);

    const starters = screen.getByRole("list", { name: "Suggested questions" });
    await user.click(within(starters).getAllByRole("button")[0]!);

    expect(transport.send).toHaveBeenCalledWith(
      expect.objectContaining({
        conversationId: null,
        message: "I need a laptop for video editing under $1,500",
      }),
    );
    expect(await screen.findByText(/two laptops/)).toBeInTheDocument();
  });

  it("renders cards from the products field with formatted prices and availability categories", async () => {
    const transport = fakeTransport(assistantReply());
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);
    await ask(user, "laptop");

    const list = await screen.findByRole("list", {
      name: "Recommended products",
    });
    const cards = within(list).getAllByRole("article");
    expect(cards).toHaveLength(2);
    expect(within(cards[0]!).getByText("$1,299.99")).toBeInTheDocument();
    expect(within(cards[1]!).getByText("$1,399.00")).toBeInTheDocument();
    expect(
      within(cards[0]!).getByRole("link", { name: "Lumora Slate 14 Laptop" }),
    ).toHaveAttribute("href", "/p/lumora-slate-14-laptop");
    expect(within(cards[0]!).getByText("In stock")).toBeInTheDocument();
    expect(
      screen.getByText(/colour-accurate display for editing/),
    ).toBeInTheDocument();
  });

  it("never takes a card price from the message text", async () => {
    const transport = fakeTransport(
      assistantReply({
        message: "The Lumora is only $1.00 today, a bargain at $9,999.",
      }),
    );
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);
    await ask(user, "laptop");

    const cards = within(
      await screen.findByRole("list", { name: "Recommended products" }),
    ).getAllByRole("article");
    for (const card of cards) {
      expect(card).not.toHaveTextContent("$1.00");
      expect(card).not.toHaveTextContent("$9,999");
    }
    expect(within(cards[0]!).getByText("$1,299.99")).toBeInTheDocument();
  });

  it("shows HTML in a message as text and creates no elements", async () => {
    const transport = fakeTransport(
      assistantReply({
        message: '<img src=x onerror="alert(1)"><b>bold</b>',
        products: [],
      }),
    );
    const user = userEvent.setup();
    const { container } = render(<AssistantChat transport={transport} />);
    await ask(user, "<script>alert(1)</script>");

    expect(
      await screen.findByText('<img src=x onerror="alert(1)"><b>bold</b>'),
    ).toBeInTheDocument();
    expect(screen.getByText("<script>alert(1)</script>")).toBeInTheDocument();
    expect(container.querySelector("img[onerror], b, script")).toBeNull();
  });

  it("sends a follow-up in the same conversation", async () => {
    const transport = fakeTransport(
      assistantReply({ suggestions: ["Compare them"] }),
      assistantReply({ message: "The Vexel is lighter." }),
    );
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);
    await ask(user, "laptop");
    await user.click(
      await screen.findByRole("button", { name: "Compare them" }),
    );

    await screen.findByText("The Vexel is lighter.");
    expect(transport.send).toHaveBeenLastCalledWith(
      expect.objectContaining({
        conversationId: "c-1",
        message: "Compare them",
      }),
    );
  });

  it("shows the keyword-search banner with a search link and still shows cards", async () => {
    const transport = fakeTransport(
      assistantReply({
        mode: "keyword_fallback",
        fallback_reason: "provider_unavailable",
        notice: "The assistant is unavailable, so this is a keyword search.",
      }),
    );
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);
    await ask(user, "laptop & case");

    expect(
      await screen.findByText(/unavailable, so this is a keyword search/),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Search the catalog" }),
    ).toHaveAttribute("href", "/search?q=laptop%20%26%20case");
    expect(screen.getAllByRole("article")).toHaveLength(2);
  });

  it("styles refusal and no-match replies without product cards", async () => {
    const transport = fakeTransport(
      assistantReply({
        mode: "refusal",
        message: "I can only help with shopping.",
        products: [],
      }),
      assistantReply({
        mode: "no_match",
        message: "Nothing matched.",
        products: [],
      }),
    );
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);
    await ask(user, "hack");
    expect(
      await screen.findByText("I can only help with shopping."),
    ).toBeInTheDocument();
    await ask(user, "tv");
    expect(await screen.findByText("Nothing matched.")).toBeInTheDocument();
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
  });

  it.each([
    [90000, null, "Budget: from $900.00"],
    [50000, 90000, "Budget: $500.00 to $900.00"],
    [null, 90000, "Budget: up to $900.00"],
  ])("states the applied price limits (%s to %s)", async (min, max, label) => {
    const transport = fakeTransport(
      assistantReply({ min_budget_cents: min, budget_cents: max }),
    );
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);
    await user.type(screen.getByRole("textbox"), "a laptop{Enter}");
    expect(await screen.findByText(label)).toBeInTheDocument();
  });

  it("shows the budget and a comparison table with differing rows marked", async () => {
    const transport = fakeTransport(
      assistantReply({
        intent: "compare",
        budget_cents: 150000,
        comparison: {
          slugs: ["lumora-slate-14-laptop", "vexel-strider-15-laptop"],
          rows: [
            {
              key: "ram",
              name: "Memory",
              unit: "GB",
              cells: ["16", "32"],
              differs: true,
            },
            {
              key: "os",
              name: "Operating system",
              unit: null,
              cells: ["Linux", null],
              differs: false,
            },
          ],
        },
      }),
    );
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);
    await ask(user, "compare");

    expect(
      await screen.findByText("Budget: up to $1,500.00"),
    ).toBeInTheDocument();
    const table = screen.getByRole("table");
    expect(
      within(table).getByRole("columnheader", {
        name: "Vexel Strider 15 Laptop",
      }),
    ).toBeInTheDocument();
    expect(within(table).getByText("differs")).toBeInTheDocument();
    expect(within(table).getByText("Not specified")).toBeInTheDocument();
  });

  it("links Compare these to the compare page for the recommended products", async () => {
    const transport = fakeTransport(assistantReply());
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);
    await ask(user, "laptop");

    expect(
      await screen.findByRole("link", { name: "Compare these" }),
    ).toHaveAttribute(
      "href",
      "/compare?products=lumora-slate-14-laptop,vexel-strider-15-laptop",
    );
  });

  it("offers no compare action for a single product", async () => {
    const transport = fakeTransport(
      assistantReply({ products: [assistantProduct()] }),
    );
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);
    await ask(user, "laptop");
    await screen.findByRole("article");
    expect(
      screen.queryByRole("link", { name: "Compare these" }),
    ).not.toBeInTheDocument();
  });

  it("shows a loading indicator while waiting and an error with retry", async () => {
    const transport = fakeTransport(problem(500), assistantReply());
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);
    await ask(user, "laptop");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("could not answer right now");
    await user.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/two laptops/)).toBeInTheDocument();
    // The retry resends the same text without duplicating the user message.
    expect(screen.getAllByText("laptop")).toHaveLength(1);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows the typing indicator until the reply arrives", async () => {
    let finish: (value: ReturnType<typeof assistantReply>) => void = () => {};
    const transport = fakeTransport();
    transport.send.mockReturnValueOnce(
      new Promise((resolve) => (finish = resolve)),
    );
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);
    await ask(user, "laptop");

    expect(
      await screen.findByText("The assistant is typing…"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send message" })).toBeDisabled();
    finish(assistantReply());
    await screen.findByText(/two laptops/);
    expect(
      screen.queryByText("The assistant is typing…"),
    ).not.toBeInTheDocument();
  });

  it("shows the Retry-After wait for a 429 and enables retry after it", async () => {
    const transport = fakeTransport(problem(429, 2), assistantReply());
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);
    await ask(user, "laptop");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "Please wait 2 seconds before trying again.",
    );
    const retry = within(alert).getByRole("button", { name: "Try again" });
    expect(retry).toBeDisabled();
    await waitFor(() => expect(retry).toBeEnabled(), { timeout: 4000 });
    expect(alert).toHaveTextContent("You can try again now.");
  });

  it.each([
    [409, "parallel messages collided (conversation_busy)"],
    [503, "the assistant was busy (assistant_busy)"],
  ])(
    "keeps the conversation and offers a retry of the same message when %i: %s",
    async (status) => {
      const transport = fakeTransport(
        assistantReply({ conversation_id: "c-1" }),
        problem(status),
        assistantReply({ conversation_id: "c-1", message: "Second answer." }),
      );
      const user = userEvent.setup();
      render(<AssistantChat transport={transport} />);
      await ask(user, "laptop");
      await screen.findByText(/two laptops/);

      await ask(user, "and a mouse");
      const alert = await screen.findByRole("alert");
      expect(alert).toHaveTextContent("Please try again.");
      expect(screen.getByText(/two laptops/)).toBeInTheDocument(); // history kept
      await user.click(
        within(alert).getByRole("button", { name: "Try again" }),
      );

      expect(await screen.findByText("Second answer.")).toBeInTheDocument();
      expect(transport.send).toHaveBeenLastCalledWith(
        expect.objectContaining({
          conversationId: "c-1", // not a new conversation
          message: "and a mouse", // the same message, sent once more
        }),
      );
    },
  );

  it("starts a new conversation transparently when the old one expired (404)", async () => {
    const transport = fakeTransport(
      assistantReply({ conversation_id: "c-old" }),
      problem(404),
      assistantReply({
        conversation_id: "c-new",
        message: "Fresh start answer.",
      }),
    );
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);
    await ask(user, "laptop");
    await screen.findByText(/two laptops/);
    await ask(user, "and a mouse");

    expect(await screen.findByText("Fresh start answer.")).toBeInTheDocument();
    expect(
      screen.getByText(/conversation expired, so this is a new one/),
    ).toBeInTheDocument();
    expect(transport.send).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({ conversationId: "c-old" }),
    );
    expect(transport.send).toHaveBeenNthCalledWith(
      3,
      expect.objectContaining({ conversationId: null }),
    );
  });

  it("resets the conversation: calls DELETE and returns to the empty state", async () => {
    const transport = fakeTransport(assistantReply());
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);
    await ask(user, "laptop");
    await screen.findByText(/two laptops/);

    await user.click(screen.getByRole("button", { name: "New conversation" }));

    expect(transport.reset).toHaveBeenCalledWith("c-1");
    expect(
      await screen.findByRole("list", { name: "Suggested questions" }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/two laptops/)).not.toBeInTheDocument();
    expect(box()).toHaveFocus();
  });

  it("keeps the conversation and offers a retry when the reset fails with 503", async () => {
    const transport = fakeTransport(assistantReply());
    transport.reset.mockRejectedValueOnce(problem(503));
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);
    await ask(user, "laptop");
    await screen.findByText(/two laptops/);

    await user.click(screen.getByRole("button", { name: "New conversation" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("could not be reset right now");
    expect(screen.getByText(/two laptops/)).toBeInTheDocument();

    await user.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(transport.reset).toHaveBeenCalledTimes(2);
    expect(
      await screen.findByRole("list", { name: "Suggested questions" }),
    ).toBeInTheDocument();
  });

  it("shows the rate-limit wait when the reset is limited (429)", async () => {
    const transport = fakeTransport(assistantReply());
    transport.reset.mockRejectedValueOnce(problem(429, 30));
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);
    await ask(user, "laptop");
    await screen.findByText(/two laptops/);

    await user.click(screen.getByRole("button", { name: "New conversation" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Please wait 30 seconds",
    );
    expect(screen.getByText(/two laptops/)).toBeInTheDocument();
  });

  it("treats a 404 on reset as done", async () => {
    const transport = fakeTransport(assistantReply());
    transport.reset.mockRejectedValueOnce(problem(404));
    const user = userEvent.setup();
    render(<AssistantChat transport={transport} />);
    await ask(user, "laptop");
    await screen.findByText(/two laptops/);
    await user.click(screen.getByRole("button", { name: "New conversation" }));
    expect(
      await screen.findByRole("list", { name: "Suggested questions" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("notes that answers are keyword searches while the flag is off", () => {
    render(
      <AssistantChat assistantEnabled={false} transport={fakeTransport()} />,
    );
    expect(
      screen.getByText(/The AI assistant is switched off/),
    ).toBeInTheDocument();
  });

  it("announces the conversation in a polite live region", () => {
    render(<AssistantChat transport={fakeTransport()} />);
    expect(screen.getByRole("log", { name: "Conversation" })).toHaveAttribute(
      "aria-live",
      "polite",
    );
  });
});
