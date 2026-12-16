"""Internal SDK and integration layer (ADR-0003, ARCHITECTURE section 4).

Adapter conventions (every capability follows them):

* A capability is a sub-package `integrations/<capability>/` with a `port.py` (a typed
  `Protocol`), typed models, at least one deterministic mock/fake (the default for local
  development and tests) and real adapters. Consumers import the port only.
* Adapters are selected by configuration in `registry.py`; they are built once in the
  composition root (`app.bootstrap_integrations`) and closed on shutdown.
* All outbound HTTP uses the one shared `http.client.HttpClient`: explicit timeouts, size
  cap, SSRF guard, bounded retries, and an `OutboundPolicy` check before every request
  (denied by default). Adapters never create their own client or open sockets.
* Failures are translated to `errors.IntegrationError` subclasses (transient, permanent,
  policy-denied); provider exceptions and SDK types never leave the adapter.
* Responses are untrusted: validate with Pydantic, bound sizes, never log secrets or bodies.
* Every adapter of a port passes the shared contract suite in `tests/integrations/`.
* Layering: this package may import `app.core`, `app.database` and `app.platform`, never
  `app.modules` or `app.api`; the API layer reaches it only through the application state.
"""
