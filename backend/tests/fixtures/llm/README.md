# LLM adapter fixtures (SHOP-065)

Synthetic response bodies written to match the documented Anthropic Messages API shape
(message object, `usage` with cache token fields, `stop_reason`, error envelope). They were NOT
recorded from the live API: no key, no network and no paid call exists in this project
(ADR-0020). Used only with `httpx2.MockTransport`.
