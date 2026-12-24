"""Writes selected security events to the audit log after the response (FR-PLAT-011).

The write happens when the application has finished the request: the response is already sent,
so it cannot change the answer or its timing (an unknown and an existing account look alike),
the refused request's rollback cannot undo it, and its pooled database connection is returned,
so no request holds two. A failed or skipped write is logged and changes nothing.

Flood bound: at most `SOURCE_LIMIT` entries per action and client network and `TOTAL_LIMIT`
per action in all, per fixed one-hour window, so at most `TOTAL_LIMIT * len(ACTIONS)` rows an
hour. The counters are in Redis, shared by all instances; without Redis nothing is written.
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import FastAPI, Request
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.security_audit_rules import RULES, AuditRule, number
from app.core.security_events import CollectedEvent, collect_security_events
from app.database.engine import Database
from app.modules.users import UsersService
from app.platform import audit
from app.platform.rate_limit import RateLimiter, RateRule
from app.platform.rate_limit_http import visitor_network

SOURCE_LIMIT = 20
TOTAL_LIMIT = 100
LOOKUP_LIMIT = 30  # account lookups for refused (429) sign-ins, per network and minute
WRITE_TIMEOUT_SECONDS = 2.0
ACTOR_LABEL = "system:security"

logger = logging.getLogger(__name__)


class SecurityAuditMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        with collect_security_events() as events:
            try:
                await self.app(scope, receive, send)
            finally:
                for event in events:
                    if rule := RULES.get(event.name):
                        await _write_safely(scope["app"], Request(scope), rule, event)


async def _write_safely(
    app: FastAPI, request: Request, rule: AuditRule, event: CollectedEvent
) -> None:
    try:
        async with asyncio.timeout(WRITE_TIMEOUT_SECONDS):
            await _write(app, request, rule, event)
    except Exception as error:  # the event is already in the log; details could hold data
        logger.warning("Security audit entry not written (%s)", type(error).__name__)


def full_template(path: str, template: str) -> str:
    """The matched route template with its router prefixes, without any path parameter value."""
    depth = template.count("/")
    return "/".join(path.split("/")[:-depth]) + template if depth else template


async def _write(app: FastAPI, request: Request, rule: AuditRule, event: CollectedEvent) -> None:
    database: Database = app.state.database
    limiter: RateLimiter = app.state.rate_limiter
    network = visitor_network(request)
    if event.name == "sign_in_locked" and event.account_email is not None:
        # A refused sign-in costs no database work otherwise: bound the lookups it causes.
        lookups = RateRule("secaudit-lookup", LOOKUP_LIMIT, 60)
        if not (await limiter.hit(lookups, network)).allowed:
            return
    async with database.session() as session:
        users = UsersService(session)
        user_id = number(event, rule.target)
        if event.account_email is not None:
            account = await users.get_by_email(event.account_email)
            user_id = account.id if account else None
        if rule.staff_only and (user_id is None or not await users.roles.roles_of(user_id)):
            return
        target = user_id if rule.target_type == "user" else event.fields.get(rule.target)
        if rule.target_type == "route" and isinstance(target, str):
            target = full_template(request.url.path, target)
        if target is None:
            return
        budgets = await limiter.hit_all(
            [
                (RateRule("secaudit-source", SOURCE_LIMIT, 3600), f"{rule.action}|{network}"),
                (RateRule("secaudit-total", TOTAL_LIMIT, 3600), rule.action),
            ]
        )
        if not all(budget.allowed for budget in budgets):
            logger.warning("Security audit entry suppressed: hourly budget used up")
            return
        actor_id = number(event, rule.actor)
        actor = (
            audit.AuditActor.system(ACTOR_LABEL)
            if actor_id is None
            else audit.AuditActor.user(actor_id)
        )
        changes = {
            name: {"after": event.fields[name]} for name in rule.details if name in event.fields
        }
        await audit.record(session, actor, rule.action, rule.target_type, str(target), changes)
        await session.commit()
