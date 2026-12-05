import "server-only";

import { cache } from "react";

import type { Session } from "@/lib/api/models";
import { serverApiForRequest } from "@/lib/api/server-client";

/**
 * The current session, read with the request's cookie. Reading cookies makes
 * the caller dynamic: use it only inside a Suspense boundary. Deduped per request.
 */
export const getSession = cache(async (): Promise<Session> =>
  (await serverApiForRequest()).get("/api/v1/auth/session"),
);
