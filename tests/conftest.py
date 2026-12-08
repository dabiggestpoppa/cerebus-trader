"""Minimal Playwright page fixture for browser acceptance tests.

Provides a Chromium `page` fixture without requiring pytest-playwright, so
``tests/test_forge_browser_acceptance.py`` runs against the live local server.

The server must already be running:

    ENVIRONMENT=dev py -3 -m uvicorn app.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

from typing import Generator

import pytest
from playwright.sync_api import sync_playwright


@pytest.fixture(scope="session")
def playwright_browser() -> Generator:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        yield browser
        browser.close()


@pytest.fixture
def page(playwright_browser) -> Generator:
    context = playwright_browser.new_context()
    page = context.new_page()
    yield page
    context.close()
