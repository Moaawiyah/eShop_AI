import "server-only";

import { serverApiForRequest } from "@/lib/api/server-client";

import {
  ERRORS_PAGE_SIZE,
  toImportsApiQuery,
  type ImportsQuery,
} from "./imports-query";

/** Authenticated import reads (the request's cookie is forwarded). */
export async function fetchImports(query: ImportsQuery) {
  return (await serverApiForRequest()).get("/api/v1/admin/imports", {
    query: toImportsApiQuery(query),
  });
}

export async function fetchImport(importId: number) {
  return (await serverApiForRequest()).get(
    "/api/v1/admin/imports/{import_id}",
    { path: { import_id: importId } },
  );
}

export async function fetchImportErrors(importId: number, page: number) {
  return (await serverApiForRequest()).get(
    "/api/v1/admin/imports/{import_id}/errors",
    {
      path: { import_id: importId },
      query: { page, page_size: ERRORS_PAGE_SIZE },
    },
  );
}
