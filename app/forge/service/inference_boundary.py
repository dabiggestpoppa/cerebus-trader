"""Private inference boundary (BA-55 §11).

Inference is a dependency, not a default.  Three declared modes:

DETERMINISTIC_LOCAL
    The offline deterministic provider.  No network client is constructed and
    nothing leaves the process.  This is the default everywhere.

SYNTHETIC_PROVIDER
    A synthetic, non-sensitive provider qualification lane.  It may only carry
    synthetic test material: the free NVIDIA endpoint's retention conditions do
    not permit protected CEREBUS material, so protected research must never be
    routed here.

AUTHORIZED_PRIVATE
    A future authorized private inference endpoint.  It is configuration only
    until an operator authorizes it explicitly; BA-55 does not download a model
    or purchase inference resources.

No external provider receives proprietary research by default.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum
from typing import Mapping

__all__ = [
    "InferenceMode",
    "InferenceBoundary",
    "INFERENCE_ENV_VAR",
    "resolve_inference_boundary",
    "InferenceConfigurationError",
]

INFERENCE_ENV_VAR = "CEREBUS_INFERENCE_MODE"


class InferenceConfigurationError(RuntimeError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


class InferenceMode(str, Enum):
    DETERMINISTIC_LOCAL = "DETERMINISTIC_LOCAL"
    SYNTHETIC_PROVIDER = "SYNTHETIC_PROVIDER"
    AUTHORIZED_PRIVATE = "AUTHORIZED_PRIVATE"


@dataclass(frozen=True)
class InferenceBoundary:
    mode: InferenceMode
    carries_protected_material: bool
    external_network_permitted: bool
    provider_identity: str
    authorized: bool
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {
            "mode": self.mode.value,
            "carries_protected_material": self.carries_protected_material,
            "external_network_permitted": self.external_network_permitted,
            "provider_identity": self.provider_identity,
            "authorized": self.authorized,
            "notes": list(self.notes),
        }


def resolve_inference_boundary(
    environ: Mapping[str, str] | None = None,
) -> InferenceBoundary:
    env = os.environ if environ is None else environ
    raw = (env.get(INFERENCE_ENV_VAR) or "").strip().upper()
    if not raw or raw == InferenceMode.DETERMINISTIC_LOCAL.value:
        return InferenceBoundary(
            mode=InferenceMode.DETERMINISTIC_LOCAL,
            carries_protected_material=True,
            external_network_permitted=False,
            provider_identity="offline-deterministic",
            authorized=True,
            notes=(
                "in-process deterministic inference; no network client exists",
            ),
        )
    if raw == InferenceMode.SYNTHETIC_PROVIDER.value:
        return InferenceBoundary(
            mode=InferenceMode.SYNTHETIC_PROVIDER,
            carries_protected_material=False,
            external_network_permitted=True,
            provider_identity=(env.get("CEREBUS_SYNTHETIC_PROVIDER") or "synthetic")
            .strip()
            .lower(),
            authorized=False,
            notes=(
                "synthetic test material only; provider retention clauses do not "
                "permit protected CEREBUS material",
                "BA-55 makes no live provider request",
            ),
        )
    if raw == InferenceMode.AUTHORIZED_PRIVATE.value:
        if (env.get("CEREBUS_PRIVATE_INFERENCE_AUTHORIZED") or "").strip() != "1":
            raise InferenceConfigurationError(
                "PRIVATE_INFERENCE_NOT_AUTHORIZED",
                "AUTHORIZED_PRIVATE requires CEREBUS_PRIVATE_INFERENCE_AUTHORIZED=1 "
                "and an operator-approved endpoint",
            )
        return InferenceBoundary(
            mode=InferenceMode.AUTHORIZED_PRIVATE,
            carries_protected_material=True,
            external_network_permitted=True,
            provider_identity=(env.get("CEREBUS_PRIVATE_INFERENCE_ENDPOINT") or "")
            .strip(),
            authorized=True,
            notes=(
                "private endpoint configuration only; BA-55 activates no external call",
            ),
        )
    raise InferenceConfigurationError(
        "UNKNOWN_INFERENCE_MODE",
        f"unknown inference mode {raw!r}; expected one of "
        f"{[mode.value for mode in InferenceMode]}",
    )
