"""BA-53 §13 — Browser acceptance for the connected CEREBUS Markets screen.

Reproducible Playwright checks against the live local server:

    ENVIRONMENT=dev py -3 -m uvicorn app.main:app --host 127.0.0.1 --port 8000
    CEREBUS_DEV_TOKEN=<token from startup log> py -3 -m pytest tests/test_forge_browser_acceptance.py

Captures desktop + mobile screenshots under logs/screenshots/.
No credentials are captured in screenshots; the token is supplied via env var
and never written to DOM/storage.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

SCREENSHOT_DIR = Path("logs/screenshots")
BASE_URL = os.environ.get("CEREBUS_BASE_URL", "http://127.0.0.1:8000")
DEV_TOKEN = os.environ.get("CEREBUS_DEV_TOKEN", "")

pytestmark = pytest.mark.browser


def _screenshot(page, name: str) -> None:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(SCREENSHOT_DIR / f"{name}.png"), full_page=True)


@pytest.mark.skipif(not DEV_TOKEN, reason="CEREBUS_DEV_TOKEN not set")
def test_secure_session_entry_and_markets(page, request) -> None:  # type: ignore[no-untyped-def]
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{BASE_URL}/cerebus")
    page.wait_for_selector("#login-screen")

    # Login with the dev bearer token (memory-only; nothing stored).
    page.fill("#token-input", DEV_TOKEN)
    page.click("#login-btn")
    page.wait_for_selector("#app-shell")
    _screenshot(page, "desktop-login-after-signin")

    # Ask CEREBUS.
    page.click('button[data-screen="screen-ask"]')
    page.fill("#question-input", "What is the gold setup on XAUUSD?")
    page.click("#ask-btn")
    page.wait_for_selector("#answer-body")
    _screenshot(page, "desktop-ask")

    # Markets dashboard for all three priority instruments.
    page.click('button[data-screen="screen-markets"]')
    page.wait_for_selector("#market-body")
    _screenshot(page, "desktop-markets")

    # Readiness screen (anonymous dependency observations).
    page.click('button[data-screen="screen-system"]')
    page.wait_for_selector("#readiness-body")
    _screenshot(page, "desktop-readiness")

    # Logout clears memory-only token and returns to login.
    page.click("#logout-btn")
    page.wait_for_selector("#login-screen")
    _screenshot(page, "desktop-after-logout")


@pytest.mark.skipif(not DEV_TOKEN, reason="CEREBUS_DEV_TOKEN not set")
def test_markets_instruments_and_unavailable(page) -> None:  # type: ignore[no-untyped-def]
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{BASE_URL}/cerebus")
    page.wait_for_selector("#login-screen")
    page.fill("#token-input", DEV_TOKEN)
    page.click("#login-btn")
    page.wait_for_selector("#app-shell")

    page.click('button[data-screen="screen-markets"]')
    page.wait_for_selector("#market-body")

    # Each priority instrument renders a card (READY with data, or honest unavailable).
    for symbol in ("XAUUSD", "SPX", "ETHUSD"):
        card = page.locator(f".market-card").filter(has_text=symbol)
        assert card.count() >= 1, f"{symbol} market card missing"
    _screenshot(page, "desktop-priority-instruments")

    # Chart canvas present when a market is READY.
    for symbol in ("XAUUSD", "SPX", "ETHUSD"):
        canvas = page.locator(f'#chart-{symbol}')
        # Canvas may be absent when the instrument is unavailable — acceptable.
        if canvas.count():
            assert canvas.is_visible()


@pytest.mark.skipif(not DEV_TOKEN, reason="CEREBUS_DEV_TOKEN not set")
def test_mobile_layout(page) -> None:
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{BASE_URL}/cerebus")
    page.wait_for_selector("#login-screen")
    page.fill("#token-input", DEV_TOKEN)
    page.click("#login-btn")
    page.wait_for_selector("#app-shell")
    # Open the mobile navigation drawer.
    page.click("#menu-toggle")
    page.wait_for_selector('aside.sidebar.open')
    page.click('button[data-screen="screen-markets"]')
    page.wait_for_selector("#market-body")
    _screenshot(page, "mobile-markets")


@pytest.mark.skipif(not DEV_TOKEN, reason="CEREBUS_DEV_TOKEN not set")
def test_invalid_credentials_refused(page) -> None:
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{BASE_URL}/cerebus")
    page.wait_for_selector("#login-screen")
    page.fill("#token-input", "definitely-invalid-token")
    page.click("#login-btn")
    # App shell must not appear; login screen stays with an error.
    page.wait_for_selector("#login-screen", state="visible")
    assert page.locator("#app-shell").is_hidden()
    _screenshot(page, "desktop-invalid-credentials")


@pytest.mark.skipif(not DEV_TOKEN, reason="CEREBUS_DEV_TOKEN not set")
def test_readiness_anonymous(page) -> None:
    """Readiness endpoint is anonymous: reachable without a credential."""
    import urllib.request

    with urllib.request.urlopen(f"{BASE_URL}/forge/v1/markets/readiness", timeout=10) as r:
        assert r.status == 200
