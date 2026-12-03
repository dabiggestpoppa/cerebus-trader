"""Isolated mock transport for the BA-49 R4 CLI acceptance proof.

Loaded by ``scripts/forge_openrouter_preflight.py --transport-module``. It
serves the frozen genuine dataset through ``httpx.MockTransport``, so the real
CLI composition (preflight -> approved ledger -> serialized request ->
transport -> IV.5 answer -> persisted receipt) is exercised end to end at the
HTTP boundary with no outbound network request and no credential.
"""

from __future__ import annotations

from app.forge.adapters.evaluation import build_scripted_mock_transport


def build_transport(cases):
    """Return an isolated in-process transport for exactly ``cases``."""

    return build_scripted_mock_transport(cases)


__all__ = ["build_transport"]
