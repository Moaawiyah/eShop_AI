import type {
  AssistantComparison,
  AssistantProduct,
  AssistantReply,
  StreamEvent,
  StreamStage,
} from "./models";
import { StreamProtocolError, type SseMessage } from "./sse";

const STAGES: readonly StreamStage[] = [
  "understanding",
  "searching",
  "comparing",
  "writing",
];
const MODES = ["assistant", "keyword_fallback", "refusal", "no_match"];
const AVAILABILITY = ["in_stock", "low_stock", "out_of_stock"];

type Obj = Record<string, unknown>;

function obj(value: unknown): Obj | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Obj)
    : null;
}
const str = (value: unknown): value is string => typeof value === "string";
const num = (value: unknown): value is number =>
  typeof value === "number" && Number.isFinite(value);
const nullable = (check: (v: unknown) => boolean, value: unknown) =>
  value === null || check(value);
const strings = (value: unknown): value is string[] =>
  Array.isArray(value) && value.every(str);

function isProduct(value: unknown): value is AssistantProduct {
  const p = obj(value);
  return (
    p !== null &&
    num(p.product_id) &&
    str(p.slug) &&
    str(p.name) &&
    str(p.brand) &&
    str(p.category_slug) &&
    num(p.price_cents) &&
    nullable(num, p.list_price_cents) &&
    AVAILABILITY.includes(p.availability as string) &&
    nullable(str, p.image_url) &&
    nullable(num, p.rating_average) &&
    num(p.rating_count) &&
    nullable(str, p.reason)
  );
}

function isComparison(value: unknown): value is AssistantComparison {
  const c = obj(value);
  return (
    c !== null &&
    strings(c.slugs) &&
    Array.isArray(c.rows) &&
    c.rows.every((row) => {
      const r = obj(row);
      return (
        r !== null &&
        str(r.key) &&
        str(r.name) &&
        nullable(str, r.unit) &&
        Array.isArray(r.cells) &&
        r.cells.every((cell) => nullable(str, cell)) &&
        typeof r.differs === "boolean"
      );
    })
  );
}

function isReply(value: unknown): value is AssistantReply {
  const r = obj(value);
  return (
    r !== null &&
    str(r.conversation_id) &&
    MODES.includes(r.mode as string) &&
    str(r.message) &&
    Array.isArray(r.products) &&
    r.products.every(isProduct) &&
    nullable(isComparison, r.comparison) &&
    nullable(str, r.notice) &&
    nullable(str, r.fallback_reason) &&
    nullable(num, r.budget_cents) &&
    nullable(num, r.min_budget_cents) &&
    strings(r.suggestions)
  );
}

function valid(event: string, data: Obj | null): boolean {
  if (data === null && event !== "done") return false;
  switch (event) {
    case "status":
      return STAGES.includes(data?.stage as StreamStage);
    case "products":
      return Array.isArray(data?.products) && data.products.every(isProduct);
    case "comparison":
      return isComparison(data?.comparison);
    case "message":
      return str(data?.text);
    case "error":
      return str(data?.code);
    default:
      return false;
  }
}

/**
 * A known event with a checked payload, or null for an event name this client
 * does not know (ignored, so the server can add events). A known event with a
 * malformed payload is a protocol error: nothing unchecked is ever rendered.
 */
export function parseStreamEvent(message: SseMessage): StreamEvent | null {
  const known = [
    "status",
    "products",
    "comparison",
    "message",
    "error",
    "done",
  ];
  if (!known.includes(message.event)) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(message.data);
  } catch {
    throw new StreamProtocolError("bad JSON");
  }
  const ok =
    message.event === "done"
      ? isReply(parsed)
      : valid(message.event, obj(parsed));
  if (!ok) throw new StreamProtocolError(`bad ${message.event} event`);
  return { event: message.event, data: parsed } as StreamEvent;
}
