"""Admin module (SHOP-040, SHOP-041): back-office use cases composed from other modules.

Routes live under `/api/v1/admin` (`app.modules.admin.router`); each one declares its permission
with `require_permission`, and each write is audited (`audit_actions`). Calls auth (sessions,
authorization), users (roles) and the audit platform component; no feature module imports admin.
"""
