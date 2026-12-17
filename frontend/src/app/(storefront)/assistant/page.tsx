import type { Metadata } from "next";

import { AssistantChat } from "@/components/assistant/assistant-chat";
import { loadAssistantFlags } from "@/lib/assistant/flag";

export const metadata: Metadata = { title: "Shopping assistant" };

export default async function AssistantPage() {
  const { assistant, streaming } = await loadAssistantFlags();
  return (
    <div className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <AssistantChat
        assistantEnabled={assistant !== false}
        streaming={assistant === true && streaming}
      />
    </div>
  );
}
