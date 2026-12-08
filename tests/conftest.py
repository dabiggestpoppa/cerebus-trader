"""Minimal Playwright page fixture for browser acceptance tests.

Provides a Chromium `page` fixture without requiring pytest-playwright, so
``tests/test_forge_browser_acceptance.py`` runs against the live local server.

The server must already be running:

    ENVIRONMENT=dev py -3 -m uvicorn app.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

from typing import Generator

import pytest

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # playwright is a local-only browser dependency
    sync_playwright = None  # type: ignore[assignment]


@pytest.fixture(scope="session")
def playwright_browser() -> Generator:
    if sync_playwright is None:
        pytest.skip("playwright not installed; browser acceptance is local-only")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        yield browser
        browser.close()


@pytest.fixture
def page(playwright_browser) -> Generator:
    if sync_playwright is None:
        pytest.skip("playwright not installed; browser acceptance is local-only")
    context = playwright_browser.new_context()
    page = context.new_page()
    yield page
    context.close()
