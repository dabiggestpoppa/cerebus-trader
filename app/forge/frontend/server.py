"""CEREBUS frontend server (BA-52, amended by BA-58).

Serves the same-origin browser application that connects to the governed
Ask CEREBUS endpoint. Static HTML/CSS/JS only — no build step, no framework,
no fabricated market data, no live inference.

Mounted on the existing FastAPI application at ``/cerebus`` with static
assets under ``/static``. All requests are same-origin; the frontend reuses
the bearer session credential issued by the local authentication service.

BA-58 correction: this module used to inject a ``<script>`` block into the
served HTML. The application's own Content-Security-Policy is
``script-src 'self'``, so every load produced a CSP violation in the browser
console. The injection is gone: the browser application derives its runtime
configuration from ``window.location.origin`` and fixed same-origin paths, so
the served document is now byte-identical to the template and no inline
script is executed.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path

router = APIRouter(tags=["cerebus-frontend"])

#: Directory of this package.
_PACKAGE_DIR = Path(__file__).resolve().parent
#: Directory of compiled static assets.
_STATIC_DIR = _PACKAGE_DIR / "static"
#: Directory of HTML templates.
_TEMPLATE_DIR = _PACKAGE_DIR / "templates"
#: Path to the application shell template.
_INDEX_TEMPLATE = _TEMPLATE_DIR / "index.html"


def _read_index_html() -> str:
    """Read the application shell template."""
    return _INDEX_TEMPLATE.read_text(encoding="utf-8")


@router.get("/cerebus", response_class=HTMLResponse)
async def cerebus_shell(_: Request) -> HTMLResponse:
    """Serve the CEREBUS intelligence terminal application shell.

    The template is served verbatim. No inline script and no template engine
    is used, so there is no server-side rendering of user data either.
    """
    return HTMLResponse(content=_read_index_html(), status_code=200)


#: Static file router for CSS, JS and other frontend assets.
static_router = StaticFiles(directory=str(_STATIC_DIR), html=False)


__all__ = ["router", "static_router"]
