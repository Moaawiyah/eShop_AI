import { connection } from "next/server";

/**
 * Liveness and readiness of this server, for the container health check and Kubernetes probes
 * (SHOP-086). It deliberately depends on nothing: with the backend down the frontend must stay up
 * to serve its error pages, and a restart would not repair the backend. No page is rendered.
 */
export async function GET(): Promise<Response> {
  // Answered per request: without this, Next would prerender the answer at build time.
  await connection();
  return Response.json(
    { status: "ok" },
    { headers: { "Cache-Control": "no-store" } },
  );
}
