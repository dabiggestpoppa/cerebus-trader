"""BA-60.1 real browser acceptance for Gold sequence integrity and real M5.

Runs against the private staging deployment (Playwright Chromium, headless)
and exercises the eight required scenarios:

* developing rekey awaiting M5 evidence (real MT5 archive, 2026-03-12)
* valid Seed Reload (real MT5 archive, 2026-05-05)
* completed rekey (real MT5 archive, 2026-06-15)
* failed Seed Reload (explicitly labelled controlled fixture provider
  ``ba601_fixture_failed_reload``, 2026-01-06; absent from sampled real data)
* incomplete M5 data (real MT5 archive, 2026-10-02)
* provider switching (real MT5 vs recorded Dukascopy, 2026-02-10)
* historical governed model snapshot (real MT5 archive, 2026-06-15)
* historical Ask with exact structural coordinates (real MT5, 2026-06-15)

It also verifies M5 chart timeframe rendering, replay Back/Forward, and a
fail-closed historical statistic refusal.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]

PROVIDER_REAL = "mt5_xauusd_pro"
PROVIDER_DUKA = "dukascopy"
PROVIDER_FIXTURE = "ba601_fixture_failed_reload"
MODEL_ID = "XAU.GAME.L1_L2_L3.V1"

CUTOFF_DEVELOPING = "2026-03-12T16:00:00Z"
CUTOFF_VALID_RELOAD = "2026-05-05T16:00:00Z"
CUTOFF_COMPLETED_REKEY = "2026-06-15T16:00:00Z"
CUTOFF_FAILED_RELOAD = "2026-01-06T07:00:00Z"
CUTOFF_INCOMPLETE_M5 = "2026-10-02T16:00:00Z"
CUTOFF_PROVIDER_SWITCH = "2026-02-10T21:00:00Z"


def _shot(page, directory: Path, name: str) -> str:
    path = directory / f"{name}.png"
    page.screenshot(path=str(path), full_page=False)
    return str(path)


def _url_parts(url: str) -> tuple[str, dict[str, list[str]]]:
    parsed = urlparse(url)
    return parsed.path, parse_qs(parsed.query)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BA-60.1 browser acceptance")
    parser.add_argument("--base-url", default="http://127.0.0.1:8443")
    parser.add_argument("--token-file", required=True)
    parser.add_argument(
        "--screenshots-dir",
        default=str(
            ROOT
            / "implementation/forge/book_v/private_release_candidate_1/ba601_screenshots"
        ),
    )
    args = parser.parse_args(argv)

    base = args.base_url.rstrip("/")
    token = Path(args.token_file).read_text(encoding="utf-8").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    screenshots = Path(args.screenshots_dir)
    screenshots.mkdir(parents=True, exist_ok=True)

    results: dict = {
        "build": "BA-60.1",
        "base_url": base,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "scenarios": {},
        "controlled_fixtures": {
            PROVIDER_FIXTURE: {
                "reason": "No completed break + qualifying revisit without recovery was found at sampled real MT5 cutoffs; controlled H1 fixture imported under a separate provider identity.",
                "cutoff": CUTOFF_FAILED_RELOAD,
            }
        },
        "checks": [],
        "screenshots": [],
        "requests": [],
        "console_errors": [],
        "http_failures": [],
    }

    def check(name: str, condition: bool, detail: str = "") -> None:
        results["checks"].append(
            {"check": name, "passed": bool(condition), "detail": detail}
        )
        print(f"[{'PASS' if condition else 'FAIL'}] {name} {detail}", flush=True)

    def eq(name: str, actual, expected, detail: str = "") -> None:
        check(name, actual == expected, f"actual={actual!r} expected={expected!r} {detail}".strip())

    def contains(name: str, text: str, needle: str, detail: str = "") -> None:
        check(name, needle in (text or ""), f"needle={needle!r} {detail}".strip())

    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 5200})
        page = context.new_page()
        console_errors: list[str] = []
        http_failures: list[str] = []
        expected_http_failures: list[str] = []
        requests: list[dict] = []

        expected_console_errors: list[str] = []

        def on_console(message) -> None:
            if message.type != "error":
                return
            text = message.text
            # Initial unselected-provider bars (409) and expected missing
            # snapshots for the other provider (404) are documented expected
            # network states; all other console errors still fail acceptance.
            if "Failed to load resource" in text and ("status of 404" in text or "status of 409" in text):
                expected_console_errors.append(text)
                return
            console_errors.append(text)

        page.on("console", on_console)
        page.on("pageerror", lambda error: console_errors.append(f"pageerror: {error}"))

        def on_request(request) -> None:
            if "/forge/v1/" not in request.url:
                return
            entry = {"method": request.method, "url": request.url}
            if request.method == "POST":
                try:
                    entry["json"] = request.post_data_json
                except Exception:
                    entry["body"] = request.post_data
            requests.append(entry)
            results["requests"].append(entry)

        def on_response(response) -> None:
            if "/forge/v1/" in response.url and response.status >= 400:
                path, _ = _url_parts(response.url)
                if response.status == 404 and path.endswith("/snapshot"):
                    return
                if (
                    response.status == 409
                    and path.endswith("/markets/XAUUSD/bars")
                    and "provider=" not in response.url
                ):
                    expected_http_failures.append(f"{response.status} {response.url}")
                    return
                http_failures.append(f"{response.status} {response.url}")

        page.on("request", on_request)
        page.on("response", on_response)

        def wait_js(js: str, *, arg=None, timeout: float = 45000, desc: str = "") -> None:
            deadline = time.time() + timeout / 1000.0
            last_error = None
            while time.time() < deadline:
                try:
                    if page.evaluate(js, arg):
                        return
                except Exception as exc:
                    last_error = exc
                time.sleep(0.12)
            raise TimeoutError(f"wait_js timeout {desc or js[:90]} last={last_error!r}")

        def structure_state() -> dict:
            return page.evaluate(
                "() => (state && state.chart && state.chart.structure) ? JSON.parse(JSON.stringify(state.chart.structure)) : null"
            )

        def select_provider(provider_id: str) -> None:
            page.select_option("#replay-provider", provider_id)
            wait_js(
                """(p) => state && state.replay && state.replay.provider === p
                    && state.chart && state.chart.structure
                    && state.chart.structure.provider === p""",
                arg=provider_id,
                desc=f"provider {provider_id}",
            )

        def set_cutoff(iso: str, provider_id: str) -> dict:
            page.fill("#replay-date", iso[:16] + "Z")
            page.click("#replay-apply")
            wait_js(
                """(a) => state && state.replay && state.replay.provider === a.provider
                    && state.replay.cutoff === a.cutoff
                    && state.chart && state.chart.bars
                    && state.chart.bars.length > 0
                    && state.chart.structure
                    && state.chart.structure.provider === a.provider
                    && state.chart.structure.cutoff === a.cutoff
                    && (document.querySelector('#chart-gold')?.textContent || '').includes(a.cutoff)""",
                arg={"provider": provider_id, "cutoff": iso},
                desc=f"cutoff {iso} provider {provider_id}",
            )
            return structure_state()

        def open_screen(screen_id: str) -> None:
            page.click(f'.nav-item[data-screen="{screen_id}"]')
            page.wait_for_selector(f"#{screen_id}.active", timeout=10000)

        def ask(question: str) -> tuple[dict, dict, str]:
            open_screen("screen-ask")
            before = len(requests)
            page.fill("#question-input", question)
            with page.expect_response(
                lambda response: response.request.method == "POST"
                and response.url.endswith("/forge/v1/ask"),
                timeout=90000,
            ) as response_info:
                page.click("#ask-btn")
            response = response_info.value
            body = response.json()
            wait_js("() => !state.isAsking", timeout=30000, desc="ask finished")
            time.sleep(0.15)
            post = next(
                (item for item in requests[before:] if item["method"] == "POST" and item["url"].endswith("/forge/v1/ask")),
                {},
            )
            return post.get("json") or {}, body, (page.text_content("#answer-body") or "")

        def bars_meta() -> dict:
            return page.evaluate(
                """() => ({
                    timeframe: state.chart.timeframe,
                    provider: state.replay.provider,
                    cutoff: state.replay.cutoff,
                    count: (state.chart.bars || []).length,
                    last_close: (state.chart.bars || []).length ? state.chart.bars[state.chart.bars.length - 1].ct : null,
                    max_close: (state.chart.bars || []).reduce((m, b) => (b.ct > m ? b.ct : m), ""),
                })"""
            )

        # ------------------------------------------------------------------ login
        page.goto(f"{base}/cerebus", wait_until="domcontentloaded")
        page.wait_for_selector("#login-screen", state="visible", timeout=15000)
        page.fill("#token-input", token)
        page.click("#login-btn")
        page.wait_for_selector("#app-shell", state="visible", timeout=20000)
        check("1. operator signs in", page.is_visible("#app-shell"))

        page.click('.nav-item[data-screen="screen-chart"]')
        page.wait_for_selector("#chart-gold", timeout=15000)
        wait_js(
            """() => {
                const sel = document.querySelector('#replay-provider');
                return sel && Array.from(sel.options).some((o) => o.value === 'mt5_xauusd_pro');
            }""",
            timeout=45000,
            desc="provider options loaded",
        )
        select_provider(PROVIDER_REAL)
        eq("1b. selected real historical provider", page.evaluate("() => state.replay.provider"), PROVIDER_REAL)
        check(
            "1c. real provider latest structure available",
            (structure_state() or {}).get("status") == "AVAILABLE",
            str((structure_state() or {}).get("reason")),
        )

        # ------------------------------------------- scenario 1: developing rekey
        s = set_cutoff(CUTOFF_DEVELOPING, PROVIDER_REAL)
        l1 = s["layers"]["L1"]
        l3 = s["layers"]["L3"]
        rekey = l3["rekey"]
        concepts = l1["concepts"]
        eq("2. developing: provider", s["provider"], PROVIDER_REAL)
        eq("2b. developing: cutoff", s["cutoff"], CUTOFF_DEVELOPING)
        eq("2c. developing: L1 source M5", l1["source_timeframe"], "M5")
        eq("2d. developing: L1 setup", l1["setup"], "STANDARD REKEY — LONG")
        eq("2e. developing: L1 action", l1["action"], "M5 RE-ENTRY")
        eq("2f. developing: structural setup recognized", concepts["structural_setup_recognition"]["recognized"], True)
        eq("2g. developing: structural rekey status", concepts["structural_rekey_status"], "STRUCTURAL_CONFIRMED")
        eq("2h. developing: required confirmation timeframe", concepts["required_confirmation_timeframe"], "M5")
        eq("2i. developing: observed confirmation NOT_OBSERVED", concepts["observed_confirmation_evidence"]["status"], "NOT_OBSERVED")
        eq("2j. developing: entry eligibility", concepts["entry_eligibility"], "NOT_ELIGIBLE")
        eq("2k. developing: rekey state DEVELOPING", rekey["state"], "DEVELOPING")
        eq("2l. developing: rekey source L1", rekey["source_state"], "L1")
        eq("2m. developing: H1 never claims M5 confirmation", rekey["confirmation_status"], "NOT_OBSERVED")
        eq("2n. developing: rekey entry NOT_ELIGIBLE", rekey["entry_eligibility"], "NOT_ELIGIBLE")
        check("2o. developing: rekey invalidation defined", bool((rekey.get("invalidation") or {}).get("price")))
        final_m5 = l1.get("final_m5_candle") or {}
        check("2p. developing: final M5 opens 02:55 NY", final_m5.get("open_time_ny", "").endswith("02:55:00-04:00"), final_m5.get("open_time_ny"))
        eq("2q. developing: final M5 closes 03:00 NY", final_m5.get("close_time"), "2026-03-12T07:00:00Z")
        eq("2r. developing: M5 evidence available", s["m5_evidence"]["available"], True)
        dom = page.text_content("#chart-gold") or ""
        for needle in ["STANDARD REKEY — LONG", "M5 RE-ENTRY", "M5 REQUIRED", "NOT_OBSERVED", "NOT_ELIGIBLE", "structural rekey status", "required confirmation", "final M5 candle"]:
            contains(f"3. developing DOM shows {needle}", dom, needle)
        results["screenshots"].append(_shot(page, screenshots, "01_developing_rekey_awaiting_m5"))
        results["scenarios"]["developing_rekey_awaiting_m5"] = {
            "data_class": "REAL_OPERATOR_MT5",
            "provider": PROVIDER_REAL,
            "cutoff": s["cutoff"],
            "l1": {"status": l1["status"], "source_timeframe": l1["source_timeframe"], "setup": l1["setup"], "action": l1["action"], "final_m5_candle": final_m5, "concepts": concepts},
            "rekey": rekey,
        }

        req, body, ask_dom = ask("What is the historical rekey state at this time?")
        data = body.get("data") or {}
        facts = data.get("facts") or {}
        eq("4. developing Ask: provider context", req.get("provider"), PROVIDER_REAL)
        eq("4b. developing Ask: cutoff context", req.get("as_of"), CUTOFF_DEVELOPING)
        eq("4c. developing Ask: outcome ANSWER", body.get("outcome"), "ANSWER")
        eq("4d. developing Ask: state DEVELOPING", facts.get("state"), "DEVELOPING")
        eq("4e. developing Ask: required timeframe M5", facts.get("required_confirmation_timeframe"), "M5")
        eq("4f. developing Ask: confirmation NOT_OBSERVED", facts.get("confirmation_status"), "NOT_OBSERVED")
        eq("4g. developing Ask: entry NOT_ELIGIBLE", facts.get("entry_eligibility"), "NOT_ELIGIBLE")
        contains("4h. developing Ask DOM: M5", ask_dom, "M5")
        contains("4i. developing Ask DOM: NOT_OBSERVED", ask_dom, "NOT_OBSERVED")
        contains("4j. developing Ask DOM: NOT_ELIGIBLE", ask_dom, "NOT_ELIGIBLE")
        results["screenshots"].append(_shot(page, screenshots, "02_developing_rekey_ask"))

        # ------------------------------------------------- scenario 2: valid Seed Reload
        open_screen("screen-chart")
        s = set_cutoff(CUTOFF_VALID_RELOAD, PROVIDER_REAL)
        seed = s["layers"]["L3"]["seed"]
        events = seed.get("events") or []
        event_names = [e["event"] for e in events]
        eq("5. valid reload: break triggered", seed["break_triggered"], True)
        eq("5b. valid reload: break close candle", (seed.get("break_event") or {}).get("candle_close"), "2026-04-29T13:00:00Z")
        eq("5c. valid reload: revisit candle", (seed.get("revisit_event") or {}).get("candle_close"), "2026-04-30T09:00:00Z")
        eq("5d. valid reload: recovery candle", (seed.get("recovery_event") or {}).get("candle_close"), "2026-04-30T14:00:00Z")
        eq("5e. valid reload: triggered", seed["reload_triggered"], True)
        check("5f. valid reload: chronological event order", event_names == ["SEED_ESTABLISHED", "DIRECTIONAL_BREAK", "RELOAD_REVISIT", "RELOAD_RECOVERY", "RELOAD_COMPLETED"], str(event_names))
        check("5g. valid reload: recovery after revisit", (seed["recovery_event"]["timestamp"] > seed["revisit_event"]["timestamp"]), "timestamps")
        dom = page.text_content("#chart-gold") or ""
        for needle in ["SEED_ESTABLISHED", "DIRECTIONAL_BREAK", "RELOAD_REVISIT", "RELOAD_RECOVERY", "RELOAD_COMPLETED", "2026-04-30T14:00:00Z", "Seed reload chronology", "same_bar_as_revisit=false"]:
            contains(f"6. valid reload DOM shows {needle}", dom, needle)
        results["screenshots"].append(_shot(page, screenshots, "03_valid_seed_reload"))
        results["scenarios"]["valid_seed_reload"] = {
            "data_class": "REAL_OPERATOR_MT5",
            "provider": PROVIDER_REAL,
            "cutoff": s["cutoff"],
            "seed": {"high": seed["high"], "low": seed["low"], "direction": seed["direction"], "rekey_25": seed["rekey_25"], "rekey_50": seed["rekey_50"], "break_triggered": seed["break_triggered"], "reload_visited": seed["reload_visited"], "reload_triggered": seed["reload_triggered"], "events": events},
            "rekey": s["layers"]["L3"]["rekey"],
        }

        # -------------------------------------------- scenario 3: completed rekey
        s = set_cutoff(CUTOFF_COMPLETED_REKEY, PROVIDER_REAL)
        l1 = s["layers"]["L1"]
        rekey = s["layers"]["L3"]["rekey"]
        eq("7. completed rekey: state CONFIRMED", rekey["state"], "CONFIRMED")
        eq("7b. completed rekey: source L3.SEED_RELOAD", rekey["source_state"], "L3.SEED_RELOAD")
        eq("7c. completed rekey: structural state", rekey["structural_state"], "CONFIRMED")
        eq("7d. completed rekey: confirmation timeframe H1", rekey["required_confirmation_timeframe"], "H1")
        eq("7e. completed rekey: confirmation observed", rekey["confirmation_observed"], True)
        eq("7f. completed rekey: recovery evidence candle", (rekey.get("confirmation_evidence") or {}).get("candle_close"), "2026-04-30T14:00:00Z")
        eq("7g. completed rekey: entry NOT_ELIGIBLE", rekey["entry_eligibility"], "NOT_ELIGIBLE")
        eq("7h. completed rekey: invalidation 68%", (rekey.get("invalidation") or {}).get("price"), "4721.45")
        eq("7i. completed rekey: L1 M5 range still active", l1["source_timeframe"], "M5")
        check("7j. completed rekey: final M5 02:55 NY", (l1.get("final_m5_candle") or {}).get("open_time_ny", "").endswith("02:55:00-04:00"), (l1.get("final_m5_candle") or {}).get("open_time_ny"))
        dom = page.text_content("#chart-gold") or ""
        for needle in ["CONFIRMED", "L3.SEED_RELOAD", "L3_STRUCTURAL_STATE_ONLY_REQUIRES_L1_EXECUTION", "4721.45", "rekey confirmation evidence", "2026-04-30T14:00:00Z"]:
            contains(f"8. completed rekey DOM shows {needle}", dom, needle)
        results["screenshots"].append(_shot(page, screenshots, "04_completed_rekey"))
        results["scenarios"]["completed_rekey"] = {
            "data_class": "REAL_OPERATOR_MT5",
            "provider": PROVIDER_REAL,
            "cutoff": s["cutoff"],
            "l1": {"source_timeframe": l1["source_timeframe"], "final_m5_candle": l1.get("final_m5_candle"), "asian_range": l1.get("asian_range")},
            "rekey": rekey,
        }

        # ------------------------------------ scenario 4: failed Seed Reload fixture
        select_provider(PROVIDER_FIXTURE)
        s = set_cutoff(CUTOFF_FAILED_RELOAD, PROVIDER_FIXTURE)
        seed = s["layers"]["L3"]["seed"]
        rekey = s["layers"]["L3"]["rekey"]
        eq("9. failed reload fixture: provider labelled", s["provider"], PROVIDER_FIXTURE)
        eq("9b. failed reload fixture: seed high", seed["high"], "3640.00")
        eq("9c. failed reload fixture: seed low", seed["low"], "3600.00")
        eq("9d. failed reload fixture: 25%", seed["rekey_25"], "3630.00")
        eq("9e. failed reload fixture: 50%", seed["rekey_50"], "3620.00")
        eq("9f. failed reload fixture: break triggered", seed["break_triggered"], True)
        eq("9g. failed reload fixture: revisit visited", seed["reload_visited"], True)
        eq("9h. failed reload fixture: reload NOT triggered", seed["reload_triggered"], False)
        eq("9i. failed reload fixture: break close evidence", (seed.get("break_event") or {}).get("evidence", {}).get("close"), "3648.00")
        eq("9j. failed reload fixture: revisit close evidence", (seed.get("revisit_event") or {}).get("evidence", {}).get("close"), "3622.00")
        names = [e["event"] for e in (seed.get("events") or [])]
        check("9k. failed reload fixture: no recovery event", names == ["SEED_ESTABLISHED", "DIRECTIONAL_BREAK", "RELOAD_REVISIT"], str(names))
        eq("9l. failed reload fixture: rekey DEVELOPING", rekey["state"], "DEVELOPING")
        eq("9m. failed reload fixture: source L3.SEED_BREAK", rekey["source_state"], "L3.SEED_BREAK")
        eq("9n. failed reload fixture: confirmation NOT_CONFIRMED", rekey["confirmation_status"], "NOT_CONFIRMED")
        dom = page.text_content("#chart-gold") or ""
        for needle in ["3640.00", "3600.00", "3630.00", "3620.00", "3648.00", "3622.00", "L3.SEED_BREAK", "RELOAD_REVISIT"]:
            contains(f"10. failed reload DOM shows {needle}", dom, needle)
        check("10b. failed reload DOM has no recovery event", "RELOAD_RECOVERY" not in dom)
        results["screenshots"].append(_shot(page, screenshots, "05_failed_seed_reload_fixture"))
        results["scenarios"]["failed_seed_reload"] = {
            "data_class": "CONTROLLED_FIXTURE",
            "provider": PROVIDER_FIXTURE,
            "cutoff": s["cutoff"],
            "note": "Controlled H1 fixture, explicitly identified by provider id; no failed Seed Reload was found at sampled real MT5 cutoffs.",
            "seed": {"high": seed["high"], "low": seed["low"], "direction": seed["direction"], "rekey_25": seed["rekey_25"], "rekey_50": seed["rekey_50"], "break_triggered": seed["break_triggered"], "reload_visited": seed["reload_visited"], "reload_triggered": seed["reload_triggered"], "events": seed.get("events")},
            "rekey": rekey,
        }

        # ------------------------------------------- scenario 5: incomplete M5 data
        select_provider(PROVIDER_REAL)
        s = set_cutoff(CUTOFF_INCOMPLETE_M5, PROVIDER_REAL)
        l1 = s["layers"]["L1"]
        eq("11. incomplete: L1 INCOMPLETE", l1["status"], "INCOMPLETE")
        eq("11b. incomplete: M5 reason", l1["reason"], "ASIAN_SESSION_M5_INCOMPLETE")
        check("11c. incomplete: final M5 candle absent", l1.get("final_m5_candle") is None)
        eq("11d. incomplete: refinement says final absent", l1["m5_refinement"]["final_candle_present"], False)
        eq("11e. incomplete: M5 slots missing", l1["m5_refinement"]["session_present_slots"], 84)
        missing = (s.get("data_quality") or {}).get("missing_required_windows") or []
        check("11f. incomplete: L1 M5 missing window propagated", any(w.get("layer") == "L1" and w.get("source_timeframe") == "M5" and w.get("missing_slots") == 12 for w in missing), str(missing[:2]))
        dom = page.text_content("#chart-gold") or ""
        for needle in ["ASIAN_SESSION_M5_INCOMPLETE", "INCOMPLETE", "84/96", "missing 12", "not present"]:
            contains(f"12. incomplete DOM shows {needle}", dom, needle)
        results["screenshots"].append(_shot(page, screenshots, "06_incomplete_m5_data"))
        results["scenarios"]["incomplete_data"] = {
            "data_class": "REAL_OPERATOR_MT5",
            "provider": PROVIDER_REAL,
            "cutoff": s["cutoff"],
            "state": s.get("state"),
            "l1": {"status": l1["status"], "reason": l1["reason"], "completeness": l1.get("completeness"), "final_m5_candle": l1.get("final_m5_candle"), "m5_refinement": l1.get("m5_refinement")},
            "missing_required_windows": missing,
        }

        # ---------------------------------------- scenario 6: provider switching
        s = set_cutoff(CUTOFF_PROVIDER_SWITCH, PROVIDER_REAL)
        mt5_l1 = s["layers"]["L1"]
        eq("13. provider switch: MT5 provider", s["provider"], PROVIDER_REAL)
        eq("13b. provider switch: MT5 M5 available", s["m5_evidence"]["available"], True)
        eq("13c. provider switch: MT5 L1 source M5", mt5_l1["source_timeframe"], "M5")
        reqs_before = len(requests)
        select_provider(PROVIDER_DUKA)
        s_duka = set_cutoff(CUTOFF_PROVIDER_SWITCH, PROVIDER_DUKA)
        duka_l1 = s_duka["layers"]["L1"]
        eq("13d. provider switch: Dukascopy provider", s_duka["provider"], PROVIDER_DUKA)
        eq("13e. provider switch: Dukascopy M5 unavailable", s_duka["m5_evidence"]["available"], False)
        eq("13f. provider switch: Dukascopy L1 source H1", duka_l1["source_timeframe"], "H1")
        check("13g. provider switch: no mixed providers", s_duka["provider"] == PROVIDER_DUKA and duka_l1["source_timeframe"] == "H1")
        check(
            "13h. provider switch: Dukascopy requests scoped",
            any("provider=dukascopy" in item["url"] and "structure" in item["url"] for item in requests[reqs_before:])
            and any("timeframe=H1" in item["url"] and "provider=dukascopy" in item["url"] for item in requests[reqs_before:]),
        )
        open_screen("screen-intel")
        page.wait_for_selector("#intel-body", timeout=15000)
        wait_js(
            """() => state && state.intel && state.intel.structure
                && state.intel.structure.provider === 'dukascopy'
                && state.intel.structure.cutoff === '2026-02-10T21:00:00Z'""",
            timeout=45000,
            desc="intelligence shared provider",
        )
        intel_dom = page.text_content("#intel-body") or ""
        contains("14. provider switch: intelligence shares Dukascopy provider", intel_dom, "dukascopy")
        contains("14b. provider switch: intelligence shows H1 source", intel_dom, "source H1")
        results["screenshots"].append(_shot(page, screenshots, "07_provider_switching_dukascopy"))
        req, body, ask_dom = ask("What was Gold's Asian range at this time?")
        eq("14c. provider switch: Ask uses Dukascopy provider", req.get("provider"), PROVIDER_DUKA)
        eq("14d. provider switch: Ask uses same cutoff", req.get("as_of"), CUTOFF_PROVIDER_SWITCH)
        eq("14e. provider switch: Ask Dukascopy structure source H1", ((body.get("data") or {}).get("facts") or {}).get("source_timeframe"), "H1")

        open_screen("screen-chart")
        select_provider(PROVIDER_REAL)
        s_mt5_again = set_cutoff(CUTOFF_PROVIDER_SWITCH, PROVIDER_REAL)
        eq("14f. provider switch: MT5 restored provider", s_mt5_again["provider"], PROVIDER_REAL)
        eq("14g. provider switch: MT5 M5 active again", s_mt5_again["layers"]["L1"]["source_timeframe"], "M5")
        eq("14h. provider switch: Dukascopy source isolated", s_duka["layers"]["L1"]["source_timeframe"], "H1")
        results["screenshots"].append(_shot(page, screenshots, "08_provider_switching_mt5"))
        results["scenarios"]["provider_switching"] = {
            "data_class": "REAL_RECORDED_PROVIDERS",
            "cutoff": CUTOFF_PROVIDER_SWITCH,
            "mt5": {"provider": PROVIDER_REAL, "m5_available": True, "l1_source": "M5", "asian_range": mt5_l1.get("asian_range")},
            "dukascopy": {"provider": PROVIDER_DUKA, "m5_available": False, "l1_source": "H1", "asian_range": duka_l1.get("asian_range"), "status": s_duka.get("status")},
            "ask_dukascopy_context": {"provider": req.get("provider"), "as_of": req.get("as_of"), "source_timeframe": ((body.get("data") or {}).get("facts") or {}).get("source_timeframe")},
        }

        # ------------------------------------ scenario 7: historical model snapshot
        s = set_cutoff(CUTOFF_COMPLETED_REKEY, PROVIDER_REAL)
        open_screen("screen-models")
        page.wait_for_selector(f'.list-row[data-model="{MODEL_ID}"]', timeout=30000)
        reqs_before = len(requests)
        page.click(f'.list-row[data-model="{MODEL_ID}"]')
        wait_js(
            """() => state && state.modelSnapshot
                && state.modelSnapshot.source_provenance === 'mt5_xauusd_pro'
                && state.modelSnapshot.as_of === '2026-06-15T12:05:00Z'""",
            timeout=45000,
            desc="historical model snapshot",
        )
        snap = page.evaluate("() => JSON.parse(JSON.stringify(state.modelSnapshot))")
        snap_requests = [item for item in requests[reqs_before:] if item["url"].split("?")[0].endswith("/snapshot")]
        check(
            "15. model snapshot: provider and cutoff in request",
            any("provider=mt5_xauusd_pro" in item["url"] and "as_of=2026-06-15T16%3A00%3A00Z" in item["url"] for item in snap_requests),
            str([item["url"] for item in snap_requests][:2]),
        )
        eq("15b. model snapshot: snapshot id", snap.get("snapshot_id"), "XAU.GAME.L1_L2_L3.V1@V1:c8e795432868daab")
        eq("15c. model snapshot: provider provenance", snap.get("source_provenance"), PROVIDER_REAL)
        eq("15d. model snapshot: provenance class", snap.get("provenance_class"), "FIXTURE_REPLAY")
        eq("15e. model snapshot: input M5 seed bars", snap.get("input_bar_count"), 96)
        eq("15f. model snapshot: seed bar count", (snap.get("seed") or {}).get("bar_count"), 96)
        eq("15g. model snapshot: seed high", (snap.get("seed") or {}).get("high"), "4347.53")
        eq("15h. model snapshot: seed low", (snap.get("seed") or {}).get("low"), "4300.94")
        dom = page.text_content("#model-detail") or ""
        for needle in ["XAU.GAME.L1_L2_L3.V1@V1:c8e795432868daab", "mt5_xauusd_pro", "FIXTURE_REPLAY", "2026-06-15T12:05:00Z"]:
            contains(f"16. model snapshot DOM shows {needle}", dom, needle)
        check("16b. model snapshot DOM not HISTORICAL_UNAVAILABLE", "HISTORICAL_UNAVAILABLE" not in dom)
        results["screenshots"].append(_shot(page, screenshots, "09_historical_model_snapshot"))
        results["scenarios"]["historical_model_snapshot"] = {
            "data_class": "REAL_OPERATOR_MT5",
            "provider": PROVIDER_REAL,
            "cutoff": s["cutoff"],
            "snapshot_id": snap.get("snapshot_id"),
            "as_of": snap.get("as_of"),
            "data_cutoff": snap.get("data_cutoff"),
            "model_state": snap.get("model_state"),
            "source_provenance": snap.get("source_provenance"),
            "provenance_class": snap.get("provenance_class"),
            "input_bar_count": snap.get("input_bar_count"),
            "seed": snap.get("seed"),
            "resolution": "FOUND",
        }

        # ------------------------ scenario 8: historical Ask exact coordinates
        l1 = s["layers"]["L1"]
        ar = l1["asian_range"]
        req, body, ask_dom = ask("What was Gold's Asian range at this time?")
        data = body.get("data") or {}
        facts = data.get("facts") or {}
        eq("17. Ask coordinates: provider context", req.get("provider"), PROVIDER_REAL)
        eq("17b. Ask coordinates: cutoff context", req.get("as_of"), CUTOFF_COMPLETED_REKEY)
        eq("17c. Ask coordinates: outcome ANSWER", body.get("outcome"), "ANSWER")
        eq("17d. Ask coordinates: source timeframe M5", facts.get("source_timeframe"), "M5")
        eq("17e. Ask coordinates: exact low", (facts.get("asian_range") or {}).get("low"), ar["low"])
        eq("17f. Ask coordinates: exact high", (facts.get("asian_range") or {}).get("high"), ar["high"])
        eq("17g. Ask coordinates: exact mid", (facts.get("asian_range") or {}).get("mid"), ar["mid"])
        eq("17h. Ask coordinates: exact size", (facts.get("asian_range") or {}).get("size"), ar["size"])
        eq("17i. Ask coordinates: exact tier", facts.get("tier"), l1.get("tier"))
        eq("17j. Ask coordinates: final M5 candle", (facts.get("final_m5_candle") or {}).get("open_time_ny"), l1["final_m5_candle"]["open_time_ny"])
        for needle in [ar["low"], ar["high"], ar["mid"], ar["size"], "02:55", "source M5"]:
            contains(f"18. Ask coordinates DOM shows {needle}", ask_dom, needle)
        check("18b. Ask coordinates DOM shows developing/confirmed distinction", "structural rekey status" in ask_dom and "required confirmation" in ask_dom)
        results["screenshots"].append(_shot(page, screenshots, "10_historical_ask_exact_coordinates"))
        results["scenarios"]["historical_ask_exact_coordinates"] = {
            "data_class": "REAL_OPERATOR_MT5",
            "provider": PROVIDER_REAL,
            "cutoff": CUTOFF_COMPLETED_REKEY,
            "request_context": {"provider": req.get("provider"), "as_of": req.get("as_of")},
            "facts": {
                "source_timeframe": facts.get("source_timeframe"),
                "asian_range": facts.get("asian_range"),
                "tier": facts.get("tier"),
                "relative_state": facts.get("relative_state"),
                "final_m5_candle": facts.get("final_m5_candle"),
                "concepts": facts.get("concepts"),
            },
        }

        # ----------------------- M5 chart timeframe, replay Back/Forward, refusal
        open_screen("screen-chart")
        s = set_cutoff(CUTOFF_COMPLETED_REKEY, PROVIDER_REAL)
        prev_close = (s.get("replay_cursor") or {}).get("previous_eval_close")
        page.select_option("#chart-timeframe", "M5")
        wait_js(
            """() => state.chart.timeframe === 'M5' && state.chart.bars
                && state.chart.bars.length > 0
                && state.chart.bars[state.chart.bars.length - 1].ct <= '2026-06-15T16:00:00Z'""",
            timeout=45000,
            desc="M5 chart bars",
        )
        meta = bars_meta()
        eq("19. M5 chart: timeframe M5", meta["timeframe"], "M5")
        eq("19b. M5 chart: provider mt5", meta["provider"], PROVIDER_REAL)
        check("19c. M5 chart: bars completed by cutoff", meta["max_close"] <= CUTOFF_COMPLETED_REKEY, str(meta))
        check("19d. M5 chart: last candle closes at cutoff", meta["last_close"] == CUTOFF_COMPLETED_REKEY, str(meta))
        check(
            "19e. M5 chart: request used M5 provider cutoff",
            any("timeframe=M5" in item["url"] and "provider=mt5_xauusd_pro" in item["url"] and "as_of=2026-06-15T16%3A00%3A00Z" in item["url"] for item in requests),
        )
        dom_status = page.text_content("#chart-status") or ""
        contains("19f. M5 chart DOM status shows M5", dom_status, "M5")
        results["screenshots"].append(_shot(page, screenshots, "11_m5_timeframe_replay"))
        page.click("#replay-back")
        wait_js(
            """(c) => state.replay.cutoff === c && state.chart.structure && state.chart.structure.cutoff === c""",
            arg=prev_close,
            timeout=45000,
            desc="replay back",
        )
        before_struct = structure_state()
        eq("20. replay Back: cutoff previous H1 close", before_struct["cutoff"], prev_close)
        eq("20b. replay Back: same provider", before_struct["provider"], PROVIDER_REAL)
        page.click("#replay-forward")
        wait_js(
            """() => state.replay.cutoff === '2026-06-15T16:00:00Z'
                && state.chart.structure && state.chart.structure.cutoff === '2026-06-15T16:00:00Z'""",
            timeout=45000,
            desc="replay forward",
        )
        eq("20c. replay Forward: returns to selected cutoff", structure_state()["cutoff"], CUTOFF_COMPLETED_REKEY)
        eq("20d. replay Forward: same provider", structure_state()["provider"], PROVIDER_REAL)

        req, body, ask_dom = ask("What is the historical win rate statistic at this time?")
        eq("21. historical statistic refused", body.get("outcome"), "REFUSAL")
        eq("21b. historical statistic refusal code", body.get("code"), "UNRATIFIED_HISTORICAL_STATISTIC")
        results["screenshots"].append(_shot(page, screenshots, "12_fail_closed_historical_statistic"))

        results["console_errors"] = console_errors
        results["expected_console_errors"] = expected_console_errors
        results["http_failures"] = http_failures
        results["expected_http_failures"] = expected_http_failures
        results["passed"] = all(item["passed"] for item in results["checks"]) and not console_errors and not http_failures
        results["finished_at"] = datetime.now(timezone.utc).isoformat()
        payload = json.dumps(results, indent=2, sort_keys=True)
        (screenshots / "BA601_BROWSER_ACCEPTANCE.json").write_text(payload, encoding="utf-8")
        print(
            json.dumps(
                {
                    "passed": results["passed"],
                    "checks": len(results["checks"]),
                    "failed": [item for item in results["checks"] if not item["passed"]],
                    "screenshots": len(results["screenshots"]),
                    "console_errors": console_errors,
                    "http_failures": http_failures,
                },
                indent=2,
            )
        )
        browser.close()
        return 0 if results["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
