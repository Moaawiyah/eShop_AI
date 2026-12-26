import { InfoIcon, SearchXIcon, ShieldAlertIcon } from "lucide-react";
import type { ReactNode, Ref } from "react";

import type { AssistantReply } from "@/lib/assistant/models";
import { formatUsd } from "@/lib/format/money";
import { cn } from "@/lib/utils";

import { FallbackBanner } from "./fallback-banner";
import { ProductRecommendations } from "./product-recommendations";
import { ReplyComparison } from "./reply-comparison";

const BUBBLE = "max-w-prose rounded-2xl px-4 py-3 text-sm leading-relaxed";

/** Message text is rendered as plain text: React escapes it, no markup is parsed. */
function Text({ children, testId }: { children: string; testId?: string }) {
  return (
    <p data-testid={testId} className="break-words whitespace-pre-wrap">
      {children}
    </p>
  );
}

export function UserMessage({ text }: { text: string }) {
  return (
    <li className="flex justify-end">
      <div className={cn(BUBBLE, "bg-primary text-primary-foreground")}>
        <span className="sr-only">You: </span>
        <Text>{text}</Text>
      </div>
    </li>
  );
}

export function NoticeMessage({ text }: { text: string }) {
  return (
    <li className="flex items-start gap-2 text-sm text-muted-foreground">
      <InfoIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <p>{text}</p>
    </li>
  );
}

function Bubble({
  reply,
  partial,
}: {
  reply: AssistantReply;
  partial: boolean;
}) {
  if (partial && reply.message === "") return null; // the cards arrive before the text
  const tone =
    reply.mode === "refusal"
      ? {
          Icon: ShieldAlertIcon,
          cls: "border border-warning-text/30 bg-warning-surface text-warning-text",
        }
      : reply.mode === "no_match"
        ? { Icon: SearchXIcon, cls: "border border-dashed bg-card" }
        : null;
  return (
    <div className={cn(BUBBLE, tone?.cls ?? "bg-muted")}>
      <span className="sr-only">Assistant: </span>
      <div className="flex items-start gap-2">
        {tone ? (
          <tone.Icon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
        ) : null}
        <Text testId={partial ? "assistant-text-partial" : "assistant-text"}>
          {reply.message}
        </Text>
      </div>
    </div>
  );
}

/** One assistant turn: text, notices, live product cards and comparison. */
/** The price limits that were applied, so a misreading is visible and can be corrected. */
function budgetLabel(min: number | null, max: number | null): string | null {
  if (min !== null && max !== null) {
    return `Budget: ${formatUsd(min)} to ${formatUsd(max)}`;
  }
  if (min !== null) return `Budget: from ${formatUsd(min)}`;
  return max !== null ? `Budget: up to ${formatUsd(max)}` : null;
}

export function AssistantMessage({
  reply,
  query,
  children,
  itemRef,
  partial = false,
}: {
  reply: AssistantReply;
  query: string;
  /** A turn still arriving: its text is not yet "the answer". */
  partial?: boolean;
  /** Lets the chat scroll the newest turn into view. */
  itemRef?: Ref<HTMLLIElement>;
  /** Rendered last, e.g. follow-up suggestions of the newest turn. */
  children?: ReactNode;
}) {
  const budget = budgetLabel(reply.min_budget_cents, reply.budget_cents);
  return (
    <li ref={itemRef} className="flex scroll-mt-24 flex-col items-start gap-3">
      <Bubble reply={reply} partial={partial} />
      {reply.mode === "keyword_fallback" ? (
        <FallbackBanner notice={reply.notice} query={query} />
      ) : reply.notice ? (
        <p className="text-sm text-muted-foreground">{reply.notice}</p>
      ) : null}
      {budget !== null ? (
        <p className="rounded-full bg-secondary px-3 py-1 text-xs font-medium text-secondary-foreground">
          {budget}
        </p>
      ) : null}
      <div className="w-full">
        <ProductRecommendations
          products={reply.products}
          compareSlugs={reply.comparison?.slugs}
        />
      </div>
      {reply.comparison ? (
        <div className="w-full">
          <ReplyComparison
            comparison={reply.comparison}
            products={reply.products}
          />
        </div>
      ) : null}
      {children}
    </li>
  );
}
