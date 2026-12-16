"""BA-59 operator-facing browser acceptance (Playwright, headless Chromium).

Checks recorded XAUUSD candles, timeframe switching, replay, structure and the
six required research questions against the running application.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

REQUIRED_QUESTIONS = (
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


def _answer_text(page) -> str:
    return (page.text_content("#answer-body") or "").strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BA-59 browser acceptance")
    parser.add_argument("--base-url", default="http://127.0.0.1:8443")
    parser.add_argument("--token-file", required=True)
    parser.add_argument(
        "--screenshots-dir",
        default=str(
            ROOT
            / "implementation/forge/book_v/private_release_candidate_1/ba59_screenshots"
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
        "build": "BA-59",
        "base_url": base,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "checks": [],
        "screenshots": [],
        "console_errors": [],
        "http_failures": [],
        "ask": {},
    }

    def check(name: str, condition: bool, detail: str = "") -> None:
        results["checks"].append({"check": name, "passed": bool(condition), "detail": detail})
        print(f"[{'PASS' if condition else 'FAIL'}] {name} {detail}", flush=True)

    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        console_errors: list[str] = []
        http_failures: list[str] = []
        page.on(
            "console",
            lambda m: console_errors.append(m.text) if m.type == "error" else None,
        )
        page.on("pageerror", lambda e: console_errors.append(f"pageerror: {e}"))

        def on_response(response) -> None:
            if "/forge/v1/" in response.url and response.status >= 500:
                http_failures.append(f"{response.status} {response.url}")

        page.on("response", on_response)

        page.goto(f"{base}/cerebus", wait_until="domcontentloaded")
        page.wait_for_selector("#login-screen", state="visible", timeout=15000)
        page.fill("#token-input", token)
        page.click("#login-btn")
        page.wait_for_selector("#app-shell", state="visible", timeout=20000)
        check("1. operator signs in", page.is_visible("#app-shell"))

        # -- Chart: H1 default, provenance, structure ---------------------------
        page.click('.nav-item[data-screen="screen-chart"]')
        with page.expect_response(
            lambda r: "/markets/XAUUSD/bars" in r.url and "timeframe=H1" in r.url,
            timeout=30000,
        ) as h1_resp:
            page.click("#chart-reload")
        h1_body = h1_resp.value.json()
        page.wait_for_timeout(900)
        status = page.text_content("#chart-status") or ""
        overlays = page.text_content("#chart-overlays") or ""
        gold = page.text_content("#chart-gold") or ""
        check(
            "2. H1 chart serves nonzero recorded XAUUSD bars",
            h1_resp.value.status == 200
            and int(h1_body.get("count") or 0) > 0
            and ("bars" in status.lower() or "candles" in status.lower()),
            f"http={h1_resp.value.status} count={h1_body.get('count')} status={status[:90]!r}",
        )
        check(
            "3. chart shows historical provenance",
            "dukascopy" in overlays.lower() and "RECORDED" in overlays.upper(),
            f"overlays={overlays[:180]!r}",
        )
        check(
            "4. Gold structure panel exposes L1/L2/L3 states and levels",
            "L1" in gold and "L2" in gold and "L3" in gold and "Asian" in gold and "seed" in gold.lower(),
            f"gold_chars={len(gold)}",
        )
        check(
            "4b. shared identity uses the recorded structure evaluation bar",
            "XAU.GAME.L1_L2_L3.V1" in overlays
            and "XAU.GAME_L1_L2_L3_V1" in overlays
            and "2026-11-30" in overlays,
            f"overlays={overlays[:260]!r}",
        )
        canvas_px = page.evaluate("() => document.querySelector('#chart-canvas').toDataURL().length")
        check("5. chart canvas rendered pixels", canvas_px > 1000, f"canvas_px={canvas_px}")
        results["screenshots"].append(_shot(page, screenshots, "01_chart_h1_structure"))

        # -- Timeframe M1 ------------------------------------------------------
        page.select_option("#chart-timeframe", "M1")
        with page.expect_response(
            lambda r: "/markets/XAUUSD/bars" in r.url and "timeframe=M1" in r.url,
            timeout=30000,
        ) as m1_resp:
            page.click("#chart-reload")
        m1_body = m1_resp.value.json()
        page.wait_for_timeout(700)
        m1_status = page.text_content("#chart-status") or ""
        check(
            "6. M1 timeframe serves nonzero real observations",
            m1_resp.value.status == 200
            and int(m1_body.get("count") or 0) > 0
            and ("bars" in m1_status.lower() or "candles" in m1_status.lower()),
            f"count={m1_body.get('count')} status={m1_status[:90]!r}",
        )
        results["screenshots"].append(_shot(page, screenshots, "02_chart_m1"))

        # -- Timeframe D1 ------------------------------------------------------
        page.select_option("#chart-timeframe", "D1")
        with page.expect_response(
            lambda r: "/markets/XAUUSD/bars" in r.url and "timeframe=D1" in r.url,
            timeout=30000,
        ) as d1_resp:
            page.click("#chart-reload")
        d1_body = d1_resp.value.json()
        page.wait_for_timeout(700)
        check(
            "7. D1 timeframe serves nonzero real observations",
            d1_resp.value.status == 200 and int(d1_body.get("count") or 0) > 0,
            f"count={d1_body.get('count')}",
        )
        results["screenshots"].append(_shot(page, screenshots, "03_chart_d1"))

        # -- Replay ------------------------------------------------------------
        page.select_option("#chart-timeframe", "H1")
        with page.expect_response(
            lambda r: "/markets/XAUUSD/bars" in r.url and "timeframe=H1" in r.url,
            timeout=30000,
        ):
            page.click("#chart-reload")
        page.wait_for_timeout(700)
        before_replay = page.text_content("#chart-status") or ""
        page.click("#chart-replay-back")
        page.wait_for_timeout(600)
        after_replay = page.text_content("#chart-status") or ""
        check(
            "8. historical replay shifts the visible window",
            before_replay != after_replay,
            f"{before_replay[:60]!r} -> {after_replay[:60]!r}",
        )
        results["screenshots"].append(_shot(page, screenshots, "04_chart_replay"))

        # -- Models: inspectable Gold state -----------------------------------
        page.click('.nav-item[data-screen="screen-models"]')
        page.wait_for_selector("#models-list .list-row", timeout=20000)
        gold_row = page.query_selector('#models-list .list-row[data-model*="XAU.GAME"]')
        check("9. Gold model row is present in the registry", gold_row is not None)
        if gold_row is not None:
            gold_row.click()
            page.wait_for_selector("#model-detail .detail-title", timeout=20000)
            detail = page.text_content("#model-detail") or ""
            check(
                "10. Gold model workspace exposes inspectable state",
                "XAU.GAME" in detail and "Model state" in detail,
                f"chars={len(detail)}",
            )
            results["screenshots"].append(
                _shot(page, screenshots, "05_gold_model_workspace")
            )

        # -- Ask CEREBUS: six required questions -------------------------------
        page.click('.nav-item[data-screen="screen-ask"]')
        for key, question in REQUIRED_QUESTIONS:
            with page.expect_response(
                lambda r: "/forge/v1/ask" in r.url and r.request.method == "POST",
                timeout=60000,
            ) as resp:
                page.fill("#question-input", question)
                page.click("#ask-btn")
            body = resp.value.json()
            data = body.get("data") or {}
            page.wait_for_timeout(700)
            rendered = _answer_text(page)
            check(
                f"11.{key} returns a substantive ANSWER with claims and citations",
                body.get("outcome") == "ANSWER"
                and bool(data.get("claims"))
                and bool(data.get("citations"))
                and len(rendered) > 150,
                f"outcome={body.get('outcome')} claims={len(data.get('claims') or [])} "
                f"citations={len(data.get('citations') or [])} chars={len(rendered)}",
            )
            results["ask"][key] = {
                "question": question,
                "outcome": body.get("outcome"),
                "claims": len(data.get("claims") or []),
                "citations": len(data.get("citations") or []),
                "rendered_chars": len(rendered),
                "snippet": rendered[:500],
            }
            results["screenshots"].append(
                _shot(page, screenshots, f"06_ask_{key}")
            )

        check(
            "12. no browser console errors",
            not console_errors,
            f"errors={console_errors[:3]}",
        )
        check(
            "13. no server 5xx responses during acceptance",
            not http_failures,
            f"failures={http_failures[:3]}",
        )
        results["console_errors"] = console_errors
        results["http_failures"] = http_failures
        browser.close()

    results["passed"] = all(item["passed"] for item in results["checks"])
    results["finished_at"] = datetime.now(timezone.utc).isoformat()
    (screenshots / "BROWSER_ACCEPTANCE.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps({"passed": results["passed"], "checks": len(results["checks"])}))
    return 0 if results["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
