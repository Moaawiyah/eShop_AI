/** Audit filters as kept in the page URL (dates are UTC calendar days). */
export type AuditQuery = {
  actorId?: number;
  action?: string;
  targetType?: string;
  targetId?: string;
  /** `YYYY-MM-DD`, inclusive. */
  from?: string;
  /** `YYYY-MM-DD`, inclusive (sent to the API as the next day, exclusive). */
  to?: string;
  page: number;
};

type RawParams = Record<string, string | string[] | undefined>;

const MAX_TEXT = 100;
const DAY = /^\d{4}-\d{2}-\d{2}$/;
const DAY_MS = 86_400_000;

function first(raw: string | string[] | undefined): string | undefined {
  const value = typeof raw === "string" ? raw : raw?.[0];
  const trimmed = value?.trim().slice(0, MAX_TEXT);
  return trimmed ? trimmed : undefined;
}

function validDay(value: string | undefined): string | undefined {
  if (value === undefined || !DAY.test(value)) return undefined;
  const time = Date.parse(`${value}T00:00:00Z`);
  return Number.isNaN(time) ||
    new Date(time).toISOString().slice(0, 10) !== value
    ? undefined
    : value;
}

function positiveInt(value: string | undefined): number | undefined {
  if (value === undefined || !/^\d{1,9}$/.test(value)) return undefined;
  const number = Number(value);
  return number >= 1 ? number : undefined;
}

/** Untrusted URL parameters in, a safe query out (invalid values are dropped). */
export function parseAuditQuery(params: RawParams): AuditQuery {
  return {
    actorId: positiveInt(first(params.actor_id)),
    action: first(params.action),
    targetType: first(params.target_type),
    targetId: first(params.target_id),
    from: validDay(first(params.from)),
    to: validDay(first(params.to)),
    page: positiveInt(first(params.page)) ?? 1,
  };
}

/** Query string (no leading `?`); empty filters are omitted. */
export function serializeAuditQuery(query: AuditQuery): string {
  const search = new URLSearchParams();
  const entries: [string, string | number | undefined][] = [
    ["actor_id", query.actorId],
    ["action", query.action],
    ["target_type", query.targetType],
    ["target_id", query.targetId],
    ["from", query.from],
    ["to", query.to],
    ["page", query.page > 1 ? query.page : undefined],
  ];
  for (const [key, value] of entries) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  return search.toString();
}

function nextDay(day: string): string {
  const time = Date.parse(`${day}T00:00:00Z`) + DAY_MS;
  return `${new Date(time).toISOString().slice(0, 10)}T00:00:00Z`;
}

/** The API's query: `from` inclusive and `to` exclusive, both UTC. */
export function toApiQuery(query: AuditQuery) {
  return {
    actor_id: query.actorId,
    action: query.action,
    target_type: query.targetType,
    target_id: query.targetId,
    from: query.from ? `${query.from}T00:00:00Z` : undefined,
    to: query.to ? nextDay(query.to) : undefined,
    page: query.page,
    page_size: 25,
  };
}
