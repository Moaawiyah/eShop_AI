"""Auth errors mapped to problem details (ARCHITECTURE 3.8). Messages are generic on purpose."""

from __future__ import annotations

from app.core.errors import AppError
from app.modules.auth.password_policy import VIOLATION_MESSAGES, PolicyViolation


class InvalidCredentialsError(AppError):
    """One message for unknown email, wrong password and inactive account (FR-AUTH-007)."""

    status_code = 401
    code = "invalid_credentials"
    title = "Invalid credentials"

    def __init__(self) -> None:
        super().__init__("The email or password is incorrect.")


class NotAuthenticatedError(AppError):
    status_code = 401
    code = "not_authenticated"
    title = "Authentication required"

    def __init__(self) -> None:
        super().__init__("Sign in to continue.")


class PasswordPolicyError(AppError):
    status_code = 422
    code = "password_policy"
    title = "Password not accepted"

    def __init__(self, violation: PolicyViolation) -> None:
        super().__init__(VIOLATION_MESSAGES[violation])
        self.violation = violation


class InvalidCurrentPasswordError(AppError):
    status_code = 400
    code = "invalid_current_password"
    title = "Current password is incorrect"

    def __init__(self) -> None:
        super().__init__("The current password is incorrect.")


class StaffAccountError(AppError):
    """A back-office session used a customer-only feature (cart, checkout, orders, wishlist)."""

    status_code = 403
    code = "back_office_account"
    title = "Not available for back-office accounts"

    def __init__(self) -> None:
        super().__init__("Back-office accounts cannot use customer features.")


class PermissionDeniedError(AppError):
    """The caller is signed in but lacks the permission (or holds no back-office role)."""

    status_code = 403
    code = "permission_denied"
    title = "Permission denied"

    def __init__(self) -> None:
        super().__init__("You do not have permission to perform this action.")


class SessionNotFoundError(AppError):
    """Unknown ID or another user's session: indistinguishable on purpose (SHOP-048)."""

    status_code = 404
    code = "session_not_found"
    title = "Session not found"

    def __init__(self) -> None:
        super().__init__("Session not found.")


class MfaChallengeExpiredError(AppError):
    """No valid pending sign-in (missing, expired or already used): sign in again."""

    status_code = 401
    code = "mfa_challenge_expired"
    title = "Sign-in expired"

    def __init__(self) -> None:
        super().__init__("Your sign-in expired. Enter your email and password again.")


class ReauthenticationRequiredError(AppError):
    """A sensitive change needs a recent password or MFA code check (SHOP-047)."""

    status_code = 403
    code = "reauthentication_required"
    title = "Re-authentication required"

    def __init__(self) -> None:
        super().__init__("Confirm your password or a code to continue.")


class MfaEnrollmentRequiredError(AppError):
    """`ADMIN_MFA_REQUIRED` is on and the staff user has not enabled MFA yet."""

    status_code = 403
    code = "mfa_enrollment_required"
    title = "Two-factor authentication required"

    def __init__(self) -> None:
        super().__init__("Set up two-factor authentication to use the back office.")


class InvalidResetTokenError(AppError):
    """One message for an unknown, expired, used or superseded token (FR-AUTH-009)."""

    status_code = 400
    code = "invalid_reset_token"
    title = "Reset link is not valid"

    def __init__(self) -> None:
        super().__init__("This password reset link is invalid or has expired. Request a new one.")
