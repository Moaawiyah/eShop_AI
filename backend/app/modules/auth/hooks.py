"""Extension point for work that follows a successful sign-in (auth must not import its users).

A hook receives the signed-in user's ID and the `id_hash` of the guest session that was
replaced. The composition root registers hooks (for example the cart merge, SHOP-036).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

SignInHook = Callable[[int, str], Awaitable[None]]
