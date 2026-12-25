"""Extension point for work that follows a successful sign-in (auth must not import its users).

A hook receives the signed-in user's ID and the `id_hash` of the guest session that was
replaced. The composition root registers hooks (for example the cart merge, SHOP-036).
A hook may open its own database session: the request holds no connection while hooks run.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

SignInHook = Callable[[int, str], Awaitable[None]]

# Runs when a session ends (sign-out, or replaced at sign-in); receives the session's `id_hash`.
# Other modules use it to forget data bound to the session (for example AI conversations).
SessionEndHook = Callable[[str], Awaitable[None]]
