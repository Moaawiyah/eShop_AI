import "server-only";

import { serverApiForRequest } from "@/lib/api/server-client";

import {
  DUPLICATES_PAGE_SIZE,
  ERRORS_PAGE_SIZE,
  toImportsApiQuery,
  type ImportsQuery,
} from "./imports-query";

/** Authenticated import reads (the request's cookie is forwarded). */
export async function fetchImports(query: ImportsQuery, pageSize?: number) {
  return (await serverApiForRequest()).get("/api/v1/admin/imports", {
    query: {
      ...toImportsApiQuery(query),
      ...(pageSize ? { page_size: pageSize } : {}),
    },
  });
}

export async function fetchImport(importId: number) {
  return (await serverApiForRequest()).get(
    "/api/v1/admin/imports/{import_id}",
    { path: { import_id: importId } },
  );
}

export async function fetchDuplicates(importId: number, page: number) {
  return (await serverApiForRequest()).get(
    "/api/v1/admin/imports/{import_id}/duplicates",
    {
      path: { import_id: importId },
      query: { page, page_size: DUPLICATES_PAGE_SIZE },
    },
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
