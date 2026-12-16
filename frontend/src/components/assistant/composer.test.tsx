import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { MAX_MESSAGE_LENGTH } from "@/lib/assistant/limits";

import { Composer } from "./composer";

const box = () => screen.getByLabelText("Ask the shopping assistant");

describe("Composer", () => {
  it("sends with Enter and clears the draft", async () => {
    const onSend = vi.fn().mockReturnValue(true);
    const user = userEvent.setup();
    render(<Composer onSend={onSend} />);
    await user.type(box(), "a laptop{Enter}");
    expect(onSend).toHaveBeenCalledWith("a laptop");
    expect(box()).toHaveValue("");
  });

  it("inserts a newline with Shift+Enter instead of sending", async () => {
    const onSend = vi.fn().mockReturnValue(true);
    const user = userEvent.setup();
    render(<Composer onSend={onSend} />);
    await user.type(box(), "one{Shift>}{Enter}{/Shift}two");
    expect(onSend).not.toHaveBeenCalled();
    expect(box()).toHaveValue("one\ntwo");
  });

  it("does not send an empty or whitespace-only message", async () => {
    const onSend = vi.fn().mockReturnValue(true);
    const user = userEvent.setup();
    render(<Composer onSend={onSend} />);
    expect(screen.getByRole("button", { name: "Send message" })).toBeDisabled();
    await user.type(box(), "   {Enter}");
    expect(onSend).not.toHaveBeenCalled();
  });

  it("keeps the draft when the message was not accepted", async () => {
    const onSend = vi.fn().mockReturnValue(false);
    const user = userEvent.setup();
    render(<Composer onSend={onSend} />);
    await user.type(box(), "hello{Enter}");
    expect(box()).toHaveValue("hello");
  });

  it("does not send while disabled", async () => {
    const onSend = vi.fn().mockReturnValue(true);
    const user = userEvent.setup();
    render(<Composer onSend={onSend} disabled />);
    await user.type(box(), "hello{Enter}");
    expect(onSend).not.toHaveBeenCalled();
  });

  it("limits the message to 2,000 characters and counts them", () => {
    render(<Composer onSend={vi.fn()} />);
    expect(box()).toHaveAttribute("maxlength", String(MAX_MESSAGE_LENGTH));
    fireEvent.change(box(), { target: { value: "a".repeat(1_950) } });
    expect(screen.getByText("1950 / 2000")).toBeInTheDocument();
    expect(screen.getAllByText("50 characters left.").length).toBeGreaterThan(
      0,
    );
    fireEvent.change(box(), { target: { value: "a".repeat(2_000) } });
    expect(screen.getByText("Character limit reached.")).toBeInTheDocument();
  });

  it("describes the keyboard shortcuts and the counter for assistive technology", () => {
    render(<Composer onSend={vi.fn()} />);
    expect(box()).toHaveAccessibleDescription(
      /Enter to send.*0 characters left/,
    );
  });
});
