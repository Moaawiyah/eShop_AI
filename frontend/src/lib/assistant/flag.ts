import "server-only";

import { serverApi } from "@/lib/api/server-client";

export type AssistantFlags = {
  /** `null` means it could not be read; callers treat that as "off" for navigation. */
  assistant: boolean | null;
  /** Streamed answers; any failure to read it means the plain reply. */
  streaming: boolean;
};

/** The public `ai_assistant` and `ai_assistant_streaming` flags, in one request. */
export async function loadAssistantFlags(): Promise<AssistantFlags> {
  try {
    const flags = await serverApi.get("/api/v1/config/public-flags");
    return {
      assistant: flags.ai_assistant,
      streaming: flags.ai_assistant_streaming,
    };
  } catch {
    return { assistant: null, streaming: false };
  }
}

/** The public `ai_assistant` flag alone (navigation entry points). */
export async function loadAssistantFlag(): Promise<boolean | null> {
  return (await loadAssistantFlags()).assistant;
}
