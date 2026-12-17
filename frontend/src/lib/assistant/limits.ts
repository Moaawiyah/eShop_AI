/** Maximum message length accepted by the API (1 to 2,000 characters). */
export const MAX_MESSAGE_LENGTH = 2_000;

/** Shown in the empty state; each is a plain shopping question. */
export const STARTER_PROMPTS: readonly string[] = [
  "I need a laptop for video editing under $1,500",
  "Wireless noise-cancelling headphones under $300",
  "A 4K monitor for photo editing",
  "Which phones have the best battery life?",
];

/** The longest reply text the server sends (`MAX_REPLY_CHARS` of the API contract). */
export const MAX_REPLY_CHARS = 2_000;
