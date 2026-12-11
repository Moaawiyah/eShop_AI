import {
  dayStart,
  first,
  nextDayStart,
  positiveInt,
  validDay,
  type RawParams,
} from "./query-params";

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

/** The API's query: `from` inclusive and `to` exclusive, both UTC. */
export function toApiQuery(query: AuditQuery) {
  return {
    actor_id: query.actorId,
    action: query.action,
    target_type: query.targetType,
    target_id: query.targetId,
    from: query.from ? dayStart(query.from) : undefined,
    to: query.to ? nextDayStart(query.to) : undefined,
    page: query.page,
    page_size: 25,
  };
}
