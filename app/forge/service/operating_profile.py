"""Explicit application operating profiles (BA-55 §2).

Four profiles, each with a fixed set of permissions.  A profile is a value, not
a comment: the composition reads it and refuses what the profile forbids.

DEVELOPMENT
    Local only.  In-memory persistence is permitted.  A development operator and
    its credential are provisioned and logged.  Synthetic demonstration or
    canonical local research.  No live provider activation by default.

PRIVATE_STAGING
    PostgreSQL-backed persistence is REQUIRED.  The operator is provisioned
    explicitly through the operator CLI; nothing is generated automatically and
    no credential is logged.  Canonical corpus only.  Replay is labelled.

PRIVATE_OPERATION
    Configuration and validation only.  No external deployment is authorized by
    BA-55; this profile can be selected but it reports itself as not deployed.

PRODUCTION
    Blocked by the existing commercial, governance and operational gates.  The
    profile resolves (so configuration can be validated) and reports the
    blocking gates; private-staging readiness is never presented as production
    authorization.

The legacy ``ENVIRONMENT=prod`` compose file keeps its previous behaviour: no
profile is set, so it resolves to PRODUCTION and never provisions a
development operator.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum
from typing import Mapping

__all__ = [
    "OperatingProfile",
    "ProfileRules",
    "PROFILE_RULES",
    "PROFILE_ENV_VAR",
    "UnknownOperatingProfile",
    "ProfileConfigurationError",
    "resolve_profile",
    "profile_from_environment",
    "rules_for",
]

PROFILE_ENV_VAR = "CEREBUS_PROFILE"

#: Gates that keep PRODUCTION blocked (unchanged by BA-55).
PRODUCTION_OPEN_GATES: tuple[str, ...] = (
    "EV-GATE-01",
    "EV-GATE-07",
    "EV-GATE-09",
    "BG-C:BLOCKED",
)


class UnknownOperatingProfile(ValueError):
    """The configured profile is not one of the four declared values."""


class ProfileConfigurationError(RuntimeError):
    """A profile's mandatory configuration is missing."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


class OperatingProfile(str, Enum):
    DEVELOPMENT = "DEVELOPMENT"
    PRIVATE_STAGING = "PRIVATE_STAGING"
    PRIVATE_OPERATION = "PRIVATE_OPERATION"
    PRODUCTION = "PRODUCTION"


@dataclass(frozen=True)
class ProfileRules:
    """Fixed permissions of one operating profile."""

    profile: OperatingProfile
    durable_persistence_required: bool
    in_memory_persistence_permitted: bool
    dev_operator_permitted: bool
    dev_credential_logging_permitted: bool
    canonical_corpus_required: bool
    synthetic_corpus_permitted: bool
    legacy_surfaces_admitted: bool
    debug_surfaces_enabled: bool
    durable_audit_required: bool
    external_inference_permitted: bool
    deployment_authorized: bool
    blocked_reasons: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {
            "profile": self.profile.value,
            "durable_persistence_required": self.durable_persistence_required,
            "in_memory_persistence_permitted": self.in_memory_persistence_permitted,
            "dev_operator_permitted": self.dev_operator_permitted,
            "dev_credential_logging_permitted": self.dev_credential_logging_permitted,
            "canonical_corpus_required": self.canonical_corpus_required,
            "synthetic_corpus_permitted": self.synthetic_corpus_permitted,
            "legacy_surfaces_admitted": self.legacy_surfaces_admitted,
            "debug_surfaces_enabled": self.debug_surfaces_enabled,
            "durable_audit_required": self.durable_audit_required,
            "external_inference_permitted": self.external_inference_permitted,
            "deployment_authorized": self.deployment_authorized,
            "blocked_reasons": list(self.blocked_reasons),
        }


PROFILE_RULES: dict[OperatingProfile, ProfileRules] = {
    OperatingProfile.DEVELOPMENT: ProfileRules(
        profile=OperatingProfile.DEVELOPMENT,
        durable_persistence_required=False,
        in_memory_persistence_permitted=True,
        dev_operator_permitted=True,
        dev_credential_logging_permitted=True,
        canonical_corpus_required=False,
        synthetic_corpus_permitted=True,
        legacy_surfaces_admitted=True,
        debug_surfaces_enabled=True,
        durable_audit_required=False,
        external_inference_permitted=False,
        deployment_authorized=False,
        blocked_reasons=("local development profile; not a deployment",),
    ),
    OperatingProfile.PRIVATE_STAGING: ProfileRules(
        profile=OperatingProfile.PRIVATE_STAGING,
        durable_persistence_required=True,
        in_memory_persistence_permitted=False,
        dev_operator_permitted=False,
        dev_credential_logging_permitted=False,
        canonical_corpus_required=True,
        synthetic_corpus_permitted=False,
        legacy_surfaces_admitted=False,
        debug_surfaces_enabled=False,
        durable_audit_required=True,
        external_inference_permitted=False,
        deployment_authorized=True,
    ),
    OperatingProfile.PRIVATE_OPERATION: ProfileRules(
        profile=OperatingProfile.PRIVATE_OPERATION,
        durable_persistence_required=True,
        in_memory_persistence_permitted=False,
        dev_operator_permitted=False,
        dev_credential_logging_permitted=False,
        canonical_corpus_required=True,
        synthetic_corpus_permitted=False,
        legacy_surfaces_admitted=False,
        debug_surfaces_enabled=False,
        durable_audit_required=True,
        external_inference_permitted=False,
        deployment_authorized=False,
        blocked_reasons=("BA-55 authorizes configuration and validation only",),
    ),
    OperatingProfile.PRODUCTION: ProfileRules(
        profile=OperatingProfile.PRODUCTION,
        durable_persistence_required=True,
        in_memory_persistence_permitted=False,
        dev_operator_permitted=False,
        dev_credential_logging_permitted=False,
        canonical_corpus_required=True,
        synthetic_corpus_permitted=False,
        legacy_surfaces_admitted=False,
        debug_surfaces_enabled=False,
        durable_audit_required=True,
        external_inference_permitted=False,
        deployment_authorized=False,
        blocked_reasons=PRODUCTION_OPEN_GATES,
    ),
}


def resolve_profile(value: str | OperatingProfile | None) -> OperatingProfile:
    """Resolve an explicit profile value; unknown values fail closed."""

    if isinstance(value, OperatingProfile):
        return value
    text = (value or "").strip().upper()
    if not text:
        return OperatingProfile.DEVELOPMENT
    try:
        return OperatingProfile(text)
    except ValueError:
        raise UnknownOperatingProfile(
            f"unknown operating profile {value!r}; expected one of "
            f"{[profile.value for profile in OperatingProfile]}"
        ) from None


def profile_from_environment(
    environ: Mapping[str, str] | None = None,
) -> OperatingProfile:
    """Resolve the profile from the environment.

    ``CEREBUS_PROFILE`` wins when set.  Otherwise the legacy ``ENVIRONMENT``
    mapping applies: ``dev``/``test``/``local`` -> DEVELOPMENT, anything else
    (including the legacy ``prod``) -> PRODUCTION, which preserves the previous
    deployment's behaviour exactly.
    """

    env = os.environ if environ is None else environ
    explicit = (env.get(PROFILE_ENV_VAR) or "").strip()
    if explicit:
        return resolve_profile(explicit)
    environment = (env.get("ENVIRONMENT") or "dev").strip().lower()
    if environment in {"dev", "development", "test", "local"}:
        return OperatingProfile.DEVELOPMENT
    return OperatingProfile.PRODUCTION


def rules_for(profile: str | OperatingProfile | None) -> ProfileRules:
    return PROFILE_RULES[resolve_profile(profile)]
