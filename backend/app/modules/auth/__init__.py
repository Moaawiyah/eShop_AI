"""Auth module: registration, sign-in/out, sessions, CSRF tokens, password policy and hashing.

Public interface for other modules (ARCHITECTURE 3.3): the dependencies
`CurrentSession` and `RequireCustomer` (`app.modules.auth.dependencies`) and
`SessionRecord`. Sessions live in Redis (ADR-0012); users are reached only
through `app.modules.users`.
"""
