"""Private operator provisioning and revocation (BA-55 §4).

One secure, durable private operator identity, built on the existing identity
contracts (``ForgeUser`` / ``ForgeSession`` / ``ForgeAuthenticationService``).
No new authentication system is introduced.

Guarantees:

* provisioning is explicit — a caller runs a command; nothing is generated at
  startup in a private profile;
* the raw bearer token exists only at the issuance boundary and is written to a
  file the operator names (or printed once to stdout); only its SHA-256 digest
  is persisted;
* session lifetime is bounded and configured (never "forever");
* revocation is durable because sessions live in the database;
* no credential is ever logged, and no default administrative credential exists.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from app.forge.identity import ForgeUser, IdentityRole, token_digest
from app.forge.service.authentication import ForgeAuthenticationService

__all__ = [
    "OperatorProvisionError",
    "ProvisionedOperator",
    "DEFAULT_SESSION_TTL_MINUTES",
    "MAX_SESSION_TTL_MINUTES",
    "provision_operator",
    "revoke_session_by_token",
    "revoke_all_for_user",
    "list_operators",
    "write_token_file",
]

DEFAULT_SESSION_TTL_MINUTES = 480
MAX_SESSION_TTL_MINUTES = 1440


class OperatorProvisionError(RuntimeError):
    """A bounded, secret-free provisioning failure."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class ProvisionedOperator:
    user_id: str
    session_id: str
    role: str
    expires_at: str
    token_digest: str
    token_file: str | None = None

    def receipt(self) -> dict[str, Any]:
        """Everything except the credential itself."""

        return {
            "user_id": self.user_id,
            "session_id": self.session_id,
            "role": self.role,
            "expires_at": self.expires_at,
            "token_digest": self.token_digest,
            "token_file": self.token_file,
        }


def _resolve_role(role: str | IdentityRole) -> IdentityRole:
    if isinstance(role, IdentityRole):
        return role
    try:
        return IdentityRole(str(role).strip().upper())
    except ValueError:
        raise OperatorProvisionError(
            "UNKNOWN_ROLE",
            f"unknown role {role!r}; expected one of "
            f"{[item.value for item in IdentityRole]}",
        ) from None


def _bounded_ttl(minutes: int | None) -> timedelta:
    value = DEFAULT_SESSION_TTL_MINUTES if minutes is None else int(minutes)
    if value <= 0 or value > MAX_SESSION_TTL_MINUTES:
        raise OperatorProvisionError(
            "TTL_OUT_OF_BOUNDS",
            f"session lifetime must be 1..{MAX_SESSION_TTL_MINUTES} minutes",
        )
    return timedelta(minutes=value)


def write_token_file(path: str | Path, token: str) -> Path:
    """Write the credential once with owner-only permissions where supported."""

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    descriptor = os.open(str(target), flags, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(token)
    try:  # POSIX: enforce 0600 even if the file already existed
        os.chmod(target, 0o600)
    except OSError:  # pragma: no cover - Windows/non-POSIX
        pass
    return target


def provision_operator(
    gateway: Any,
    *,
    role: str | IdentityRole = IdentityRole.RESEARCH_ADMIN,
    email: str | None = None,
    display_label: str = "Private operator",
    ttl_minutes: int | None = None,
    token_out: str | Path | None = None,
) -> tuple[ProvisionedOperator, str]:
    """Create one operator and one bounded session.

    Returns ``(receipt, raw_token)``.  The raw token is the caller's single
    chance to store it; it is never logged here.
    """

    resolved_role = _resolve_role(role)
    ttl = _bounded_ttl(ttl_minutes)
    try:
        user = ForgeUser.create(
            roles=frozenset({resolved_role}),
            email=email,
            display_label=display_label,
        )
        gateway.create_user(user)
        authentication = ForgeAuthenticationService(gateway)
        issued = authentication.open_session(user, ttl=ttl)
    except OperatorProvisionError:
        raise
    except Exception as exc:
        raise OperatorProvisionError(
            "PROVISION_FAILED",
            f"operator provisioning failed ({type(exc).__name__}); "
            "check that migrations 001-004 are applied",
        ) from None

    token_file: str | None = None
    if token_out is not None:
        token_file = str(write_token_file(token_out, issued.bearer_token))

    receipt = ProvisionedOperator(
        user_id=user.user_id,
        session_id=issued.session.session_id,
        role=resolved_role.value,
        expires_at=issued.session.expires_at,
        token_digest=token_digest(issued.bearer_token),
        token_file=token_file,
    )
    return receipt, issued.bearer_token


def revoke_session_by_token(gateway: Any, token: str) -> str:
    """Revoke the session that owns a raw token; returns the session id."""

    session = gateway.find_session_by_token_digest(token_digest(token))
    if session is None:
        raise OperatorProvisionError("SESSION_NOT_FOUND", "no session matches that credential")
    gateway.revoke_session(session.session_id)
    return session.session_id


def revoke_all_for_user(gateway: Any, user_id: str) -> int:
    if gateway.get_user(user_id) is None:
        raise OperatorProvisionError("USER_NOT_FOUND", "no such operator")
    return gateway.revoke_all_sessions(user_id)


def list_operators(gateway: Any, user_ids: Any = None) -> list[dict[str, Any]]:
    """Secret-free operator listing (identity and state only)."""

    rows: list[dict[str, Any]] = []
    for user_id in user_ids or ():
        user = gateway.get_user(user_id)
        if user is None:
            continue
        rows.append(
            {
                "user_id": user.user_id,
                "state": user.state.value,
                "roles": sorted(role.value for role in user.roles),
                "email": user.email,
                "display_label": user.display_label,
            }
        )
    return rows
