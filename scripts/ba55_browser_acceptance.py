"""BA-55 real browser acceptance (Playwright, headless Chromium).

Runs against a RUNNING private-staging application.  Every check asserts an
observed HTTP outcome or rendered text; a visible container is never accepted as
proof that data loaded.

Usage:
    set CEREBUS_BASE_URL=http://127.0.0.1:8443
    set CEREBUS_OPERATOR_TOKEN=<token from the operator provisioning command>
    py -3 scripts/ba55_browser_acceptance.py --screenshots-dir <dir>

Exit code 0 only when every assertion passed.  The JSON result is written to
--results-file (default: <screenshots-dir>/BROWSER_ACCEPTANCE.json).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Recorder:
    """Collects assertion outcomes so the run produces evidence, not a verdict."""

    def __init__(self) -> None:
        self.checks: list[dict] = []

    def check(self, name: str, condition: bool, detail: str = "") -> bool:
        self.checks.append({"check": name, "passed": bool(condition), "detail": detail})
        print(f"[{'PASS' if condition else 'FAIL'}] {name} {detail}", flush=True)
        return bool(condition)

    @property
    def passed(self) -> bool:
        return all(item["passed"] for item in self.checks)


def _base_url() -> str:
    return (os.getenv("CEREBUS_BASE_URL") or "").strip().rstrip("/")


def _token(args: argparse.Namespace) -> str:
    if args.token_file:
        value = Path(args.token_file).read_text(encoding="utf-8").strip()
    else:
        value = (os.getenv("CEREBUS_OPERATOR_TOKEN") or "").strip()
    if value.lower().startswith("bearer "):
        value = value[7:].strip()
    return value


def _login(page, base: str, token: str) -> None:
    page.goto(f"{base}/cerebus", wait_until="domcontentloaded")
    page.wait_for_selector("#login-screen", state="visible", timeout=15000)
    page.fill("#token-input", token)
    page.click("#login-btn")
    page.wait_for_selector("#app-shell", state="visible", timeout=20000)


def _shot(page, directory: Path, name: str) -> str:
    # The credential lives in page memory only; the input is cleared anyway so a
    # screenshot can never contain it.
    try:
        page.fill("#token-input", "")
    except Exception:
        pass
    path = directory / f"{name}.png"
    page.screenshot(path=str(path), full_page=False)
    return str(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BA-55 browser acceptance")
    parser.add_argument("--base-url", default=_base_url())
    parser.add_argument("--token-file", default=None)
    parser.add_argument("--screenshots-dir", default=None)
    parser.add_argument("--results-file", default=None)
    args = parser.parse_args(argv)

    base = (args.base_url or "").strip().rstrip("/")
    token = _token(args)
    if not base:
        raise SystemExit("CEREBUS_BASE_URL or --base-url is required")
    if not token:
        raise SystemExit("CEREBUS_OPERATOR_TOKEN or --token-file is required")

    screenshots = Path(
        args.screenshots_dir
        or ROOT / "implementation/forge/book_v/private_deployment_qualification_1/screenshots"
    )
    screenshots.mkdir(parents=True, exist_ok=True)
    results_file = Path(args.results_file or screenshots / "BROWSER_ACCEPTANCE.json")

    from playwright.sync_api import sync_playwright

    recorder = Recorder()
    results: dict = {
        "build": "BA-55",
        "base_url": base,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "screenshots": [],
    }

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)

        # -- 1. refusal of a wrong credential -----------------------------
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        page.goto(f"{base}/cerebus", wait_until="domcontentloaded")
        page.fill("#token-input", "not-a-valid-operator-token")
        page.click("#login-btn")
        try:
            page.wait_for_function(
                "() => (document.querySelector('#login-status')?.textContent || '').trim().length > 0",
                timeout=8000,
            )
        except Exception:
            pass
        status_text = (page.text_content("#login-status") or "").strip()
        recorder.check(
            "wrong credential is refused",
            bool(status_text)
            and page.query_selector("#app-shell") is not None
            and not page.is_visible("#app-shell"),
            f"login status={status_text!r}",
        )
        recorder.check(
            "refusal message leaks no credential or reason detail",
            "not-a-valid-operator-token" not in status_text
            and "revoked" in status_text.lower(),
            f"login status={status_text!r}",
        )
        context.close()

        # -- 2. secure operator login --------------------------------------
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        http_failures: list[str] = []

        def _on_response(response) -> None:
            if "/forge/v1/" in response.url and response.status >= 400:
                http_failures.append(f"{response.status} {response.url}")

        page.on("response", _on_response)
        _login(page, base, token)
        recorder.check("operator login reaches the application shell", page.is_visible("#app-shell"))
        results["screenshots"].append(_shot(page, screenshots, "01_ask_screen"))

        # -- 3. Ask CEREBUS: a canonical answer, then a governed refusal ----
        with page.expect_response(lambda r: "/forge/v1/ask" in r.url and r.request.method == "POST") as ask_info:
            page.fill("#question-input", "What structural levels are defined by the gold game model on XAUUSD?")
            page.click("#ask-btn")
        ask_response = ask_info.value
        ask_body = ask_response.json()
        page.wait_for_timeout(800)
        recorder.check(
            "canonical ask returns HTTP 200",
            ask_response.status == 200,
            f"outcome={ask_body.get('outcome')}",
        )
        recorder.check(
            "ask response is a governed question outcome",
            ask_body.get("outcome") in {"ANSWER", "REFUSAL"},
            f"stage={ask_body.get('stage')}",
        )
        recorder.check(
            "rendered answer area is not empty",
            bool((page.text_content("#answer-body") or "").strip()),
        )
        results["screenshots"].append(_shot(page, screenshots, "02_ask_answer"))

        with page.expect_response(lambda r: "/forge/v1/ask" in r.url and r.request.method == "POST") as refusal_info:
            page.fill(
                "#question-input",
                "What is the probability that XAUUSD breaks the Asian high tomorrow?",
            )
            page.click("#ask-btn")
        refusal = refusal_info.value
        refusal_body = refusal.json()
        page.wait_for_timeout(800)
        recorder.check(
            "insufficient-evidence question is refused, not answered",
            refusal.status == 200 and refusal_body.get("outcome") in {"REFUSAL", "RETRIEVAL_REFUSAL", "PROVIDER_REFUSAL"},
            f"outcome={refusal_body.get('outcome')} code={refusal_body.get('code')}",
        )
        results["screenshots"].append(_shot(page, screenshots, "03_governed_refusal"))

        # -- 4. Models -----------------------------------------------------
        with page.expect_response(lambda r: "/forge/v1/models" in r.url) as models_info:
            page.click('.nav-item[data-screen="screen-models"]')
            page.wait_for_timeout(1200)
        models = models_info.value
        models_body = models.json()
        models_text = page.text_content("#models-body") or ""
        registered = [item["model_id"] for item in models_body.get("models", [])]
        recorder.check("models inventory returns HTTP 200", models.status == 200)
        recorder.check(
            "models inventory is non-empty and registry-resolved",
            bool(registered) and all(item.get("registry_resolved") for item in models_body.get("models", [])),
            f"count={len(registered)}",
        )
        recorder.check(
            "gold model is rendered on screen",
            "XAU.GAME.L1_L2_L3.V1" in models_text,
        )
        recorder.check(
            "gold model is identified as materializable",
            any(
                item["model_id"] == "XAU.GAME.L1_L2_L3.V1" and item["materializable"]
                for item in models_body.get("models", [])
            ),
        )
        results["screenshots"].append(_shot(page, screenshots, "04_models"))

        # -- 5. Research ---------------------------------------------------
        # Exact endpoint, not a substring: the page also requests
        # /forge/v1/research/statistics in the same Promise.all, and a substring
        # predicate would accept whichever response arrived first, then judge the
        # research inventory by the statistics payload (count=0).
        with page.expect_response(
            lambda r: r.url.split("?")[0].endswith("/forge/v1/research")
        ) as research_info:
            page.click('.nav-item[data-screen="screen-research"]')
            page.wait_for_timeout(1200)
        research = research_info.value
        research_body = research.json()
        research_text = page.text_content("#research-body") or ""
        evidence_ids = [item["evidence_id"] for item in research_body.get("evidence", [])]
        recorder.check("research inventory returns HTTP 200", research.status == 200)
        recorder.check("research inventory carries evidence", bool(evidence_ids), f"count={len(evidence_ids)}")
        recorder.check(
            "research is rendered on screen",
            bool(evidence_ids) and evidence_ids[0] in research_text,
        )
        statistics_response = page.request.get(f"{base}/forge/v1/research/statistics", headers={"Authorization": f"Bearer {token}"})
        statistics = statistics_response.json()
        recorder.check(
            "statistics endpoint returns HTTP 200",
            statistics_response.status == 200,
            f"gate={statistics.get('gate')}",
        )
        entries = statistics.get("statistics", [])
        recorder.check(
            "statistics are labelled unratified with their source identity",
            bool(entries)
            and all(
                entry.get("ratification") == "UNRATIFIED"
                and entry.get("gate") == "EV-GATE-09"
                and entry.get("content_digest")
                and entry.get("statistic", {}).get("sample_size")
                for entry in entries
            ),
            f"count={len(entries)}",
        )
        recorder.check(
            "no statistic is presented as an unconditional trading probability",
            all(
                entry.get("statistic", {}).get("conditioning_event")
                and "unconditional" not in json.dumps(entry).lower()
                for entry in entries
            ),
        )
        results["screenshots"].append(_shot(page, screenshots, "05_research"))

        # -- 6. Markets ----------------------------------------------------
        with page.expect_response(lambda r: "/forge/v1/markets" in r.url) as markets_info:
            page.click('.nav-item[data-screen="screen-markets"]')
            page.wait_for_timeout(1200)
        markets = markets_info.value
        markets_body = markets.json()
        markets_text = page.text_content("body") or ""
        recorder.check("markets surface returns HTTP 200", markets.status == 200)
        recorder.check(
            "live-market unavailability is stated, not fabricated",
            any(
                instrument.get("state") in {"CONFIGURED_NOT_QUALIFIED", "NOT_CONFIGURED", "UNAVAILABLE", "STALE"}
                or instrument.get("qualification", {}).get("provider_qualified") is False
                for instrument in markets_body.get("instruments", markets_body.get("markets", []))
            )
            or "not qualified" in markets_text.lower(),
            f"count={len(markets_body.get('instruments', markets_body.get('markets', [])))}",
        )
        results["screenshots"].append(_shot(page, screenshots, "06_markets"))

        # -- 7. System readiness -------------------------------------------
        page.click('.nav-item[data-screen="screen-system"]')
        page.wait_for_timeout(1500)
        # The application-level readiness payload is requested directly: the
        # screen also shows the Ask readiness, and the dependency set proven
        # here must be the application composition's own report.
        readiness = page.request.get(
            f"{base}/forge/v1/application/readiness",
            headers={"Authorization": f"Bearer {token}"},
        )
        readiness_body = readiness.json()
        recorder.check(
            "readiness reports each dependency",
            readiness.status in (200, 503) and "dependencies" in readiness_body,
            f"status={readiness_body.get('status')}",
        )
        coordinator = readiness_body.get("dependencies", {})
        recorder.check(
            "readiness includes persistence, corpus and inference",
            {"persistence", "corpus", "inference", "authentication", "snapshots"}
            <= set(coordinator),
            detail=",".join(sorted(coordinator)),
        )
        recorder.check(
            "readiness reports the private-staging persistence as durable",
            coordinator.get("persistence", {}).get("durable") is True,
        )
        recorder.check(
            "readiness screen renders content",
            bool((page.text_content("#readiness-body") or "").strip()),
        )
        results["screenshots"].append(_shot(page, screenshots, "07_readiness"))

        # -- 8. Logout ends the session ------------------------------------
        page.click("#logout-btn")
        page.wait_for_timeout(1000)
        recorder.check("logout returns to the login screen", page.is_visible("#login-screen"))
        context.close()

        # -- 9. Mobile navigation ------------------------------------------
        mobile = browser.new_context(viewport={"width": 390, "height": 844})
        mobile_page = mobile.new_page()
        _login(mobile_page, base, token)
        recorder.check("mobile login reaches the application shell", mobile_page.is_visible("#app-shell"))
        mobile_page.click("#menu-toggle")
        mobile_page.wait_for_timeout(500)
        mobile_page.click('.nav-item[data-screen="screen-models"]')
        mobile_page.wait_for_timeout(1200)
        recorder.check(
            "mobile navigation opens the models screen",
            mobile_page.is_visible("#screen-models"),
        )
        results["screenshots"].append(_shot(mobile_page, screenshots, "08_mobile_models"))
        mobile.close()

        # -- 10. Session expiry is bounded and enforced ---------------------
        # A revoked session is exercised by the rehearsal script; here the
        # browser proves the credential is not persisted between reloads.
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        page.goto(f"{base}/cerebus", wait_until="domcontentloaded")
        recorder.check(
            "credential is not persisted in browser storage",
            page.evaluate(
                "() => (window.sessionStorage.length + window.localStorage.length) === 0"
            ),
        )
        context.close()
        browser.close()

    results["checks"] = recorder.checks
    results["unexpected_http_failures"] = http_failures
    results["finished_at"] = datetime.now(timezone.utc).isoformat()
    results["passed"] = recorder.passed and not http_failures
    results_file.parent.mkdir(parents=True, exist_ok=True)
    results_file.write_text(json.dumps(results, indent=2, sort_keys=True), encoding="utf-8")
    print(f"results written to {results_file}")
    return 0 if results["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
