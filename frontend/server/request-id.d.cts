export declare const REQUEST_ID_HEADER: "x-request-id";
export declare const CURRENT_REQUEST_ID: symbol;
export declare function resolveRequestId(value: unknown): string;
export declare function currentRequestId(): string | null;
