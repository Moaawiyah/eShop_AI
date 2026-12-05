import type { paths } from "./schema";

export type ApiPath = keyof paths;

/** Paths that define a GET operation, derived from the generated schema. */
export type PathsWithGet = {
  [P in ApiPath]: paths[P] extends { get: object } ? P : never;
}[ApiPath];

type GetOperation<P extends PathsWithGet> = paths[P] extends { get: infer Op }
  ? Op
  : never;

type Responses<P extends PathsWithGet> =
  GetOperation<P> extends { responses: infer R } ? R : never;

type JsonBody<R> = R extends { content: { "application/json": infer B } }
  ? B
  : never;

/** Statuses (with a JSON body) documented for a GET operation. */
export type DocumentedStatus<P extends PathsWithGet> = {
  [S in keyof Responses<P>]: S extends number
    ? Responses<P>[S] extends { content: { "application/json": unknown } }
      ? S
      : never
    : never;
}[keyof Responses<P>];

/** JSON body of the 200 response. */
export type GetResponse<P extends PathsWithGet> = JsonBody<
  Responses<P> extends { 200: infer R } ? R : never
>;

/** A response with a documented status and its typed body. */
export type ApiResult<P extends PathsWithGet, S extends DocumentedStatus<P>> = {
  [K in S]: {
    status: K;
    ok: K extends 200 ? true : false;
    data: JsonBody<K extends keyof Responses<P> ? Responses<P>[K] : never>;
  };
}[S];

type OperationParameters<P extends PathsWithGet> =
  GetOperation<P> extends { parameters: infer Q } ? Q : never;

/** Path parameters of a GET operation (`never` when it has none). */
export type PathParams<P extends PathsWithGet> =
  OperationParameters<P> extends { path: infer X } ? NonNullable<X> : never;

/** Query parameters of a GET operation (`never` when it has none). */
export type QueryParams<P extends PathsWithGet> =
  OperationParameters<P> extends { query?: infer X } ? NonNullable<X> : never;

/**
 * Dynamic attribute filters (`attr.<key>`, `.min`, `.max`) depend on the
 * category's schema, so the OpenAPI document cannot list them.
 */
export type AttributeQuery = {
  [name: `attr.${string}`]: string | readonly string[] | undefined;
};

/** An object with no keys: assignable to `T` only when all of `T` is optional. */
type NoKeys = Record<never, never>;

type PathRequest<P extends PathsWithGet> = [PathParams<P>] extends [never]
  ? { path?: undefined }
  : { path: PathParams<P> };

type QueryRequest<P extends PathsWithGet> = [QueryParams<P>] extends [never]
  ? { query?: undefined }
  : NoKeys extends QueryParams<P>
    ? { query?: QueryParams<P> & AttributeQuery }
    : { query: QueryParams<P> & AttributeQuery };

/** Options of a typed GET: path and query parameters come from the schema. */
export type GetRequest<P extends PathsWithGet> = RequestOptions &
  PathRequest<P> &
  QueryRequest<P>;

/** The request argument is optional only when nothing in it is required. */
export type GetArgs<P extends PathsWithGet> =
  NoKeys extends GetRequest<P>
    ? [request?: GetRequest<P>]
    : [request: GetRequest<P>];


type MaybeToken = string | null | undefined;

export type CsrfTokenProvider = () => MaybeToken | Promise<MaybeToken>;

/** Discards any cached CSRF token and fetches a new one. */
export type CsrfTokenRefresher = () => Promise<MaybeToken>;

export type RequestOptions = {
  signal?: AbortSignal;
  /** Overrides the client's default timeout (milliseconds). */
  timeoutMs?: number;
};
