import "server-only";

import { serverApi } from "@/lib/api/server-client";

/**
 * The public `ai_assistant` flag. `null` means it could not be read; callers
 * treat that as "off" for navigation entry points.
 */
export async function loadAssistantFlag(): Promise<boolean | null> {
  try {
    return (await serverApi.get("/api/v1/config/public-flags")).ai_assistant;
  } catch {
    return null;
  }
}
