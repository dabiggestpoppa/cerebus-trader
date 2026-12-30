import logging
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from app import config
from app.forge.config import forge_config_from_environment
from app.forge.observability.service import observability_from_config
from app.forge.providers.registry import providers_from_config
from app.forge.service.container import ForgeServiceContainer
from app.forge.service.lifecycle import ForgeLifecycle
from app.forge.service.operating_profile import (
    profile_from_environment,
    rules_for,
)
from app.forge.service.security import install_error_envelopes, install_security
from app.forge.service.routes import create_forge_router
from app.forge.frontend.server import router as frontend_router, static_router as frontend_static_router
from app.state_engine import get_engine, reset_engine
from app.trade_log import get_recent_signals, log_signal
from app.validator import validate

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

_start_time = time.time()

# BA-55 §2: the operating profile is resolved once, before the application is
# built, so debug surfaces (docs/openapi) exist only in DEVELOPMENT.
_OPERATING_PROFILE = profile_from_environment()
_PROFILE_RULES = rules_for(_OPERATING_PROFILE)

app = FastAPI(
    title="CEREBUS Signal Guard",
    version="1.0.0",
    docs_url="/docs" if _PROFILE_RULES.debug_surfaces_enabled else None,
    redoc_url="/redoc" if _PROFILE_RULES.debug_surfaces_enabled else None,
    openapi_url="/openapi.json" if _PROFILE_RULES.debug_surfaces_enabled else None,
)

# BA-55 §14 / BA-56 §8: security controls (admission, body bound, rate,
# headers, safe envelopes) are installed at import time so middleware is
# registered before the application starts.  Body and rate settings are
# resolved lazily from the composition on each request.
install_security(app)
install_error_envelopes(app)


def _build_audit_persistence(forge_config):
    """GAP-05: build the durable audit/event persistence port when enabled.

    Fail-closed validation happened earlier (AuditDurableConfig requires a
    URL when enabled). Migrations are NEVER applied here — frozen rule:
    never as a side effect of import/startup. The operator applies
    migration 004 explicitly before enabling the ledger; a missing table
    then surfaces as bounded fallback markers + NOT_OK ledger status under
    `best_effort` (visible, never a serving crash).
    """

    from sqlalchemy import create_engine

    from app.forge.persistence.sql.gateway import SqlAlchemyPersistenceGateway

    engine = create_engine(forge_config.audit_durable.database_url, future=True)
    return SqlAlchemyPersistenceGateway(engine.connect())


def _build_forge_container() -> ForgeServiceContainer:
    """FORGE composition root for the existing application.

    This keeps FORGE isolated from Signal Guard domain behavior while reusing
    the single existing FastAPI application.

    II.5: configuration selects the provider adapters here (Ch II.5.6) —
    deterministic in-process fakes until Book IV/VI register concrete
    builders. Unknown provider names fail closed at startup.

    II.6: the observability seam is wired from config when enabled
    (in-process sinks only, no vendor); disabled leaves it unwired and
    readiness discloses NOT_CONFIGURED honestly.

    GAP-05 (Ch II.2.6): when audit_durable is enabled, a persistence port is
    built for the durable audit/event ledger and handed to the observability
    factory — which raises if it is missing (never in-memory-only). The
    container's own `persistence` seam stays untouched here: wiring whole-
    app persistence/readiness is a separate, operator-scoped decision.
    """
    forge_config = forge_config_from_environment()
    audit_persistence = (
        _build_audit_persistence(forge_config)
        if forge_config.audit_durable.enabled
        else None
    )
    return ForgeServiceContainer(
        config=forge_config,
        providers=providers_from_config(forge_config),
        observability=(
            observability_from_config(
                forge_config, persistence=audit_persistence
            )
            if forge_config.observability_enabled
            else None
        ),
    )


def _attach_forge_router() -> None:
    """Explicitly attach FORGE routes so integration is intentional."""
    container = _build_forge_container()
    lifecycle = ForgeLifecycle(container=container)
    forge_router = create_forge_router(
        config=container.config,
        container=container,
    )
    app.include_router(forge_router)

    # BA-52: serve the same-origin CEREBUS frontend at /cerebus with static
    # assets under /static. No public deployment; local development only.
    app.mount("/static", frontend_static_router, name="cerebus-static")
    app.include_router(frontend_router)

    # BA-51: the single Ask CEREBUS surface is attached by
    # ``_attach_ask_router`` from its own composition. Nothing is mounted here
    # so there is exactly one governed intelligence endpoint in the process.
    # Sub-router on_event handlers never fire once included, so lifecycle is
    # appended to the application's own startup/shutdown sequence. This does
    # not alter the existing Signal Guard startup handler below.
    app.router.on_startup.append(lifecycle.startup)
    app.router.on_shutdown.append(lifecycle.shutdown)
    logger.info(
        "FORGE router attached: prefix=/forge/v1 env=%s",
        container.config.environment,
    )


def _attach_connected_surfaces() -> None:
    """Attach Ask, Markets, Models and Research over ONE composition (BA-54).

    BA-53 attached Ask and Markets from two independent compositions: Ask built
    its own offline authentication bundle, and Markets built a separate
    service container whose persistence port was never injected.  A single
    ``AppComposition`` now owns one persistence port and one authentication
    service, so one session reaches every surface and one revocation closes
    every surface.

    Frozen ``routes.py`` stays untouched: each surface is its own router.
    """

    from app.forge.service.app_composition import build_app_composition
    from app.forge.service.application_routes import create_application_router
    from app.forge.service.ask_routes import create_ask_router
    from app.forge.service.market_routes import create_market_router
    from app.forge.service.models_routes import create_models_router
    # Idempotent: repeated startup (e.g. multiple TestClient contexts on the
    # same app object) must not add duplicate routers or rebuild the
    # composition.  A fresh composition is built on each startup but routes
    # are included only once per app lifecycle.
    if getattr(app.state, "forge_surfaces_attached", False):
        return
    composition = build_app_composition(profile=_OPERATING_PROFILE)
    # One composition is the single authority for the whole application; it is
    # reachable from the app object so verification can prove that nothing else
    # builds a second identity or a second persistence port.
    app.state.forge_composition = composition
    app.state.forge_profile = composition.profile

    app.include_router(create_ask_router(bundle=composition.ask))
    app.include_router(
        create_market_router(
            feed=composition.feed,
            authentication=composition.authentication,
            structure=composition.gold_structure,
        )
    )
    app.include_router(create_models_router(composition=composition))
    app.include_router(create_application_router(composition=composition))

    status = composition.status()
    logger.info(
        "FORGE connected surfaces attached: ask+markets+models+research "
        "profile=%s corpus=%s status=%s generation=%s feed=%s persistence=%s",
        composition.profile.value,
        status["corpus"]["mode"],
        status["corpus"]["status"],
        composition.ask.corpus_generation,
        status["feed"]["mode"],
        status["persistence"]["database"]["status"]
        if status["persistence"]["database"]
        else "not_configured",
    )
    for note in composition.notes:
        logger.warning("FORGE composition note: %s", note)
    # BA-53/BA-55: the development credential is logged only where the profile
    # permits it.  A private profile never logs a credential.
    if composition.dev_token and composition.rules.dev_credential_logging_permitted:
        logger.warning(
            "FORGE development credential (local only): Bearer %s",
            composition.dev_token,
        )
    app.state.forge_surfaces_attached = True


# Attach FORGE service skeleton at application startup.
_attach_forge_router()
# BA-54 connected surfaces (Ask, Markets, Models, Research) are attached
# on FastAPI startup, not at import: importing the application must not
# connect to an operator database before its schema is ready.


@app.on_event("startup")
async def startup():
    Path("data").mkdir(parents=True, exist_ok=True)
    Path("logs/screenshots").mkdir(parents=True, exist_ok=True)
    get_engine()
    logger.info("CEREBUS Signal Guard started. Position: %s", get_engine().get_position())
    # BA-54: build the single composition and its durable dependencies on
    # startup so import stays free of operator-database connections.
    _attach_connected_surfaces()

@app.on_event("shutdown")
async def shutdown():
    composition = getattr(app.state, "forge_composition", None)
    if composition is not None and composition.database is not None:
        composition.database.close()
    # Clear composition and attachment flag so a subsequent startup rebuilds
    # from scratch: no stale composition references after restart, no duplicate
    # routes, no duplicate operators.
    app.state.forge_composition = None
    app.state.forge_profile = None
    app.state.forge_surfaces_attached = False
    logger.info("CEREBUS Signal Guard shut down.")


# ---------------------------------------------------------------------------
# POST /webhook — TradingView alert receiver
# ---------------------------------------------------------------------------

@app.post("/webhook")
async def webhook(request: Request):
    # Webhook secret auth (optional — TV doesn't support custom headers natively,
    # but you can embed the secret in the JSON payload or URL param)
    secret = config.WEBHOOK_SECRET
    if secret:
        incoming = request.headers.get("X-TradingView-Secret", "")
        if incoming != secret:
            raise HTTPException(status_code=401, detail="invalid_secret")

    try:
        signal = await request.json()
    except Exception:
        raw = await request.body()
        logger.error("Failed to parse webhook body: %s", raw)
        raise HTTPException(status_code=422, detail="invalid_json")

    logger.info(
        "Webhook received: signal_id=%s action=%s",
        signal.get("signal_id"),
        signal.get("action"),
    )

    result = validate(signal)
    log_signal(signal, result)

    logger.info(
        "Validation result: signal_id=%s result=%s reason=%s",
        result.signal_id,
        result.result,
        result.reason,
    )

    return result.to_dict()


# ---------------------------------------------------------------------------
# GET /health
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    uptime = int(time.time() - _start_time)
    try:
        position = get_engine().get_position()
    except Exception as exc:
        return JSONResponse(
            status_code=500,
            content={"status": "error", "error": str(exc)},
        )
    return {
        "status": "ok",
        "position": position,
        "uptime_seconds": uptime,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------------------
# GET /state
# ---------------------------------------------------------------------------

@app.get("/state")
async def state():
    engine = get_engine()
    return {
        "position": engine.get_position(),
        "history": engine.get_history(n=20),
    }


# ---------------------------------------------------------------------------
# POST /reconcile — force position check (stub in Phase 1)
# ---------------------------------------------------------------------------

@app.post("/reconcile")
async def reconcile():
    engine = get_engine()
    position = engine.get_position()
    logger.info("Reconcile requested. Current position: %s", position)
    # Phase 3: compare with actual broker position and correct if needed
    return {
        "status": "ok",
        "position": position,
        "note": "Phase 1 — reconcile is a no-op. Phase 3 will check broker.",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------------------
# GET /logs
# ---------------------------------------------------------------------------

@app.get("/logs")
async def logs(n: int = 50):
    rows = get_recent_signals(n)
    return {"count": len(rows), "signals": rows}


# ---------------------------------------------------------------------------
# GET /screenshot
# ---------------------------------------------------------------------------

@app.get("/screenshot")
async def screenshot():
    screenshots_dir = Path("logs/screenshots")
    if not screenshots_dir.exists():
        return {"last_screenshot": None}
    files = sorted(screenshots_dir.iterdir(), key=lambda f: f.stat().st_mtime, reverse=True)
    if not files:
        return {"last_screenshot": None}
    latest = files[0]
    return {
        "last_screenshot": str(latest),
        "filename": latest.name,
        "modified": datetime.fromtimestamp(
            latest.stat().st_mtime, tz=timezone.utc
        ).isoformat(),
    }
