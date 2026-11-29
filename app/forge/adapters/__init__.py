"""Book IV transport adapters.

Concrete provider adapters live here, outside the `app.forge.providers` (Book
II) and `app.forge.ask_cerebus` (IV.1-IV.5) packages, which must remain free
of HTTP clients and vendor code.
"""

from __future__ import annotations

from app.forge.adapters.openrouter import (
    OPENROUTER_PROVIDER_CONTRACT_V1,
    DEFAULT_API_ENDPOINT,
    MAX_RESPONSE_BYTES,
    OpenRouterAdapter,
    OpenRouterConfig,
    build_openrouter_adapter,
    openrouter_config_from_environment,
)

__all__ = [
    "OPENROUTER_PROVIDER_CONTRACT_V1",
    "DEFAULT_API_ENDPOINT",
    "MAX_RESPONSE_BYTES",
    "OpenRouterAdapter",
    "OpenRouterConfig",
    "build_openrouter_adapter",
    "openrouter_config_from_environment",
]
