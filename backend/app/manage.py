"""Operator commands (SHOP-040): `uv run python -m app.manage <command>` from backend/.

    create-admin --email ADDRESS --display-name NAME   create an administrator account
    grant-role   --email ADDRESS --role administrator  grant a back-office role

The password of `create-admin` comes from the `ESHOP_ADMIN_PASSWORD` environment variable or
an interactive hidden prompt, never from the command line (it would leak into the process list
and shell history). The password policy applies; an existing email is refused. Both commands
write an audit entry with the system actor `system:cli`, run as the application role, and
refuse staging and production unless `--confirm-shared-environment` is passed. Composition
level, like `bootstrap.py` and `seed.py`.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import logging
import os
import sys
from collections.abc import Sequence

from pydantic import TypeAdapter, ValidationError
from redis.exceptions import RedisError

from app.core.logging import configure_logging
from app.core.permissions import Role, parse_role
from app.core.settings import SHARED_ENVIRONMENTS, Settings, get_settings
from app.database.engine import Database
from app.database.redis import RedisStore
from app.modules.admin.audit_actions import AuditAction
from app.modules.admin.session_cleanup import SESSION_CLEANUP_SECONDS
from app.modules.auth.password_policy import VIOLATION_MESSAGES, check_password
from app.modules.auth.passwords import PasswordService
from app.modules.auth.schemas import DisplayName
from app.modules.auth.sessions import SessionStore
from app.modules.users import UsersService, normalize_email
from app.platform import audit

logger = logging.getLogger(__name__)

PASSWORD_VARIABLE = "ESHOP_ADMIN_PASSWORD"  # noqa: S105 - the variable's name, not a secret
EXIT_REFUSED = 1
EXIT_INVALID = 2
CLI_ACTOR = audit.AuditActor.system("cli")


def refusal_reason(settings: Settings, *, confirmed: bool) -> str | None:
    """Shared environments (staging, production) need an explicit confirmation."""
    if settings.app_env in SHARED_ENVIRONMENTS and not confirmed:
        return (
            f"Refusing to run in the {settings.app_env} environment "
            "without --confirm-shared-environment"
        )
    return None


def read_password() -> str:
    """The password from the environment, else a hidden prompt (asked twice)."""
    supplied = os.environ.get(PASSWORD_VARIABLE)
    if supplied:
        return supplied
    first = getpass.getpass("Password: ")
    if getpass.getpass("Repeat password: ") != first:
        raise ValueError("the passwords do not match")
    return first


async def create_admin(
    settings: Settings,
    *,
    email: str,
    display_name: str,
    password: str,
    passwords: PasswordService | None = None,
) -> int:
    violation = check_password(password, email=email)
    if violation is not None:
        logger.error("Password not accepted: %s", VIOLATION_MESSAGES[violation])
        return EXIT_INVALID
    password_hash = await (passwords or PasswordService()).hash(password)
    database = Database(settings)
    try:
        async with database.session() as session:
            users = UsersService(session)
            user = await users.create(
                email=email, display_name=display_name, password_hash=password_hash, commit=False
            )
            if user is None:
                await session.rollback()
                logger.error("An account with this email already exists")
                return EXIT_REFUSED
            await users.roles.grant(user.id, Role.ADMINISTRATOR, None)
            changes = {"roles": {"before": [], "after": [Role.ADMINISTRATOR.value]}}
            await audit.record(
                session, CLI_ACTOR, AuditAction.USER_CREATE_ADMIN, "user", user.id, changes
            )
            await session.commit()
    finally:
        await database.dispose()
    logger.info("Administrator account created", extra={"user_id": user.id})
    return 0


async def _revoke_sessions(settings: Settings, user_id: int) -> None:
    redis = RedisStore(settings)
    try:
        async with asyncio.timeout(SESSION_CLEANUP_SECONDS):  # TimeoutError is an OSError
            await SessionStore(redis, settings).revoke_user(user_id)
    except (RedisError, OSError):  # the commit already ended them (credential version)
        logger.warning("Ended sessions could not be deleted; the user must sign in again")
    finally:
        await redis.close()


async def grant_role(settings: Settings, *, email: str, role: Role) -> int:
    database = Database(settings)
    try:
        async with database.session() as session:
            users = UsersService(session)
            user = await users.get_by_email(email)
            if user is None:
                logger.error("No account with this email")
                return EXIT_REFUSED
            await users.roles.lock_user(user.id)
            before = await users.roles.roles_of(user.id)
            if not await users.roles.grant(user.id, role, None):
                logger.info("The account already holds the role")
                return 0
            changes = {"roles": {"before": sorted(before), "after": sorted(before | {role})}}
            await audit.record(session, CLI_ACTOR, AuditAction.ROLE_GRANT, "user", user.id, changes)
            await session.commit()
    finally:
        await database.dispose()
    await _revoke_sessions(settings, user.id)
    logger.info("Role granted", extra={"user_id": user.id, "role": role.value})
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.manage", description="Operator commands.")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-admin", help="create an administrator account")
    create.add_argument("--email", required=True)
    create.add_argument("--display-name", required=True)
    grant = commands.add_parser("grant-role", help="grant a back-office role")
    grant.add_argument("--email", required=True)
    grant.add_argument("--role", required=True, choices=[role.value for role in Role])
    for command in (create, grant):
        command.add_argument(
            "--confirm-shared-environment",
            action="store_true",
            help="allow running when APP_ENV is staging or production",
        )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    reason = refusal_reason(settings, confirmed=args.confirm_shared_environment)
    if reason:
        logger.error(reason)
        return EXIT_REFUSED
    try:
        email = normalize_email(args.email)
        if args.command == "grant-role":
            role = parse_role(args.role)
            assert role is not None  # noqa: S101 - argparse restricts the choices
            return asyncio.run(grant_role(settings, email=email, role=role))
        display_name = TypeAdapter(DisplayName).validate_python(args.display_name)
        password = read_password()
    except (ValueError, ValidationError) as error:
        logger.error("Invalid input: %s", type(error).__name__)  # never echo the values
        return EXIT_INVALID
    return asyncio.run(
        create_admin(settings, email=email, display_name=display_name, password=password)
    )


if __name__ == "__main__":
    sys.exit(main())
