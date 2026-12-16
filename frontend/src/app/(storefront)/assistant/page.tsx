import type { Metadata } from "next";

import { AssistantChat } from "@/components/assistant/assistant-chat";
import { loadAssistantFlag } from "@/lib/assistant/flag";

export const metadata: Metadata = { title: "Shopping assistant" };

export default async function AssistantPage() {
  const enabled = await loadAssistantFlag();
  return (
    <div className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <AssistantChat assistantEnabled={enabled !== false} />
    </div>
  );
}
