"""BA-60 real browser acceptance for the Gold historical intelligence workspace.

Validates actual values, completed-by-cutoff temporal correctness and shared
chart / model / intelligence / Ask context against a running deployment.  Three
complete historical scenarios are exercised:

* normal session     2026-11-30T23:00:00Z
* rekey developing   2026-10-07T23:00:00Z
* incomplete data    2026-01-15T20:00:00Z

The script also verifies replay Back / Forward / Reset semantics, layer
visibility, pan-versus-replay separation, six BA-59 research questions and
fail-closed refusals for historical statistics and unsupported questions.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]

NORMAL_CUTOFF = "2026-11-30T23:00:00Z"
REKEY_CUTOFF = "2026-10-07T23:00:00Z"
INCOMPLETE_CUTOFF = "2026-01-15T20:00:00Z"
LATEST_CUTOFF = "2026-12-01T00:00:00Z"

REQUIRED_RESEARCH_QUESTIONS = (
    ("architecture", "Explain the Gold Game architecture."),
    ("seed", "Explain M1 Seed Break and Seed Reload."),
    ("promotion", "Explain the 68-to-80 acceptance state."),
    ("tuesday", "Explain the Tuesday path model."),
    ("quarter_zone", "Explain quarter-zone entry conditions."),
    ("parked", "Explain why 132-to-168 was parked."),
)


def _shot(page, directory: Path, name: str) -> str:
    path = directory / f"{name}.png"
    page.screenshot(path=str(path), full_page=False)
    return str(path)


def _url_parts(url: str) -> tuple[str, dict[str, list[str]]]:
    parsed = urlparse(url)
    return parsed.path, parse_qs(parsed.query)


def _response_match(kind: str, as_of: str | None):
    def predicate(response) -> bool:
        if response.request.method != "GET":
            return False
        path, query = _url_parts(response.url)
        if not path.endswith(kind):
            return False
        if kind == "/bars" and query.get("timeframe", [""])[0] != "H1":
            return False
        value = query.get("as_of", [None])[0]
        if as_of is None:
            return value is None
        return value == as_of

    return predicate


def _request_match(kind: str):
    def predicate(request) -> bool:
        if request.method != "GET":
            return False
        path, _ = _url_parts(request.url)
        return path.endswith(kind)

    return predicate


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BA-60 browser acceptance")
    parser.add_argument("--base-url", default="http://127.0.0.1:8443")
    parser.add_argument("--token-file", required=True)
    parser.add_argument(
        "--screenshots-dir",
        default=str(
            ROOT
            / "implementation/forge/book_v/private_release_candidate_1/ba60_screenshots"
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
        "build": "BA-60",
        "base_url": base,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "checks": [],
        "screenshots": [],
        "scenarios": {},
        "ask": {},
        "research": {},
        "console_errors": [],
        "http_failures": [],
    }

    def check(name: str, condition: bool, detail: str = "") -> None:
        results["checks"].append(
            {"check": name, "passed": bool(condition), "detail": detail}
        )
        print(f"[{'PASS' if condition else 'FAIL'}] {name} {detail}", flush=True)

    def eq(name: str, actual, expected, detail: str = "") -> None:
        check(
            name,
            actual == expected,
            f"actual={actual!r} expected={expected!r}" + (f" {detail}" if detail else ""),
        )

    def contains(name: str, text: str, needle: str, detail: str = "") -> None:
        check(
            name,
            needle in (text or ""),
            f"needle={needle!r} {detail}",
        )

    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        console_errors: list[str] = []
        http_failures: list[str] = []
        expected_snapshot_404s: list[str] = []
        structure_requests: list[str] = []
        snapshot_requests: list[str] = []

        page.on(
            "console",
            lambda message: console_errors.append(message.text)
            if message.type == "error"
            else None,
        )
        page.on("pageerror", lambda error: console_errors.append(f"pageerror: {error}"))

        def on_request(request) -> None:
            path, query = _url_parts(request.url)
            if path.endswith("/structure"):
                structure_requests.append(request.url)
            if path.endswith("/snapshot"):
                snapshot_requests.append(request.url)
            _ = query

        def on_response(response) -> None:
            if "/forge/v1/" in response.url and response.status >= 400:
                path, _ = _url_parts(response.url)
                if response.status == 404 and path.endswith("/snapshot"):
                    expected_snapshot_404s.append(response.url)
                else:
                    http_failures.append(f"{response.status} {response.url}")

        page.on("request", on_request)
        page.on("response", on_response)

        def wait_js(js: str, *, arg=None, timeout: float = 30000, desc: str = "") -> None:
            deadline = time.time() + timeout / 1000.0
            last_error = None
            while time.time() < deadline:
                try:
                    if page.evaluate(js, arg):
                        return
                except Exception as exc:  # navigation/render race; retry until timeout
                    last_error = exc
                time.sleep(0.1)
            raise TimeoutError(f"wait_js timeout {desc or js[:80]} last={last_error!r}")

        # ------------------------------------------------------------------ login
        page.goto(f"{base}/cerebus", wait_until="domcontentloaded")
        page.wait_for_selector("#login-screen", state="visible", timeout=15000)
        page.fill("#token-input", token)
        page.click("#login-btn")
        page.wait_for_selector("#app-shell", state="visible", timeout=20000)
        check("1. operator signs in", page.is_visible("#app-shell"))

        page.click('.nav-item[data-screen="screen-chart"]')
        wait_js(
            """() => {
                const s = document.querySelector('#replay-status');
                const g = document.querySelector('#chart-gold');
                return s && s.dataset.cutoff && g && g.textContent.includes('Calculated structural levels');
            }""",
            timeout=40000,
        )

        def run_control(selector: str, expected_as_of: str | None):
            with page.expect_response(
                _response_match("/structure", expected_as_of), timeout=45000
            ) as structure_info:
                with page.expect_response(
                    _response_match("/bars", expected_as_of), timeout=45000
                ) as bars_info:
                    page.click(selector)
            structure_response = structure_info.value
            bars_response = bars_info.value
            body = structure_response.json()
            bars_body = bars_response.json()
            structure = body.get("structure") or {}
            eval_open = (structure.get("evaluation_bar") or {}).get("open_time") or ""
            cutoff = structure.get("cutoff") or ""
            wait_js(
                """(expected) => {
                    const status = document.querySelector('#replay-status');
                    const gold = document.querySelector('#chart-gold');
                    return status && status.dataset.cutoff === expected.cutoff
                        && gold && gold.textContent.includes(expected.eval_open);
                }""",
                arg={"cutoff": cutoff, "eval_open": eval_open},
                timeout=30000,
            )
            return structure, bars_body, structure_response.status, bars_response.status

        def set_cutoff(iso_cutoff: str):
            page.fill("#replay-date", iso_cutoff[:16] + "Z")
            return run_control("#replay-apply", iso_cutoff)

        def dom_text(selector: str) -> str:
            return page.text_content(selector) or ""

        def status_dataset() -> dict:
            return page.evaluate(
                """() => {
                    const s = document.querySelector('#replay-status');
                    return s ? Object.assign({text: s.textContent}, s.dataset) : {};
                }"""
            )

        def level_rows() -> dict[str, str]:
            return page.evaluate(
                """() => Object.fromEntries(Array.from(
                    document.querySelectorAll('#chart-gold tr[data-level-id]')
                ).map((row) => [
                    row.dataset.levelId,
                    (row.querySelector('td.num') || {}).textContent || ''
                ]))"""
            )

        def bars_match_cutoff(cutoff: str) -> tuple[bool, dict]:
            snapshot = page.evaluate(
                """() => {
                    const bars = (state && state.chart && state.chart.bars) || [];
                    return {
                        count: bars.length,
                        first: bars.length ? bars[0].t : null,
                        last: bars.length ? bars[bars.length - 1].t : null,
                        max_close: bars.reduce(
                            (m, b) => (b.ct > m ? b.ct : m), ''
                        ),
                        last_close: bars.length ? bars[bars.length - 1].ct : null,
                    };
                }"""
            )
            return bool(snapshot["count"]) and snapshot["max_close"] <= cutoff, snapshot

        def ask_question(question: str):
            with page.expect_request(
                lambda request: request.method == "POST"
                and request.url.endswith("/forge/v1/ask"),
                timeout=60000,
            ) as request_info:
                with page.expect_response(
                    lambda response: response.request.method == "POST"
                    and response.url.endswith("/forge/v1/ask"),
                    timeout=60000,
                ) as response_info:
                    page.fill("#question-input", question)
                    page.click("#ask-btn")
            wait_js(
                """() => {
                    const body = document.querySelector('#answer-body');
                    return body && body.querySelector('.outcome-label')
                        && !body.textContent.includes('Governing the question');
                }""",
                timeout=60000,
            )
            request_body = request_info.value.post_data_json or {}
            response = response_info.value
            body = response.json()
            return request_body, body, dom_text("#answer-body"), response.status

        def open_screen(screen_id: str) -> None:
            page.click(f'.nav-item[data-screen="{screen_id}"]')

        def wait_chart_settled(cutoff: str | None = None) -> None:
            page.wait_for_selector("#chart-gold", timeout=10000)
            wait_js(
                """(cutoff) => {
                    const status = document.querySelector('#chart-status');
                    const replay = document.querySelector('#replay-status');
                    return status && status.textContent.includes('candles')
                        && replay && replay.dataset.cutoff
                        && (!cutoff || replay.dataset.cutoff === cutoff);
                }""",
                arg=cutoff,
                timeout=30000,
            )

        # ------------------------------------------------------- latest baseline
        latest_structure, latest_bars, st_status, br_status = run_control(
            "#chart-reload", None
        )
        eq("2. latest structure HTTP 200", st_status, 200)
        eq("2b. latest bars HTTP 200", br_status, 200)
        eq("3. latest cutoff is deterministic", latest_structure.get("cutoff"), LATEST_CUTOFF)
        eq("3b. latest evaluation bar closes at cutoff", (latest_structure.get("evaluation_bar") or {}).get("close_time"), LATEST_CUTOFF)
        eq("3c. latest provider", latest_structure.get("provider"), "dukascopy")
        eq("3d. latest state locked", latest_structure.get("state"), "LOCKED")
        eq("3e. latest missing windows none", len((latest_structure.get("data_quality") or {}).get("missing_required_windows") or []), 0)
        check(
            "4. latest bars are completed by cutoff and end at evaluation bar",
            int(latest_bars.get("count") or 0) > 0
            and all(bar.get("close_time", "") <= LATEST_CUTOFF for bar in latest_bars.get("bars") or [])
            and (latest_bars.get("bars") or [{}])[-1].get("open_time")
            == (latest_structure.get("evaluation_bar") or {}).get("open_time"),
            f"count={latest_bars.get('count')}",
        )
        eq("4b. latest DOM cutoff", status_dataset().get("cutoff"), LATEST_CUTOFF)
        eq("4c. latest DOM state", status_dataset().get("state"), "LOCKED")
        contains("4d. latest DOM mode", status_dataset().get("text", ""), "LATEST")
        contains("4e. latest DOM provider", status_dataset().get("provider", ""), "dukascopy")
        latest_ok, latest_snap = bars_match_cutoff(LATEST_CUTOFF)
        check("4f. visible chart state bars capped by cutoff", latest_ok, str(latest_snap))
        canvas_px = page.evaluate(
            "() => document.querySelector('#chart-canvas').toDataURL().length"
        )
        check("5. chart canvas rendered pixels", canvas_px > 1000, f"canvas_px={canvas_px}")
        results["screenshots"].append(_shot(page, screenshots, "00_latest_baseline"))

        # ------------------------------------------------------- normal scenario
        normal_structure, normal_bars, st_status, br_status = set_cutoff(NORMAL_CUTOFF)
        eq("6. normal scenario structure HTTP 200", st_status, 200)
        eq("6b. normal scenario bars HTTP 200", br_status, 200)
        eq("7. normal cutoff", normal_structure.get("cutoff"), NORMAL_CUTOFF)
        eq("7b. normal provider", normal_structure.get("provider"), "dukascopy")
        eq("7c. normal structure status", normal_structure.get("status"), "AVAILABLE")
        eq("7d. normal aggregate state", normal_structure.get("state"), "LOCKED")
        normal_eval = normal_structure.get("evaluation_bar") or {}
        eq("7e. normal evaluation bar open", normal_eval.get("open_time"), "2026-11-30T21:00:00Z")
        eq("7f. normal evaluation bar close", normal_eval.get("close_time"), "2026-11-30T22:00:00Z")
        eq("7g. normal evaluation bar close value", normal_eval.get("close"), "3627.08")
        eq("7h. normal missing windows", (normal_structure.get("data_quality") or {}).get("missing_required_windows"), [])

        nl1 = normal_structure["layers"]["L1"]
        nl2 = normal_structure["layers"]["L2"]
        nl3 = normal_structure["layers"]["L3"]
        eq("8. normal L1 status", nl1.get("status"), "LOCKED")
        eq("8b. normal L1 session", nl1.get("session_date"), "2026-11-30")
        eq("8c. normal L1 range", nl1.get("asian_range"), {"high": "3704.34", "low": "3646.44", "mid": "3675.39", "size": "57.90"})
        eq("8d. normal L1 tier", nl1.get("tier"), "L1-T2")
        eq("8e. normal L1 relative state", nl1.get("relative_state"), "NORMAL")
        eq("8f. normal L1 relative ratio", nl1.get("relative_ratio"), "0.89")
        eq("8g. normal L1 lookback complete", nl1.get("relative_lookback_complete"), True)
        eq("8h. normal L1 slots", ((nl1.get("completeness") or {}).get("present_slots"), (nl1.get("completeness") or {}).get("expected_slots")), (8, 8))
        eq("9. normal L2 status", nl2.get("status"), "LOCKED")
        eq("9b. normal L2 week", nl2.get("week_start"), "2026-11-30")
        nmr = nl2.get("monday_range") or {}
        nmr_comp = nmr.get("completeness") or {}
        eq("9c. normal L2 Monday Range", (nmr.get("low"), nmr.get("high"), nmr.get("size"), nmr.get("mid"), nmr.get("status"), nmr.get("locked"), nmr.get("tier"), nmr.get("observed_mr_slots"), nmr.get("expected_mr_slots"), nmr_comp.get("present_slots"), nmr_comp.get("expected_slots"), nmr_comp.get("missing_slots")), ("3608.44", "3704.34", "95.90", "3656.39", "LOCKED", True, "W-T3", 23, 23, 23, 23, 0))
        eq("9d. normal L2 tier", nl2.get("tier"), "W-T3")
        eq("9e. normal L2 pace", nl2.get("weekly_pace"), "NORMAL")
        eq("9f. normal L2 consumption", nl2.get("weekly_consumption"), "0.43")
        eq("9g. normal L2 median", nl2.get("normal_week_median"), "221.80")
        eq("9h. normal L2 lookback weeks", nl2.get("normal_week_lookback_weeks"), 26)
        eq("9i. normal L2 lookback complete", nl2.get("normal_week_lookback_complete"), True)
        eq("9j. normal L2 Tuesday path building", (nl2.get("tuesday_path") or {}).get("status"), "BUILDING")
        check("9l. normal Monday London Range stays unavailable canonical gap", (nl2.get("monday_london_range") or {}).get("status") == "UNAVAILABLE" and (nl2.get("monday_london_range") or {}).get("reason") == "CANONICAL_GAP_LONDON_MLR" and "GAP-2" in str(nl2.get("monday_london_range")), str(nl2.get("monday_london_range")))
        eq("10. normal L3 status", nl3.get("status"), "LOCKED")
        eq("10b. normal L3 seed", {"status": (nl3.get("seed") or {}).get("status"), "direction": (nl3.get("seed") or {}).get("direction"), "range": (nl3.get("seed") or {}).get("range"), "directional_edge": (nl3.get("seed") or {}).get("directional_edge"), "break_triggered": (nl3.get("seed") or {}).get("break_triggered"), "reload_triggered": (nl3.get("seed") or {}).get("reload_triggered")}, {"status": "LOCKED", "direction": "BEAR", "range": "122.08", "directional_edge": "4103.81", "break_triggered": True, "reload_triggered": True})
        eq("10c. normal L3 M1", {"status": (nl3.get("m1") or {}).get("status"), "direction": (nl3.get("m1") or {}).get("direction"), "range": (nl3.get("m1") or {}).get("range"), "high": (nl3.get("m1") or {}).get("high"), "low": (nl3.get("m1") or {}).get("low")}, {"status": "LOCKED", "direction": "BEAR", "range": "355.91", "high": "4225.89", "low": "3869.98"})
        eq("10d. normal L3 rekey", {"state": (nl3.get("rekey") or {}).get("state"), "source_state": (nl3.get("rekey") or {}).get("source_state")}, {"state": "CONFIRMED", "source_state": "L3.SEED_RELOAD"})
        eq("10e. normal L3 setup", nl3.get("setup"), "M2 SHAPING")
        eq("10f. normal L3 status label", nl3.get("status_label"), "TRACK M1 GEOMETRY")
        normal_levels = {level["level_id"]: level["price"] for level in normal_structure.get("levels") or []}
        eq("11. normal structural level count", len(normal_levels), 38)
        expected_normal_levels = {
            "L1.ASIAN_HIGH": "3704.34",
            "L1.ASIAN_MID": "3675.39",
            "L1.ASIAN_LOW": "3646.44",
            "L2.MR_HIGH": "3704.34",
            "L2.MR_MID": "3656.39",
            "L2.MR_LOW": "3608.44",
            "L3.M1_25": "3958.96",
            "L3.M1_50": "4047.94",
            "L3.M1_68": "4112.00",
            "L3.M1_80": "4154.71",
            "L3.M1_100": "4225.89",
            "L3.M1_132": "4339.78",
        }
        check(
            "11b. normal key structural level values",
            all(normal_levels.get(k) == v for k, v in expected_normal_levels.items()),
            str({k: normal_levels.get(k) for k in expected_normal_levels}),
        )

        normal_ok, normal_snap = bars_match_cutoff(NORMAL_CUTOFF)
        check(
            "12. normal visible bars completed by cutoff",
            normal_ok
            and int(normal_bars.get("count") or 0) > 0
            and all(bar.get("close_time", "") <= NORMAL_CUTOFF for bar in normal_bars.get("bars") or [])
            and (normal_bars.get("bars") or [{}])[-1].get("open_time") == normal_eval.get("open_time")
            and normal_snap.get("last") == normal_eval.get("open_time"),
            f"api_count={normal_bars.get('count')} state={normal_snap}",
        )
        normal_status = status_dataset()
        eq("13. normal DOM replay cutoff", normal_status.get("cutoff"), NORMAL_CUTOFF)
        eq("13b. normal DOM state", normal_status.get("state"), "LOCKED")
        eq("13c. normal DOM provider", normal_status.get("provider"), "dukascopy")
        contains("13d. normal DOM layer statuses", normal_status.get("text", ""), "L1 LOCKED · L2 LOCKED · L3 LOCKED")
        contains("13e. normal DOM mode", normal_status.get("text", ""), "REPLAY")
        coverage_text = dom_text("#replay-coverage")
        check(
            "13f. normal DOM visibility of provider and coverage",
            "provider dukascopy" in coverage_text
            and "available dukascopy" in coverage_text
            and "missing windows 0" in coverage_text
            and "eval 2026-11-30 21:00:00 UTC" in coverage_text
            and "stale no" in coverage_text,
            coverage_text,
        )
        overlays_text = dom_text("#chart-overlays")
        check(
            "14. normal chart overlay shows shared replay cursor and identity",
            "Shared replay cursor and provider coverage" in overlays_text
            and "REPLAY (selected cutoff)" in overlays_text
            and "2026-11-30T22:00:00Z" in overlays_text
            and "MOD.XAU.GAME.L1_L2_L3.V1" in overlays_text
            and "XAU.GAME.L1_L2_L3.V1" in overlays_text,
            overlays_text[:400],
        )
        gold_text = dom_text("#chart-gold")
        for needle in (
            "3646.44", "3704.34", "57.90", "L1-T2", "NORMAL",
            "3608.44", "95.90", "W-T3", "0.43x", "26/26 complete=true",
            "BUILDING", "3958.96", "4047.94", "4112.00", "4225.89", "4339.78",
            "CONFIRMED", "L3.SEED_RELOAD", "M2 SHAPING", "TRACK M1 GEOMETRY",
            "Monday London Range", "UNAVAILABLE", "GAP-2",
        ):
            contains(f"15. normal structure DOM contains {needle}", gold_text, needle)
        dom_levels = level_rows()
        eq("16. normal DOM inspectable level count", len(dom_levels), 38)
        check(
            "16b. normal DOM level prices match API",
            all(dom_levels.get(k) == v for k, v in expected_normal_levels.items()),
            str({k: dom_levels.get(k) for k in expected_normal_levels}),
        )
        title = page.get_attribute(
            '#chart-gold tr[data-level-id="L3.M1_68"]', "title"
        ) or ""
        check(
            "16c. structural level exposes inspectable label and price",
            "L3.M1_68" in title and "4112.00" in title and dom_levels.get("L3.M1_68") == "4112.00",
            title,
        )

        # Layer visibility controls filter rendered levels.
        page.uncheck("#chart-layer-l1")
        wait_js(
            "() => !document.querySelector('#chart-gold tr[data-level-id=\"L1.ASIAN_HIGH\"]')",
            timeout=5000,
        )
        l2_l3_count = sum(1 for level in normal_structure.get("levels") or [] if level["layer"] in {"L2", "L3"})
        eq("17. L1 layer toggle hides L1 levels", len(level_rows()), l2_l3_count)
        page.uncheck("#chart-layer-l2")
        wait_js(
            "() => !document.querySelector('#chart-gold tr[data-level-id=\"L2.MR_HIGH\"]')",
            timeout=5000,
        )
        l3_count = sum(1 for level in normal_structure.get("levels") or [] if level["layer"] == "L3")
        eq("17b. L2 layer toggle hides L2 levels", len(level_rows()), l3_count)
        page.check("#chart-layer-l1")
        page.check("#chart-layer-l2")
        wait_js(
            "() => document.querySelectorAll('#chart-gold tr[data-level-id]').length === 38",
            timeout=5000,
        )
        eq("17c. layers restore all levels", len(level_rows()), 38)

        # Panning changes the viewport only and never the replay cutoff/state.
        status_before_pan = status_dataset()
        offset_before = page.evaluate("() => state.chart.offset")
        box = page.locator("#chart-canvas").bounding_box()
        assert box is not None
        cx = box["x"] + box["width"] / 2
        cy = box["y"] + box["height"] / 2
        page.mouse.move(cx, cy)
        page.mouse.down()
        page.mouse.move(cx - 180, cy, steps=8)
        page.mouse.up()
        page.wait_for_timeout(200)
        offset_after = page.evaluate("() => state.chart.offset")
        status_after_pan = status_dataset()
        check(
            "18. chart panning changes viewport offset only",
            offset_after != offset_before
            and status_after_pan.get("cutoff") == status_before_pan.get("cutoff") == NORMAL_CUTOFF
            and status_after_pan.get("state") == "LOCKED"
            and "does not change replay cutoff" in dom_text("#chart-pan-note"),
            f"offset {offset_before} -> {offset_after} cutoff={status_after_pan.get('cutoff')}",
        )
        page.click("#chart-reset")
        page.wait_for_timeout(200)
        offset_reset = page.evaluate("() => state.chart.offset")
        check(
            "18b. Reset pan restores latest viewport without changing replay",
            offset_reset == offset_before and status_dataset().get("cutoff") == NORMAL_CUTOFF,
            f"offset={offset_reset} cutoff={status_dataset().get('cutoff')}",
        )
        page.mouse.move(cx, cy)
        page.mouse.move(cx + 12, cy + 4)
        page.wait_for_timeout(150)
        inspect_text = dom_text("#chart-inspect")
        check(
            "18c. crosshair inspection reports candle values",
            "crosshair: move over the chart" not in inspect_text
            and any(token in inspect_text for token in ("O ", "C ", "H ", "L ")),
            inspect_text,
        )
        results["screenshots"].append(_shot(page, screenshots, "01_normal_chart_2026-11-30"))
        results["scenarios"]["normal"] = {
            "cutoff": NORMAL_CUTOFF,
            "state": normal_structure.get("state"),
            "evaluation_bar": normal_eval,
            "L1": {"status": nl1.get("status"), "session_date": nl1.get("session_date"), "asian_range": nl1.get("asian_range"), "tier": nl1.get("tier"), "relative_state": nl1.get("relative_state"), "relative_ratio": nl1.get("relative_ratio")},
            "L2": {"status": nl2.get("status"), "tier": nl2.get("tier"), "monday_range": nl2.get("monday_range"), "weekly_pace": nl2.get("weekly_pace"), "weekly_consumption": nl2.get("weekly_consumption"), "normal_week_median": nl2.get("normal_week_median"), "normal_week_lookback_weeks": nl2.get("normal_week_lookback_weeks"), "tuesday_path_status": (nl2.get("tuesday_path") or {}).get("status")},
            "L3": {"status": nl3.get("status"), "rekey": nl3.get("rekey"), "setup": nl3.get("setup"), "status_label": nl3.get("status_label"), "seed": nl3.get("seed"), "m1": nl3.get("m1")},
            "levels_count": len(normal_levels),
            "key_levels": {k: normal_levels.get(k) for k in expected_normal_levels},
        }

        # ------------------------------------------------------ normal Ask / intel
        open_screen("screen-ask")
        page.wait_for_selector("#question-form", state="visible", timeout=10000)
        context_text = dom_text("#ask-replay-context")
        check(
            "19. Ask shares selected replay cutoff and provider",
            NORMAL_CUTOFF in context_text and "provider dukascopy" in context_text,
            context_text,
        )

        req_body, body, rendered, ask_status = ask_question(
            "What was Gold's Asian range at this time?"
        )
        eq("20. normal Ask Asian HTTP 200", ask_status, 200)
        eq("20b. normal Ask Asian request context", (req_body.get("instrument_id"), req_body.get("provider"), req_body.get("as_of")), ("XAUUSD", "dukascopy", NORMAL_CUTOFF))
        data = body.get("data") or {}
        meta = data.get("historical_state") or {}
        check(
            "20c. normal Ask Asian is answer with observed historical metadata",
            body.get("outcome") == "ANSWER"
            and data.get("route_id") == "historical-gold-state-offline"
            and meta.get("capability") == "asian_range"
            and meta.get("cutoff") == NORMAL_CUTOFF
            and meta.get("provider") == "dukascopy"
            and meta.get("statistics_policy") == "UNRATIFIED_STATISTICS_NOT_PROMOTED",
            f"outcome={body.get('outcome')} meta={meta}",
        )
        claim_text = " ".join(c.get("text") or "" for c in data.get("claims") or [])
        section_text = " ".join(b for s in data.get("sections") or [] for b in s.get("bullets") or [])
        check(
            "20d. normal Ask Asian reports actual locked values",
            "2026-11-30" in claim_text
            and "3646.44" in claim_text and "3704.34" in claim_text
            and "57.90" in claim_text and "L1-T2" in claim_text and "NORMAL" in claim_text
            and "low 3646.44" in section_text and "high 3704.34" in section_text,
            claim_text[:600],
        )
        citation_ids = [c.get("source_ref_id") for c in data.get("citations") or []]
        check(
            "20e. normal Ask Asian carries model, data and Pine citations",
            "MOD.XAU.GAME.L1_L2_L3.V1" in citation_ids
            and "XAU.GAME.L1_L2_L3.V1" in citation_ids
            and "OBS:XAUUSD:H1:dukascopy" in citation_ids
            and any(str(ref).endswith(".pine") for ref in citation_ids),
            str(citation_ids),
        )
        check(
            "20f. normal Ask Asian DOM shows values, cutoff and unratified statistics",
            "VALIDATED HISTORICAL-STATE ANSWER" in rendered
            and "3646.44" in rendered and "3704.34" in rendered and "L1-T2" in rendered
            and f"cutoff {NORMAL_CUTOFF}" in rendered
            and "statistics: unratified / not promoted" in rendered
            and "dukascopy" in rendered,
            rendered[:500],
        )
        results["ask"]["normal_asian_range"] = {"request": req_body, "outcome": body.get("outcome"), "meta": meta, "claim": claim_text, "citations": citation_ids}
        results["screenshots"].append(_shot(page, screenshots, "02_normal_ask_asian_range"))

        weekly_req, weekly_body, weekly_rendered, _ = ask_question("Which weekly tier was active?")
        wdata = weekly_body.get("data") or {}
        wclaim = " ".join(c.get("text") or "" for c in wdata.get("claims") or [])
        wsection = " ".join(b for s in wdata.get("sections") or [] for b in s.get("bullets") or [])
        check(
            "21. normal Ask weekly tier reports W-T3 and locked Monday Range values",
            weekly_body.get("outcome") == "ANSWER"
            and (wdata.get("historical_state") or {}).get("capability") == "weekly_tier"
            and "W-T3" in wclaim and "3608.44–3704.34" in wclaim and "95.90" in wclaim
            and "26/26" in wsection and "Monday London Range remains UNAVAILABLE" in wsection
            and "W-T3" in weekly_rendered and "3608.44" in weekly_rendered and "26/26" in weekly_rendered,
            wclaim[:400],
        )
        results["ask"]["normal_weekly_tier"] = {"outcome": weekly_body.get("outcome"), "claim": wclaim}

        levels_req, levels_body, levels_rendered, _ = ask_question("What structural levels were available?")
        ldata = levels_body.get("data") or {}
        lclaim = " ".join(c.get("text") or "" for c in ldata.get("claims") or [])
        check(
            "22. normal Ask structural levels reports 38 levels with actual prices",
            levels_body.get("outcome") == "ANSWER"
            and (ldata.get("historical_state") or {}).get("capability") == "structural_levels"
            and "38 structural levels" in lclaim
            and "3958.96" in levels_rendered and "4047.94" in levels_rendered and "4225.89" in levels_rendered,
            lclaim[:300],
        )
        results["ask"]["normal_structural_levels"] = {"outcome": levels_body.get("outcome"), "claim": lclaim}

        conditions_req, conditions_body, conditions_rendered, _ = ask_question("Which model conditions had been satisfied?")
        cdata = conditions_body.get("data") or {}
        cclaim = " ".join(c.get("text") or "" for c in cdata.get("claims") or [])
        csections = " ".join(b for s in cdata.get("sections") or [] for b in s.get("bullets") or [])
        check(
            "23. normal Ask model conditions reports actual satisfied frozen conditions",
            conditions_body.get("outcome") == "ANSWER"
            and (cdata.get("historical_state") or {}).get("capability") == "model_conditions"
            and "Asian session LOCKED" in cclaim
            and "Monday Range LOCKED" in cclaim
            and "D1-D3 seed LOCKED" in cclaim
            and "M1 Seed Reload triggered" in cclaim
            and "Full M1 LOCKED" in cclaim
            and "Full M1 LOCKED" in conditions_rendered
            and "range 3608.44–3704.34" in csections,
            cclaim[:600],
        )
        results["ask"]["normal_model_conditions"] = {"outcome": conditions_body.get("outcome"), "claim": cclaim}

        # Intelligence workspace shares the normal cutoff and provider.
        before_structure_requests = len(structure_requests)
        open_screen("screen-intel")
        wait_js(
            """(cutoff) => {
                const el = document.querySelector('#intel-body [data-intel-replay-cutoff]');
                const body = document.querySelector('#intel-body');
                return el && el.getAttribute('data-intel-replay-cutoff') === cutoff
                    && body && body.textContent.includes('Shared replay context')
                    && body.textContent.includes('3646.44');
            }""",
            arg=NORMAL_CUTOFF,
            timeout=30000,
        )
        intel_text = dom_text("#intel-body")
        intel_structure_urls = structure_requests[before_structure_requests:]
        intel_url_ok = False
        for url in intel_structure_urls:
            _, q = _url_parts(url)
            if q.get("as_of", [None])[0] == NORMAL_CUTOFF and q.get("provider", [None])[0] == "dukascopy":
                intel_url_ok = True
                break
        check(
            "24. intelligence workspace uses shared cutoff/provider and shows actual values",
            intel_url_ok
            and "2026-11-30T23:00:00Z" in intel_text
            and "3646.44 – 3704.34" in intel_text
            and "W-T3" in intel_text
            and "rekey CONFIRMED" in intel_text
            and "not displayed during historical replay" in intel_text
            and "Monday London Range remains UNAVAILABLE" in intel_text
            and "missing required windows" in intel_text,
            f"requests={intel_structure_urls[-2:]}",
        )
        results["screenshots"].append(_shot(page, screenshots, "03_normal_intelligence_shared_context"))

        # Model workspace resolves the snapshot at the same cutoff.
        open_screen("screen-models")
        page.wait_for_selector('#models-list .list-row[data-model*="XAU.GAME"]', timeout=20000)
        before_snapshot_requests = len(snapshot_requests)
        page.click('#models-list .list-row[data-model*="XAU.GAME"]')
        wait_js(
            """(cutoff) => {
                const el = document.querySelector('#model-detail [data-model-replay-cutoff]');
                const detail = document.querySelector('#model-detail');
                return el && el.getAttribute('data-model-replay-cutoff') === cutoff
                    && detail && detail.textContent.includes('Gold historical state');
            }""",
            arg=NORMAL_CUTOFF,
            timeout=25000,
        )
        model_detail = dom_text("#model-detail")
        model_context = dom_text("#model-replay-context")
        snapshot_urls = snapshot_requests[before_snapshot_requests:]
        model_url_ok = False
        for url in snapshot_urls:
            _, q = _url_parts(url)
            if q.get("as_of", [None])[0] == NORMAL_CUTOFF and q.get("instrument_id", [None])[0] == "XAUUSD":
                model_url_ok = True
                break
        check(
            "25. model workspace resolves snapshot at shared cutoff and aliases",
            model_url_ok
            and NORMAL_CUTOFF in model_context
            and "dukascopy" in model_context
            and "LOCKED · L1 LOCKED · L2 LOCKED · L3 LOCKED" in model_detail
            and "MOD.XAU.GAME.L1_L2_L3.V1 / XAU.GAME.L1_L2_L3.V1" in model_detail
            and "The model workspace resolves the snapshot at the shared replay cutoff" in model_detail
            and "No governed snapshot matches this model" in model_detail
            and "HISTORICAL_UNAVAILABLE" in model_detail,
            f"snapshot_requests={snapshot_urls[-2:]} context={model_context}",
        )
        results["screenshots"].append(_shot(page, screenshots, "04_normal_model_shared_context"))

        # BA-59 research capability preservation (six questions).
        open_screen("screen-ask")
        page.wait_for_selector("#question-form", state="visible", timeout=10000)
        for key, question in REQUIRED_RESEARCH_QUESTIONS:
            research_req, research_body, research_rendered, research_status = ask_question(question)
            rdata = research_body.get("data") or {}
            check(
                f"26.{key} BA-59 research ANSWER with claims and citations preserved",
                research_status == 200
                and research_body.get("outcome") == "ANSWER"
                and (research_req.get("as_of") == NORMAL_CUTOFF and research_req.get("provider") == "dukascopy")
                and bool(rdata.get("claims"))
                and bool(rdata.get("citations"))
                and rdata.get("route_id") != "historical-gold-state-offline"
                and len(research_rendered) > 150,
                f"outcome={research_body.get('outcome')} claims={len(rdata.get('claims') or [])} citations={len(rdata.get('citations') or [])} route={rdata.get('route_id')}",
            )
            results["research"][key] = {
                "question": question,
                "outcome": research_body.get("outcome"),
                "claims": len(rdata.get("claims") or []),
                "citations": len(rdata.get("citations") or []),
                "route_id": rdata.get("route_id"),
                "rendered_chars": len(research_rendered),
            }

        # --------------------------------------- temporal replay Back/Forward/Reset
        open_screen("screen-chart")
        wait_chart_settled(NORMAL_CUTOFF)
        normal_structure, normal_bars, _, _ = set_cutoff(NORMAL_CUTOFF)
        cursor = normal_structure.get("replay_cursor") or {}
        eq("27. normal replay cursor previous cutoff", cursor.get("previous_eval_close"), "2026-11-30T21:00:00Z")
        eq("27b. normal replay cursor next cutoff", cursor.get("next_eval_close"), "2026-12-01T00:00:00Z")

        prev_iso = cursor.get("previous_eval_close")
        back_structure, back_bars, _, _ = run_control("#replay-back", prev_iso)
        beval = back_structure.get("evaluation_bar") or {}
        bl1 = back_structure["layers"]["L1"]
        bl2 = back_structure["layers"]["L2"]
        check(
            "28. Back recalculates an earlier evaluation without future Monday Range lock",
            back_structure.get("cutoff") == prev_iso
            and beval.get("open_time") == "2026-11-30T20:00:00Z"
            and beval.get("close_time") == "2026-11-30T21:00:00Z"
            and back_structure.get("state") == "BUILDING"
            and bl2.get("status") == "BUILDING"
            and (bl2.get("monday_range") or {}).get("status") == "BUILDING"
            and (bl2.get("monday_range") or {}).get("observed_mr_slots") == 22
            and (bl2.get("monday_range") or {}).get("expected_mr_slots") == 23
            and bl2.get("tier") is None
            and bl1.get("status") == "LOCKED"
            and (bl1.get("asian_range") or {}).get("low") == "3646.44",
            f"state={back_structure.get('state')} l2={bl2.get('status')} mr={bl2.get('monday_range')}",
        )
        back_gold = dom_text("#chart-gold")
        check(
            "28b. Back DOM shows BUILDING Monday Range, not the later locked tier",
            status_dataset().get("cutoff") == prev_iso
            and status_dataset().get("state") == "BUILDING"
            and "L1 LOCKED · L2 BUILDING · L3 LOCKED" in status_dataset().get("text", "")
            and "22/23" in back_gold
            and "not locked" in back_gold
            and "not reported as locked/available" in back_gold
            and "W-T3" not in back_gold,
            back_gold[:500],
        )
        back_ok, back_snap = bars_match_cutoff(prev_iso)
        check(
            "28c. Back visible bars are capped at the earlier cutoff",
            back_ok
            and int(back_bars.get("count") or 0) > 0
            and all(b.get("close_time", "") <= prev_iso for b in back_bars.get("bars") or [])
            and (back_bars.get("bars") or [{}])[-1].get("open_time") == beval.get("open_time")
            and back_snap.get("last") == beval.get("open_time"),
            f"count={back_bars.get('count')} state={back_snap}",
        )
        results["screenshots"].append(_shot(page, screenshots, "05_normal_back_building_21z"))

        next_iso = (back_structure.get("replay_cursor") or {}).get("next_eval_close")
        eq("29. Back cursor next is 22:00Z", next_iso, "2026-11-30T22:00:00Z")
        forward_structure, forward_bars, _, _ = run_control("#replay-forward", next_iso)
        feval = forward_structure.get("evaluation_bar") or {}
        fl2 = forward_structure["layers"]["L2"]
        check(
            "29b. Forward completes Monday Range and locks W-T3 at 22:00Z",
            forward_structure.get("cutoff") == next_iso
            and feval.get("close_time") == "2026-11-30T22:00:00Z"
            and forward_structure.get("state") == "LOCKED"
            and fl2.get("status") == "LOCKED"
            and (fl2.get("monday_range") or {}).get("status") == "LOCKED"
            and (fl2.get("monday_range") or {}).get("observed_mr_slots") == 23
            and fl2.get("tier") == "W-T3",
            f"state={forward_structure.get('state')} l2={fl2.get('status')} mr={fl2.get('monday_range')}",
        )
        next2_iso = (forward_structure.get("replay_cursor") or {}).get("next_eval_close")
        eq("30. Forward cursor next is 2026-12-01T00:00Z", next2_iso, LATEST_CUTOFF)
        forward2_structure, forward2_bars, _, _ = run_control("#replay-forward", next2_iso)
        check(
            "30b. Forward to latest bar cutoff keeps locked evaluation",
            forward2_structure.get("cutoff") == LATEST_CUTOFF
            and (forward2_structure.get("evaluation_bar") or {}).get("close_time") == LATEST_CUTOFF
            and forward2_structure.get("state") == "LOCKED"
            and all(b.get("close_time", "") <= LATEST_CUTOFF for b in forward2_bars.get("bars") or []),
            f"cutoff={forward2_structure.get('cutoff')} state={forward2_structure.get('state')}",
        )

        reset_structure, reset_bars, _, _ = run_control("#replay-reset", None)
        reset_status = status_dataset()
        reset_ok, reset_snap = bars_match_cutoff(LATEST_CUTOFF)
        check(
            "31. Latest/Reset returns to unrequested latest recorded cutoff",
            reset_structure.get("cutoff") == LATEST_CUTOFF
            and reset_status.get("cutoff") == LATEST_CUTOFF
            and "LATEST" in reset_status.get("text", "")
            and reset_ok
            and all(b.get("close_time", "") <= LATEST_CUTOFF for b in reset_bars.get("bars") or [])
            and reset_snap.get("last") == (reset_structure.get("evaluation_bar") or {}).get("open_time")
            and dom_text("#chart-inspect") == "crosshair: move over the chart",
            f"cutoff={reset_structure.get('cutoff')} mode={reset_status.get('text')} ok={reset_ok} snap={reset_snap} inspect={dom_text('#chart-inspect')!r}",
        )

        # -------------------------------------------------------- rekey scenario
        rekey_structure, rekey_bars, st_status, br_status = set_cutoff(REKEY_CUTOFF)
        eq("32. rekey scenario structure HTTP 200", st_status, 200)
        eq("32b. rekey scenario bars HTTP 200", br_status, 200)
        eq("32c. rekey cutoff", rekey_structure.get("cutoff"), REKEY_CUTOFF)
        eq("32d. rekey provider", rekey_structure.get("provider"), "dukascopy")
        eq("32e. rekey state", rekey_structure.get("state"), "LOCKED")
        reval = rekey_structure.get("evaluation_bar") or {}
        eq("32f. rekey evaluation bar", (reval.get("open_time"), reval.get("close_time"), reval.get("close")), ("2026-10-07T22:00:00Z", "2026-10-07T23:00:00Z", "4106.26"))
        eq("32g. rekey missing windows", (rekey_structure.get("data_quality") or {}).get("missing_required_windows"), [])
        rl1 = rekey_structure["layers"]["L1"]
        rl2 = rekey_structure["layers"]["L2"]
        rl3 = rekey_structure["layers"]["L3"]
        eq("33. rekey L1 values", (rl1.get("status"), rl1.get("session_date"), rl1.get("tier"), rl1.get("relative_state"), (rl1.get("asian_range") or {}).get("low"), (rl1.get("asian_range") or {}).get("high"), (rl1.get("asian_range") or {}).get("size")), ("LOCKED", "2026-10-07", "L1-T2", "NORMAL", "4126.69", "4169.89", "43.20"))
        eq("33b. rekey L2 values", (rl2.get("status"), rl2.get("week_start"), rl2.get("tier"), rl2.get("weekly_pace"), (rl2.get("monday_range") or {}).get("low"), (rl2.get("monday_range") or {}).get("high"), (rl2.get("monday_range") or {}).get("size"), (rl2.get("monday_range") or {}).get("mid"), (rl2.get("tuesday_path") or {}).get("status"), (rl2.get("tuesday_path") or {}).get("locked"), (rl2.get("tuesday_path") or {}).get("direction")), ("LOCKED", "2026-10-05", "W-T2", "NORMAL", "4122.97", "4170.14", "47.17", "4146.56", "LOCKED", True, "LONG PATH"))
        rseed = rl3.get("seed") or {}
        rm1 = rl3.get("m1") or {}
        rrekey = rl3.get("rekey") or {}
        eq("34. rekey L3 developing seed-break state", (rl3.get("status"), rseed.get("status"), rseed.get("direction"), rseed.get("range"), rseed.get("directional_edge"), rseed.get("break_triggered"), rseed.get("reload_triggered"), rrekey.get("state"), rrekey.get("source_state"), rl3.get("setup"), rl3.get("status_label"), rm1.get("status")), ("LOCKED", "LOCKED", "BEAR", "122.08", "4103.81", True, False, "DEVELOPING", "L3.SEED_BREAK", "M1 SEED BREAK", "ACTIVE", "BUILDING"))
        rekey_levels = {level["level_id"]: level["price"] for level in rekey_structure.get("levels") or []}
        eq("35. rekey level count has no M1 levels", len(rekey_levels), 19)
        eq("35b. rekey key level values", {k: rekey_levels.get(k) for k in ("L1.ASIAN_HIGH", "L1.ASIAN_MID", "L1.ASIAN_LOW", "L2.MR_HIGH", "L2.MR_MID", "L2.MR_LOW", "L3.SEED_25", "L3.SEED_50")}, {"L1.ASIAN_HIGH": "4169.89", "L1.ASIAN_MID": "4148.29", "L1.ASIAN_LOW": "4126.69", "L2.MR_HIGH": "4170.14", "L2.MR_MID": "4146.56", "L2.MR_LOW": "4122.97", "L3.SEED_25": "4134.33", "L3.SEED_50": "4164.85"})
        rekey_ok, rekey_snap = bars_match_cutoff(REKEY_CUTOFF)
        check(
            "36. rekey visible bars complete by cutoff",
            rekey_ok
            and int(rekey_bars.get("count") or 0) > 0
            and all(b.get("close_time", "") <= REKEY_CUTOFF for b in rekey_bars.get("bars") or [])
            and (rekey_bars.get("bars") or [{}])[-1].get("open_time") == reval.get("open_time"),
            f"count={rekey_bars.get('count')} state={rekey_snap}",
        )
        rekey_status = status_dataset()
        rekey_gold = dom_text("#chart-gold")
        check(
            "36b. rekey DOM shows developing rekey and actual values",
            rekey_status.get("cutoff") == REKEY_CUTOFF
            and rekey_status.get("state") == "LOCKED"
            and "REPLAY" in rekey_status.get("text", "")
            and "4126.69" in rekey_gold and "4169.89" in rekey_gold
            and "4122.97" in rekey_gold and "4170.14" in rekey_gold and "47.17" in rekey_gold
            and "W-T2" in rekey_gold and "4103.81" in rekey_gold
            and "DEVELOPING" in rekey_gold and "L3.SEED_BREAK" in rekey_gold
            and "M1 SEED BREAK" in rekey_gold and "ACTIVE" in rekey_gold
            and "TUE DIRECTIONAL-THIRD CONTINUATION" in rekey_gold
            and "triggered / no" in rekey_gold,
            rekey_gold[:600],
        )
        eq("37. rekey DOM level rows", len(level_rows()), 19)
        check(
            "37b. replay change clears the previous cutoff crosshair readout",
            dom_text("#chart-inspect") == "crosshair: move over the chart",
            dom_text("#chart-inspect"),
        )
        results["screenshots"].append(_shot(page, screenshots, "06_rekey_chart_2026-10-07"))
        results["scenarios"]["rekey"] = {
            "cutoff": REKEY_CUTOFF,
            "state": rekey_structure.get("state"),
            "evaluation_bar": reval,
            "L1": {"status": rl1.get("status"), "session_date": rl1.get("session_date"), "asian_range": rl1.get("asian_range"), "tier": rl1.get("tier"), "relative_state": rl1.get("relative_state")},
            "L2": {"status": rl2.get("status"), "week_start": rl2.get("week_start"), "tier": rl2.get("tier"), "weekly_pace": rl2.get("weekly_pace"), "monday_range": rl2.get("monday_range"), "tuesday_path": rl2.get("tuesday_path")},
            "L3": {"status": rl3.get("status"), "rekey": rrekey, "setup": rl3.get("setup"), "status_label": rl3.get("status_label"), "seed": rseed, "m1": rm1},
            "levels_count": len(rekey_levels),
            "key_levels": {k: rekey_levels.get(k) for k in ("L1.ASIAN_HIGH", "L1.ASIAN_MID", "L1.ASIAN_LOW", "L2.MR_HIGH", "L2.MR_MID", "L2.MR_LOW", "L3.SEED_25", "L3.SEED_50")},
        }

        open_screen("screen-intel")
        wait_js(
            """(cutoff) => {
                const el = document.querySelector('#intel-body [data-intel-replay-cutoff]');
                const body = document.querySelector('#intel-body');
                return el && el.getAttribute('data-intel-replay-cutoff') === cutoff
                    && body && body.textContent.includes('4126.69');
            }""",
            arg=REKEY_CUTOFF,
            timeout=30000,
        )
        rekey_intel = dom_text("#intel-body")
        check(
            "38. rekey intelligence workspace shares developing rekey and actual values",
            REKEY_CUTOFF in rekey_intel
            and "4126.69 – 4169.89" in rekey_intel
            and "W-T2" in rekey_intel
            and "rekey DEVELOPING" in rekey_intel
            and "seed LOCKED" in rekey_intel
            and "not displayed during historical replay" in rekey_intel,
            rekey_intel[:600],
        )
        results["screenshots"].append(_shot(page, screenshots, "07_rekey_intelligence_shared_context"))

        open_screen("screen-ask")
        page.wait_for_selector("#question-form", state="visible", timeout=10000)
        rkey_req, rkey_body, rkey_rendered, _ = ask_question("Was a rekey confirmed or still developing?")
        rkdata = rkey_body.get("data") or {}
        rkmeta = rkdata.get("historical_state") or {}
        rkclaim = " ".join(c.get("text") or "" for c in rkdata.get("claims") or [])
        rksection = " ".join(b for s in rkdata.get("sections") or [] for b in s.get("bullets") or [])
        check(
            "39. rekey Ask distinguishes developing from confirmed with actual evidence",
            rkey_body.get("outcome") == "ANSWER"
            and rkmeta.get("capability") == "rekey"
            and rkmeta.get("cutoff") == REKEY_CUTOFF
            and rkey_req.get("as_of") == REKEY_CUTOFF and rkey_req.get("provider") == "dukascopy"
            and "DEVELOPING, not confirmed" in rkclaim
            and (rkdata.get("facts") or {}).get("state") == "DEVELOPING"
            and (rkdata.get("facts") or {}).get("source_state") == "L3.SEED_BREAK"
            and "state DEVELOPING · source L3.SEED_BREAK" in rksection
            and "seed break True" in rksection and "reload triggered False" in rksection
            and "DEVELOPING, not confirmed" in rkey_rendered
            and "L3.SEED_BREAK" in rkey_rendered
            and f"cutoff {REKEY_CUTOFF}" in rkey_rendered
            and "statistics: unratified / not promoted" in rkey_rendered,
            rkclaim[:500],
        )
        results["ask"]["rekey"] = {"request": rkey_req, "outcome": rkey_body.get("outcome"), "meta": rkmeta, "claim": rkclaim, "section": rksection}
        results["screenshots"].append(_shot(page, screenshots, "08_rekey_ask_rekey_state"))

        # --------------------------------------------------- incomplete-data scenario
        open_screen("screen-chart")
        wait_chart_settled(REKEY_CUTOFF)
        incomplete_structure, incomplete_bars, st_status, br_status = set_cutoff(INCOMPLETE_CUTOFF)
        eq("40. incomplete scenario structure HTTP 200", st_status, 200)
        eq("40b. incomplete scenario bars HTTP 200", br_status, 200)
        eq("40c. incomplete cutoff", incomplete_structure.get("cutoff"), INCOMPLETE_CUTOFF)
        eq("40d. incomplete provider", incomplete_structure.get("provider"), "dukascopy")
        eq("40e. incomplete structure status", incomplete_structure.get("status"), "AVAILABLE")
        eq("40f. incomplete aggregate state", incomplete_structure.get("state"), "INCOMPLETE")
        ieval = incomplete_structure.get("evaluation_bar") or {}
        eq("40g. incomplete evaluation bar", (ieval.get("open_time"), ieval.get("close_time"), ieval.get("close")), ("2026-01-15T19:00:00Z", "2026-01-15T20:00:00Z", "4615.64"))
        il1 = incomplete_structure["layers"]["L1"]
        il2 = incomplete_structure["layers"]["L2"]
        il3 = incomplete_structure["layers"]["L3"]
        eq("41. incomplete L1 layer status and reason", (il1.get("status"), il1.get("reason")), ("INCOMPLETE", "ASIAN_RELATIVE_LOOKBACK_INCOMPLETE"))
        eq("41b. incomplete L1 observed session values", (il1.get("session_date"), il1.get("tier"), il1.get("relative_state"), il1.get("relative_lookback_complete"), il1.get("relative_ratio"), (il1.get("asian_range") or {}).get("low"), (il1.get("asian_range") or {}).get("high"), (il1.get("asian_range") or {}).get("size")), ("2026-01-15", "L1-T2", "INCOMPLETE", False, None, "4580.82", "4617.92", "37.10"))
        eq("41c. incomplete L1 20-session lookback gap", (il1.get("relative_lookback_sessions"), (il1.get("completeness") or {}).get("present_slots"), (il1.get("completeness") or {}).get("expected_slots")), (10, 8, 8))
        eq("42. incomplete L2 layer status and reason", (il2.get("status"), il2.get("reason")), ("INCOMPLETE", "WEEKLY_LOOKBACK_INCOMPLETE"))
        eq("42b. incomplete L2 Monday Range values", (il2.get("week_start"), il2.get("tier"), (il2.get("monday_range") or {}).get("low"), (il2.get("monday_range") or {}).get("high"), (il2.get("monday_range") or {}).get("size"), (il2.get("monday_range") or {}).get("mid"), (il2.get("monday_range") or {}).get("status")), ("2026-01-12", "W-T3", "4511.90", "4629.98", "118.08", "4570.94", "LOCKED"))
        eq("42c. incomplete L2 lookback not complete", (il2.get("normal_week_lookback_complete"), il2.get("weekly_pace"), il2.get("weekly_consumption")), (False, "INCOMPLETE", None))
        eq("42d. incomplete L2 lookback weeks below 26", (il2.get("normal_week_lookback_weeks") is not None and il2.get("normal_week_lookback_weeks") < 26), True)
        iseed = il3.get("seed") or {}
        im1 = il3.get("m1") or {}
        irekey = il3.get("rekey") or {}
        eq("43. incomplete L3 remains independently locked", (il3.get("status"), iseed.get("status"), iseed.get("direction"), iseed.get("range"), iseed.get("directional_edge"), iseed.get("break_triggered"), iseed.get("reload_triggered"), irekey.get("state"), irekey.get("source_state"), il3.get("setup"), il3.get("status_label"), im1.get("status")), ("LOCKED", "LOCKED", "BULL", "158.66", "4468.28", True, True, "CONFIRMED", "L3.SEED_RELOAD", "M1 SEED RELOAD", "ACTIVE", "BUILDING"))
        missing_windows = (incomplete_structure.get("data_quality") or {}).get("missing_required_windows") or []
        missing_by_layer = {window.get("layer"): window for window in missing_windows}
        eq("44. incomplete missing required windows has L1 and L2", sorted(missing_by_layer), ["L1", "L2"])
        l1_window = missing_by_layer.get("L1") or {}
        l2_window = missing_by_layer.get("L2") or {}
        check(
            "44b. incomplete missing windows carry contiguous gap evidence",
            l1_window.get("sessions_present") == 10
            and l1_window.get("required_sessions") == 20
            and l1_window.get("complete_sessions") == 10
            and "2025-12-18" in (l1_window.get("missing_session_samples") or [])
            and l2_window.get("complete_weeks") == il2.get("normal_week_lookback_weeks")
            and l2_window.get("required_weeks") == 26
            and bool(l2_window.get("missing_week_samples")),
            f"L1={l1_window} L2={l2_window}",
        )
        incomplete_levels = {level["level_id"]: level["price"] for level in incomplete_structure.get("levels") or []}
        eq("44c. incomplete level count", len(incomplete_levels), 19)
        eq("44d. incomplete observed L1/L2/L3 level values", {k: incomplete_levels.get(k) for k in ("L1.ASIAN_LOW", "L1.ASIAN_HIGH", "L2.MR_LOW", "L2.MR_HIGH", "L3.SEED_25", "L3.SEED_50")}, {"L1.ASIAN_LOW": "4580.82", "L1.ASIAN_HIGH": "4617.92", "L2.MR_LOW": "4511.90", "L2.MR_HIGH": "4629.98", "L3.SEED_25": "4428.62", "L3.SEED_50": "4388.95"})
        incomplete_ok, incomplete_snap = bars_match_cutoff(INCOMPLETE_CUTOFF)
        check(
            "45. incomplete visible bars complete by cutoff",
            incomplete_ok
            and int(incomplete_bars.get("count") or 0) > 0
            and all(b.get("close_time", "") <= INCOMPLETE_CUTOFF for b in incomplete_bars.get("bars") or [])
            and (incomplete_bars.get("bars") or [{}])[-1].get("open_time") == ieval.get("open_time"),
            f"count={incomplete_bars.get('count')} state={incomplete_snap}",
        )
        inc_status = status_dataset()
        inc_gold = dom_text("#chart-gold")
        inc_coverage = dom_text("#replay-coverage")
        check(
            "45b. incomplete DOM exposes INCOMPLETE state and reasons",
            inc_status.get("cutoff") == INCOMPLETE_CUTOFF
            and inc_status.get("state") == "INCOMPLETE"
            and "L1 INCOMPLETE · L2 INCOMPLETE · L3 LOCKED" in inc_status.get("text", "")
            and "missing windows 2" in inc_coverage
            and "INCOMPLETE — ASIAN_RELATIVE_LOOKBACK_INCOMPLETE" in inc_gold
            and "INCOMPLETE — WEEKLY_LOOKBACK_INCOMPLETE" in inc_gold
            and "20-session Asian relative lookback" in inc_gold
            and "sessions present 10/20" in inc_gold
            and "missing sessions e.g. 2025-12-18" in inc_gold
            and "26 completed weekly ranges" in inc_gold
            and "26/26" not in inc_gold.split("Missing required windows")[-1]
            and "relative state is not finalized" in inc_gold
            and "no unobserved value is substituted" in inc_gold,
            f"status={inc_status.get('text')} coverage={inc_coverage}",
        )
        check(
            "45c. incomplete DOM shows observed values without finalizing missing windows",
            "4580.82" in inc_gold and "4617.92" in inc_gold
            and "4511.90" in inc_gold and "4629.98" in inc_gold
            and "4428.62" in inc_gold
            and "CONFIRMED" in inc_gold and "L3.SEED_RELOAD" in inc_gold,
            inc_gold[:600],
        )
        eq("46. incomplete DOM level rows", len(level_rows()), 19)
        results["screenshots"].append(_shot(page, screenshots, "09_incomplete_chart_2026-01-15"))
        results["scenarios"]["incomplete"] = {
            "cutoff": INCOMPLETE_CUTOFF,
            "state": incomplete_structure.get("state"),
            "evaluation_bar": ieval,
            "L1": {"status": il1.get("status"), "reason": il1.get("reason"), "session_date": il1.get("session_date"), "asian_range": il1.get("asian_range"), "tier": il1.get("tier"), "relative_state": il1.get("relative_state"), "relative_lookback_sessions": il1.get("relative_lookback_sessions"), "relative_lookback_complete": il1.get("relative_lookback_complete"), "completeness": il1.get("completeness")},
            "L2": {"status": il2.get("status"), "reason": il2.get("reason"), "week_start": il2.get("week_start"), "tier": il2.get("tier"), "monday_range": il2.get("monday_range"), "normal_week_lookback_weeks": il2.get("normal_week_lookback_weeks"), "normal_week_lookback_complete": il2.get("normal_week_lookback_complete"), "weekly_pace": il2.get("weekly_pace"), "weekly_consumption": il2.get("weekly_consumption")},
            "L3": {"status": il3.get("status"), "rekey": irekey, "setup": il3.get("setup"), "status_label": il3.get("status_label"), "seed": iseed, "m1": im1},
            "missing_required_windows": missing_windows,
            "levels_count": len(incomplete_levels),
            "key_levels": {k: incomplete_levels.get(k) for k in ("L1.ASIAN_LOW", "L1.ASIAN_HIGH", "L2.MR_LOW", "L2.MR_HIGH", "L3.SEED_25", "L3.SEED_50")},
        }

        open_screen("screen-ask")
        page.wait_for_selector("#question-form", state="visible", timeout=10000)
        inc_context = dom_text("#ask-replay-context")
        check(
            "47. incomplete Ask shares selected replay cutoff and provider",
            INCOMPLETE_CUTOFF in inc_context and "provider dukascopy" in inc_context,
            inc_context,
        )
        inc_req, inc_body, inc_rendered, _ = ask_question("What was Gold's Asian range at this time?")
        idata = inc_body.get("data") or {}
        imeta = idata.get("historical_state") or {}
        iclaims = idata.get("claims") or []
        iclaim = iclaims[0] if iclaims else {}
        isection = " ".join(b for s in idata.get("sections") or [] for b in s.get("bullets") or [])
        check(
            "48. incomplete Ask Asian reports observed range and missing lookback without finalizing relative state",
            inc_body.get("outcome") == "ANSWER"
            and (imeta.get("capability"), imeta.get("cutoff"), imeta.get("provider")) == ("asian_range", INCOMPLETE_CUTOFF, "dukascopy")
            and inc_req.get("as_of") == INCOMPLETE_CUTOFF and inc_req.get("provider") == "dukascopy"
            and iclaim.get("epistemic_label") == "INCOMPLETE_DATA"
            and "completed 8/8 expected H1 slots" in iclaim.get("text", "")
            and "observed Asian range is 4580.82–4617.92 (size 37.10, mid 4599.37, tier L1-T2)" in iclaim.get("text", "")
            and "required 20-session Asian relative lookback is not complete (10/20 sessions present)" in iclaim.get("text", "")
            and "relative state is not finalized" in iclaim.get("text", "")
            and "not a trade signal" in iclaim.get("text", "")
            and "2025-12-18" in iclaim.get("text", "")
            and "20-session relative lookback: sessions present 10/20 · complete=false" in isection
            and "missing required sessions (sample): 2025-12-18" in isection
            and "4580.82–4617.92" in inc_rendered
            and "INCOMPLETE_DATA" in inc_rendered
            and "relative state is not finalized" in inc_rendered
            and f"cutoff {INCOMPLETE_CUTOFF}" in inc_rendered
            and "statistics: unratified / not promoted" in inc_rendered,
            iclaim.get("text", "")[:800],
        )
        results["ask"]["incomplete_asian_range"] = {"request": inc_req, "outcome": inc_body.get("outcome"), "meta": imeta, "claim": iclaim, "section": isection}
        results["screenshots"].append(_shot(page, screenshots, "10_incomplete_ask_asian_range"))

        missing_req, missing_body, missing_rendered, _ = ask_question("What data or evidence was missing?")
        mdata = missing_body.get("data") or {}
        mmeta = mdata.get("historical_state") or {}
        mclaim = " ".join(c.get("text") or "" for c in mdata.get("claims") or [])
        msection = " ".join(b for s in mdata.get("sections") or [] for b in s.get("bullets") or [])
        mfacts = mdata.get("facts") or {}
        check(
            "49. incomplete Ask missing-data names both missing windows and reasons",
            missing_body.get("outcome") == "ANSWER"
            and (mmeta.get("capability"), mmeta.get("cutoff"), mmeta.get("provider")) == ("missing_data", INCOMPLETE_CUTOFF, "dukascopy")
            and len(mfacts.get("missing_required_windows") or []) == 2
            and "L1: INCOMPLETE — ASIAN_RELATIVE_LOOKBACK_INCOMPLETE" in msection
            and "L2: INCOMPLETE — WEEKLY_LOOKBACK_INCOMPLETE" in msection
            and "L3: LOCKED" in msection
            and "missing required window L1 · 20-session Asian relative lookback: sessions present 10/20, complete sessions 10" in msection
            and "missing sessions 2025-12-18" in msection
            and "missing required window L2 · 26 completed weekly ranges:" in msection
            and "missing weeks 2025-" in msection
            and "Monday London Range" in msection
            and "M5" in msection
            and "L1: INCOMPLETE — ASIAN_RELATIVE_LOOKBACK_INCOMPLETE" in missing_rendered
            and "L2: INCOMPLETE — WEEKLY_LOOKBACK_INCOMPLETE" in missing_rendered
            and "2025-12-18" in missing_rendered
            and f"cutoff {INCOMPLETE_CUTOFF}" in missing_rendered
            and "statistics: unratified / not promoted" in missing_rendered,
            msection[:800],
        )
        results["ask"]["incomplete_missing_data"] = {"outcome": missing_body.get("outcome"), "meta": mmeta, "claim": mclaim, "section": msection, "missing_required_windows": mfacts.get("missing_required_windows")}
        results["screenshots"].append(_shot(page, screenshots, "11_incomplete_ask_missing_data"))

        # Fail-closed historical statistics refusal.
        stat_req, stat_body, stat_rendered, stat_status = ask_question("What was Gold's win rate at this time?")
        sdata = stat_body.get("data") or {}
        smeta = sdata.get("historical_state") or {}
        check(
            "50. unratified historical statistic fails closed without numbers or citations",
            stat_status == 200
            and stat_body.get("outcome") == "REFUSAL"
            and sdata.get("code") == "UNRATIFIED_HISTORICAL_STATISTIC"
            and smeta.get("statistics_policy") == "UNRATIFIED_STATISTICS_NOT_PROMOTED"
            and not sdata.get("claims") and not sdata.get("citations") and not sdata.get("numbers")
            and stat_req.get("as_of") == INCOMPLETE_CUTOFF
            and "UNRATIFIED_HISTORICAL_STATISTIC" in stat_rendered
            and "GOVERNED REFUSAL / ERROR" in stat_rendered
            and "VALIDATED HISTORICAL-STATE ANSWER" not in stat_rendered
            and "statistics: unratified / not promoted" in stat_rendered
            and "observed state · cutoff" not in stat_rendered,
            stat_rendered[:500],
        )
        results["ask"]["unsupported_statistic"] = {"outcome": stat_body.get("outcome"), "code": sdata.get("code"), "detail": sdata.get("detail"), "meta": smeta}
        results["screenshots"].append(_shot(page, screenshots, "12_fail_closed_historical_statistic"))

        # Unsupported historical question fails closed as well.
        weather_req, weather_body, weather_rendered, _ = ask_question("What was the weather at this time?")
        wdata_unsupported = weather_body.get("data") or {}
        check(
            "51. unsupported historical question fails closed with explanation",
            weather_body.get("outcome") == "REFUSAL"
            and wdata_unsupported.get("code") == "UNSUPPORTED_HISTORICAL_STATE_QUESTION"
            and not wdata_unsupported.get("claims") and not wdata_unsupported.get("citations")
            and "UNSUPPORTED_HISTORICAL_STATE_QUESTION" in weather_rendered
            and "GOVERNED REFUSAL / ERROR" in weather_rendered,
            weather_rendered[:400],
        )
        results["ask"]["unsupported_question"] = {"outcome": weather_body.get("outcome"), "code": wdata_unsupported.get("code"), "detail": wdata_unsupported.get("detail")}

        generic_404 = "Failed to load resource: the server responded with a status of 404 (Not Found)"
        unexpected_console = [
            item
            for item in console_errors
            if not (item == generic_404 and expected_snapshot_404s)
        ]
        check(
            "52. no unexpected browser console errors",
            not unexpected_console,
            f"errors={unexpected_console[:3]} expected_snapshot_404s={len(expected_snapshot_404s)}",
        )
        check(
            "53. no unexpected HTTP 4xx/5xx responses during acceptance",
            not http_failures
            and all("/models/" in url and "/snapshot?" in url for url in expected_snapshot_404s),
            f"failures={http_failures[:5]} expected_snapshot_404s={expected_snapshot_404s[:3]}",
        )
        check(
            "54. model snapshot 404 is explicitly explained and not silently substituted",
            bool(expected_snapshot_404s)
            and "No governed snapshot matches this model" in model_detail
            and "HISTORICAL_UNAVAILABLE" in model_detail
            and "There is no silent fallback to the latest snapshot" in model_detail,
            f"snapshot_404_count={len(expected_snapshot_404s)} detail_has_resolution={'HISTORICAL_UNAVAILABLE' in model_detail}",
        )
        results["console_errors"] = unexpected_console
        results["http_failures"] = http_failures
        results["expected_snapshot_404s"] = expected_snapshot_404s
        browser.close()

    results["passed"] = all(item["passed"] for item in results["checks"])
    results["finished_at"] = datetime.now(timezone.utc).isoformat()
    payload = json.dumps(results, indent=2, ensure_ascii=False) + "\n"
    (screenshots / "BA60_BROWSER_ACCEPTANCE.json").write_text(payload, encoding="utf-8")
    print(
        json.dumps(
            {
                "passed": results["passed"],
                "checks": len(results["checks"]),
                "failed": [item for item in results["checks"] if not item["passed"]],
                "screenshots": len(results["screenshots"]),
            }
        ),
        flush=True,
    )
    return 0 if results["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
