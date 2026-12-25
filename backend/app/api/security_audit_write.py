"""Turns one queued security event into an audit entry, in its own transaction.

Flood bound: per action and per population (back-office, or customer and anonymous), at most
`SOURCE_LIMIT` entries per client network and `TOTAL_LIMIT` in all, per fixed one-hour window.
The populations never share a budget, so customer and anonymous noise cannot use up the entries
of staff events. Four account events and `access.denied` have both, the other three actions one:
at most `13 * TOTAL_LIMIT` rows a window. The counters are in Redis, shared by all instances;
without Redis nothing is written.
A failed or skipped write is logged and changes nothing.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from app.core.context import reset_request_id, set_request_id
from app.core.security_events import CollectedEvent
from app.database.engine import Database
from app.modules.users import UsersService
from app.platform import audit
from app.platform.audit.security_rules import UNKNOWN_TARGET, AuditRule, number
from app.platform.rate_limit import RateLimiter, RateRule

SOURCE_LIMIT = 20
TOTAL_LIMIT = 100
LOOKUP_LIMIT = 30  # account lookups for refused (429) sign-ins, per network and minute
WRITE_TIMEOUT_SECONDS = 2.0
ACTOR_LABEL = "system:security"

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PendingEntry:
    rule: AuditRule
    event: CollectedEvent
    network: str
    path: str
    correlation_id: str | None


def full_template(path: str, template: str) -> str:
    """The matched route template with its router prefixes, without any path parameter value."""
    depth = template.count("/")
    return "/".join(path.split("/")[:-depth]) + template if depth else template


async def write_entry(database: Database, limiter: RateLimiter, entry: PendingEntry) -> None:
    """Never raises (except on cancellation)."""
    token = set_request_id(entry.correlation_id or "")
    try:
        async with asyncio.timeout(WRITE_TIMEOUT_SECONDS):
            await _write(database, limiter, entry)
    except Exception as error:  # the event is already in the log; details could hold data
        logger.warning("Security audit entry not written (%s)", type(error).__name__)
    finally:
        reset_request_id(token)


async def _write(database: Database, limiter: RateLimiter, entry: PendingEntry) -> None:
    rule, event = entry.rule, entry.event
    if event.name == "sign_in_locked":
        # A refused attempt costs no database work otherwise: bound the lookups it causes.
        lookups = RateRule("secaudit-lookup", LOOKUP_LIMIT, 60)
        if not (await limiter.hit(lookups, entry.network)).allowed:
            return
    async with database.session() as session:
        users = UsersService(session)
        user_id = event.account_id or number(event, rule.target)
        if event.account_email is not None:
            account = await users.get_by_email(event.account_email)
            user_id = account.id if account else None
        if rule.split_by_role:
            staff = user_id is not None and bool(await users.roles.roles_of(user_id))
        else:
            staff = rule.staff_caller or event.fields.get("is_staff") is True
        target = user_id if rule.target_type == "user" else event.fields.get(rule.target)
        if rule.split_by_role and target is None:
            target = UNKNOWN_TARGET
        if rule.target_type == "route" and isinstance(target, str):
            target = full_template(entry.path, target)
        if target is None:
            return
        budget = f"{rule.action}|{'staff' if staff else 'other'}"
        decisions = await limiter.hit_all(
            [
                (RateRule("secaudit-source", SOURCE_LIMIT, 3600), f"{budget}|{entry.network}"),
                (RateRule("secaudit-total", TOTAL_LIMIT, 3600), budget),
            ]
        )
        if not all(decision.allowed for decision in decisions):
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
