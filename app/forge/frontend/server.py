"""CEREBUS frontend server (BA-52).

Serves the same-origin browser application that connects to the governed
Ask CEREBUS endpoint. Static HTML/CSS/JS only — no build step, no framework,
no fabricated market data, no live inference.

Mounted on the existing FastAPI application at ``/cerebus`` with static
assets under ``/static``. All requests are same-origin; the frontend reuses
the bearer session credential issued by the local authentication service.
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

#: Injected runtime configuration for the browser application.
_CONFIG_JS = (
    "<script>\n"
    "window.__CEREBUS_CONFIG__ = { "
    'base: "", '
    'askPath: "/forge/v1/ask", '
    'readinessPath: "/forge/v1/ask/readiness" '
    "};\n"
    "</script>\n"
)


def _read_index_html() -> str:
    """Read the application shell template."""
    return _INDEX_TEMPLATE.read_text(encoding="utf-8")


@router.get("/cerebus", response_class=HTMLResponse)
async def cerebus_shell(_: Request) -> HTMLResponse:
    """Serve the CEREBUS intelligence terminal application shell.

    The template is served verbatim with the runtime configuration block
    injected just before the application script. No template engine is used
    so there is no server-side rendering of user data.
    """
    html = _read_index_html()
    # Inject the config block before the closing </head> so the application
    # script can read window.__CEREBUS_CONFIG__.
    html = html.replace("</head>", _CONFIG_JS + "</head>")
    return HTMLResponse(content=html, status_code=200)


#: Static file router for CSS, JS and other frontend assets.
static_router = StaticFiles(directory=str(_STATIC_DIR), html=False)


__all__ = ["router", "static_router"]
