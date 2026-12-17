import type { AssistantReply, StreamProgress } from "./models";
import type { AssistantFailure } from "./failure";

export type ChatEntry =
  | { id: number; kind: "user"; text: string }
  | {
      id: number;
      kind: "assistant";
      reply: AssistantReply;
      /** The question this answers; used for the keyword-search link. */
      query: string;
    }
  /** Local notices such as "conversation expired". Plain text. */
  | { id: number; kind: "notice"; text: string };

export type ChatError = AssistantFailure & {
  /** The message to resend on retry (empty for a failed reset). */
  text: string;
  /** What retry repeats: sending the message (default) or the reset. */
  action?: "reset";
};

export type ChatState = {
  entries: readonly ChatEntry[];
  loading: boolean;
  /** What a streamed turn has delivered so far (null when nothing has arrived). */
  progress: StreamProgress | null;
  error: ChatError | null;
};

export const INITIAL_CHAT_STATE: ChatState = {
  entries: [],
  loading: false,
  progress: null,
  error: null,
};
