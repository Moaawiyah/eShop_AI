"use client";

import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { actionError } from "@/lib/commerce/messages";

type ConfirmActionProps = {
  /** Trigger button text, e.g. "Cancel order". */
  label: string;
  /** Visually hidden suffix naming the target, e.g. " ORD-1". */
  target?: string;
  question: string;
  confirmLabel: string;
  keepLabel: string;
  pendingLabel: string;
  onConfirm: () => Promise<void>;
};

/**
 * Inline confirmation instead of `window.confirm`: the question takes focus,
 * Escape or "keep" returns focus to the trigger, and failures are announced.
 */
export function ConfirmAction({
  label,
  target,
  question,
  confirmLabel,
  keepLabel,
  pendingLabel,
  onConfirm,
}: ConfirmActionProps) {
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const prompt = useRef<HTMLParagraphElement>(null);
  const lock = useRef(false);

  const restoreFocus = useRef(false);

  // The trigger and the question swap places: move focus after each swap.
  useEffect(() => {
    if (open) prompt.current?.focus();
    else if (restoreFocus.current) trigger.current?.focus();
    restoreFocus.current = false;
  }, [open]);

  function close(): void {
    restoreFocus.current = true;
    setOpen(false);
    setError(null);
  }

  async function confirm(): Promise<void> {
    if (lock.current) return;
    lock.current = true;
    setPending(true);
    setError(null);
    try {
      await onConfirm();
      setOpen(false);
    } catch (failure) {
      setError(actionError(failure));
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

  if (!open) {
    return (
      <Button
        ref={trigger}
        type="button"
        variant="destructive"
        size="lg"
        onClick={() => setOpen(true)}
      >
        {label}
        {target ? (
          <>
            {" "}
            <span className="sr-only">{target}</span>
          </>
        ) : null}
      </Button>
    );
  }
  return (
    <div
      role="group"
      aria-label={question}
      onKeyDown={(event) => event.key === "Escape" && !pending && close()}
      className="rounded-xl border border-destructive/40 bg-destructive/5 p-4"
    >
      <p
        ref={prompt}
        tabIndex={-1}
        className="text-sm font-medium outline-none"
      >
        {question}
      </p>
      <div role="alert" className="mt-2 text-sm font-medium text-destructive">
        {error}
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button
          type="button"
          size="lg"
          disabled={pending}
          aria-busy={pending}
          onClick={() => void confirm()}
        >
          {pending ? pendingLabel : confirmLabel}
        </Button>
        <Button
          type="button"
          variant="outline"
          size="lg"
          disabled={pending}
          onClick={close}
        >
          {keepLabel}
        </Button>
      </div>
    </div>
  );
}
