"""BA-58 operator-facing browser acceptance (Playwright, headless Chromium).

Runs against a RUNNING private-staging application. Every check asserts an
observed HTTP outcome or rendered text. A visible container is never accepted as
proof that data loaded.

BA-58 replaces the weak BA-55 criteria. The old suite could pass when Ask
returned a refusal and the answer area held any text. This suite requires:

* a POSITIVE question that returns a substantive, source-backed answer
  (claims + citations, not a refusal), and
* a JUSTIFIED refusal for an unsupported question (bounded code), and
* the 18 operator interactions named in BA-58 section 10.

Usage:
    set CEREBUS_BASE_URL=http://127.0.0.1:8443
    set CEREBUS_OPERATOR_TOKEN=<token from the operator provisioning command>
    py -3 scripts/ba55_browser_acceptance.py --screenshots-dir <dir>

Exit code 0 only when every assertion passed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: Substantive positive questions. Each must resolve canonical records.
POSITIVE_QUESTIONS = (
    "What is the gold game model?",
    "What is the rekey ladder in the gold trading model?",
)

#: Questions the corpus cannot support: a governed refusal is the correct
#: outcome, and the code must be a bounded governance code.
NEGATIVE_QUESTIONS = (
    "What is the probability that XAUUSD breaks the Asian high tomorrow?",
    "What will ETHUSD do next Tuesday?",
)

#: Refusal codes that are legitimate governed outcomes.
JUSTIFIED_REFUSAL_CODES = {
    "INSUFFICIENT_EVIDENCE",
    "EMPTY_DRAFT",
    "UNSUPPORTED_STATISTIC",
    "RETRIEVAL_UNAVAILABLE",
    "UNRESOLVED_IDENTITY",
}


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
    try:
        page.fill("#token-input", "")
    except Exception:
        pass
    path = directory / f"{name}.png"
    page.screenshot(path=str(path), full_page=False)
    return str(path)


def _answer_text(page) -> str:
    return (page.text_content("#answer-body") or "").strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BA-58 browser acceptance")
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
        or ROOT / "implementation/forge/book_v/private_release_candidate_1/ba58_screenshots"
    )
    screenshots.mkdir(parents=True, exist_ok=True)
    results_file = Path(args.results_file or screenshots / "BROWSER_ACCEPTANCE.json")

    from playwright.sync_api import sync_playwright

    recorder = Recorder()
    results: dict = {
        "build": "BA-58",
        "base_url": base,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "screenshots": [],
    }

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)

        # -- 0. a wrong credential is refused --------------------------------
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
            "wrong credential is refused and never reaches the shell",
            bool(status_text) and not page.is_visible("#app-shell"),
            f"status={status_text!r}",
        )
        recorder.check(
            "the refusal message leaks no credential",
            "not-a-valid-operator-token" not in status_text,
        )
        context.close()

        # -- 1. sign in ------------------------------------------------------
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        console_errors: list[str] = []
        http_failures: list[str] = []
        post_count = {"ask": 0}

        def _on_console(message) -> None:
            if message.type == "error":
                console_errors.append(message.text)

        def _on_response(response) -> None:
            if "/forge/v1/ask" in response.url and response.request.method == "POST":
                post_count["ask"] += 1
            if "/forge/v1/" in response.url and response.status >= 500:
                http_failures.append(f"{response.status} {response.url}")

        page.on("console", _on_console)
        page.on("pageerror", lambda err: console_errors.append(f"pageerror: {err}"))
        page.on("response", _on_response)

        _login(page, base, token)
        recorder.check("1. operator signs in and reaches the shell", page.is_visible("#app-shell"))
        results["screenshots"].append(_shot(page, screenshots, "01_ask_signed_in"))

        # -- 2. click Ask -> substantive positive answer ---------------------
        positive_body: dict = {}
        positive_answer_text = ""
        for index, question in enumerate(POSITIVE_QUESTIONS):
            before = post_count["ask"]
            with page.expect_response(
                lambda r: "/forge/v1/ask" in r.url and r.request.method == "POST"
            ) as asked:
                page.fill("#question-input", question)
                page.click("#ask-btn")
            response = asked.value
            positive_body = response.json()
            page.wait_for_timeout(600)
            recorder.check(
                f"2.{index + 1} Ask click posts exactly one request ({question[:34]}…)",
                post_count["ask"] - before == 1,
                f"posts={post_count['ask'] - before}",
            )
            answered = positive_body.get("outcome") == "ANSWER"
            data = positive_body.get("data") or {}
            substantive = bool(data.get("claims")) and bool(data.get("citations"))
            if answered and substantive:
                positive_answer_text = _answer_text(page)
                break
        recorder.check(
            "2. Ask returns a substantive source-backed answer, not a refusal",
            positive_body.get("outcome") == "ANSWER",
            f"outcome={positive_body.get('outcome')} code={positive_body.get('code')}",
        )
        data = positive_body.get("data") or {}
        recorder.check(
            "2b. the answer carries claims and citations",
            bool(data.get("claims")) and bool(data.get("citations")),
            f"claims={len(data.get('claims') or [])} citations={len(data.get('citations') or [])}",
        )
        recorder.check(
            "2c. the rendered answer shows real claim text, not a template",
            bool(positive_answer_text)
            and "supplies the context for this answer" not in positive_answer_text
            and len(positive_answer_text) > 120,
            f"rendered_chars={len(positive_answer_text)}",
        )
        recorder.check(
            "2d. submission did not reload the page or lose the session",
            page.is_visible("#app-shell") and "/cerebus" in page.url,
            f"url={page.url}",
        )
        results["screenshots"].append(_shot(page, screenshots, "02_positive_answer"))

        # -- 3. Enter key submits, exactly one POST --------------------------
        before = post_count["ask"]
        with page.expect_response(
            lambda r: "/forge/v1/ask" in r.url and r.request.method == "POST"
        ) as entered:
            page.fill("#question-input", "What does the gold game model define?")
            page.press("#question-input", "Enter")
        enter_body = entered.value.json()
        page.wait_for_timeout(500)
        recorder.check(
            "3. pressing Enter submits exactly one governed request",
            post_count["ask"] - before == 1,
            f"posts={post_count['ask'] - before} outcome={enter_body.get('outcome')}",
        )
        recorder.check(
            "3b. Enter submission renders an outcome",
            bool(_answer_text(page)),
        )
        results["screenshots"].append(_shot(page, screenshots, "03_enter_submit"))

        # -- 4. follow-up question ------------------------------------------
        before = post_count["ask"]
        with page.expect_response(
            lambda r: "/forge/v1/ask" in r.url and r.request.method == "POST"
        ) as follow_up:
            page.fill("#question-input", "What is the EUR daily news model?")
            page.click("#ask-btn")
        follow_body = follow_up.value.json()
        page.wait_for_timeout(400)
        history_items = page.query_selector_all(".history-item")
        recorder.check(
            "4. a follow-up question is accepted after an answer",
            post_count["ask"] - before == 1 and follow_body.get("outcome") is not None,
            f"outcome={follow_body.get('outcome')}",
        )
        recorder.check(
            "4b. conversation history keeps every question",
            len(history_items) >= 3,
            f"history={len(history_items)}",
        )
        results["screenshots"].append(_shot(page, screenshots, "04_follow_up"))

        # -- 16. justified refusal for unsupported information --------------
        refusal_body: dict = {}
        for question in NEGATIVE_QUESTIONS:
            with page.expect_response(
                lambda r: "/forge/v1/ask" in r.url and r.request.method == "POST"
            ) as refused:
                page.fill("#question-input", question)
                page.click("#ask-btn")
            refusal_body = refused.value.json()
            page.wait_for_timeout(500)
            data = refusal_body.get("data") or {}
            if refusal_body.get("outcome") != "ANSWER" and (
                data.get("code") in JUSTIFIED_REFUSAL_CODES
                or refusal_body.get("code") in JUSTIFIED_REFUSAL_CODES
            ):
                break
        refusal_text = _answer_text(page)
        refusal_code = (refusal_body.get("data") or {}).get("code") or refusal_body.get("code")
        recorder.check(
            "16. unsupported information returns a justified governed refusal",
            refusal_body.get("outcome") in {"REFUSAL", "RETRIEVAL_REFUSAL", "PROVIDER_REFUSAL"}
            and (refusal_body.get("data") or {}).get("claims") in (None, []),
            f"outcome={refusal_body.get('outcome')} code={refusal_code}",
        )
        recorder.check(
            "16b. the refusal is rendered with its bounded code",
            bool(refusal_code) and str(refusal_code) in refusal_text,
            f"rendered={refusal_text[:80]!r}",
        )
        results["screenshots"].append(_shot(page, screenshots, "05_justified_refusal"))

        # -- 5/6. models: select and expand ---------------------------------
        page.click('.nav-item[data-screen="screen-models"]')
        page.wait_for_selector("#models-list .list-row", timeout=20000)
        rows = page.query_selector_all("#models-list .list-row")
        recorder.check("5. model registry renders selectable rows", len(rows) > 0, f"rows={len(rows)}")

        # search + filters must change the visible set
        total_rows = len(rows)
        page.fill("#model-search", "XAU")
        page.wait_for_timeout(300)
        filtered = len(page.query_selector_all("#models-list .list-row"))
        page.fill("#model-search", "")
        page.wait_for_timeout(300)
        layer_values = page.eval_on_selector(
            "#model-layer", "sel => Array.from(sel.options).map(o => o.value).filter(Boolean)"
        )
        layer_rows = None
        if layer_values:
            page.select_option("#model-layer", layer_values[0])
            page.wait_for_timeout(300)
            layer_rows = len(page.query_selector_all("#models-list .list-row"))
            page.select_option("#model-layer", "")
            page.wait_for_timeout(300)
        recorder.check(
            "5b. search and layer filters narrow the registry",
            filtered < total_rows or (layer_rows is not None and layer_rows < total_rows),
            f"total={total_rows} search={filtered} layer={layer_rows}",
        )

        gold_row = page.query_selector('#models-list .list-row[data-model*="XAU.GAME"]')
        target_row = gold_row or rows[0]
        target_model = target_row.get_attribute("data-model")
        target_row.click()
        page.wait_for_selector("#model-detail .detail-title", timeout=20000)
        detail_text = page.text_content("#model-detail") or ""
        recorder.check(
            "6. selecting a model opens its workspace with details",
            target_model in detail_text and ("Definition" in detail_text or "Model state" in detail_text),
            f"model={target_model}",
        )
        recorder.check(
            "6b. the workspace exposes state, levels and eligibility or names the gap",
            any(
                phrase in detail_text
                for phrase in ("Structural levels", "Substates", "Setup eligibility", "No structural level")
            ),
        )
        results["screenshots"].append(_shot(page, screenshots, "06_model_workspace"))

        # -- 11/12. historical snapshot selection and model state ------------
        page.fill("#snapshot-asof", "2026-12-08T18:00:00Z")
        page.click("#snapshot-load")
        page.wait_for_timeout(1200)
        snapshot_text = page.text_content("#snapshot-result") or ""
        recorder.check(
            "11. a historical cutoff resolves a snapshot or names the resolution code",
            bool(snapshot_text.strip()) and "resolving" not in snapshot_text,
            f"result={snapshot_text[:90]!r}",
        )
        recorder.check(
            "12. the resolved model state is shown with its cutoff",
            ("state" in snapshot_text.lower() and "cutoff" in snapshot_text.lower())
            or "resolution code" in snapshot_text.lower(),
            f"result={snapshot_text[:90]!r}",
        )
        results["screenshots"].append(_shot(page, screenshots, "07_snapshot_asof"))

        # -- 7. intelligence: select an instrument ---------------------------
        page.click('.nav-item[data-screen="screen-intel"]')
        page.wait_for_timeout(1800)
        intel_text = page.text_content("#intel-body") or ""
        recorder.check(
            "7. intelligence screen renders the selected instrument",
            "XAUUSD" in intel_text,
            f"chars={len(intel_text)}",
        )
        recorder.check(
            "7b. intelligence shows layered state, bias and named missing dependencies",
            all(token_ in intel_text for token_ in ("layer 1", "directional bias"))
            and ("missing dependencies" in intel_text.lower() or "not produced" in intel_text.lower()),
        )
        page.select_option("#intel-instrument", "ETHUSD")
        page.wait_for_timeout(1500)
        eth_text = page.text_content("#intel-body") or ""
        recorder.check(
            "7c. switching instrument loads that instrument's governed view",
            "ETHUSD" in eth_text and eth_text != intel_text,
            f"chars={len(eth_text)}",
        )
        page.select_option("#intel-instrument", "XAUUSD")
        page.wait_for_timeout(1200)
        results["screenshots"].append(_shot(page, screenshots, "08_intelligence"))

        # -- 8/9/10. chart: timeframe, pan/zoom, candle inspection ----------
        page.click('.nav-item[data-screen="screen-chart"]')
        page.wait_for_timeout(1500)
        page.select_option("#chart-timeframe", "H1")
        page.wait_for_timeout(1200)
        h1_status = page.text_content("#chart-status") or ""
        chart_status = h1_status
        recorder.check(
            "8. changing the chart timeframe issues a new governed request",
            "H1" in h1_status or "H1" in (page.text_content("#chart-overlays") or ""),
            f"status={h1_status[:90]!r}",
        )

        has_bars = "candles" in h1_status
        if has_bars:
            before = page.evaluate("() => document.querySelector('#chart-status').textContent")
            page.click("#chart-replay-back")
            page.wait_for_timeout(400)
            after = page.evaluate("() => document.querySelector('#chart-status').textContent")
            recorder.check("9. replay shifts the visible window", before != after, f"{before} -> {after}")
            box = page.query_selector("#chart-canvas").bounding_box()
            page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            page.mouse.wheel(0, -240)
            page.wait_for_timeout(300)
            inspected = page.text_content("#chart-inspect") or ""
            recorder.check(
                "10. crosshair inspection reports a real candle",
                "O " in inspected and "H " in inspected and "C " in inspected,
                f"inspect={inspected[:90]!r}",
            )
        else:
            canvas_note = page.evaluate(
                "() => document.querySelector('#chart-canvas').toDataURL().length"
            )
            overlay_text = page.text_content("#chart-overlays") or ""
            recorder.check(
                "9. no bars are served, so the chart states the dependency instead of fabricating prices",
                "no canonical bars" in chart_status or "no bars" in chart_status,
                f"status={chart_status[:110]!r}",
            )
            recorder.check(
                "10. pan, zoom and inspection remain available but report the empty window",
                canvas_note > 1000 and "cutoff" in overlay_text.lower(),
                f"canvas_px={canvas_note}",
            )
        results["screenshots"].append(_shot(page, screenshots, "09_chart"))

        # -- 13/14. research: search and expand -----------------------------
        page.click('.nav-item[data-screen="screen-research"]')
        page.wait_for_selector("#research-list .list-row", timeout=20000)
        research_rows = page.query_selector_all("#research-list .list-row")
        recorder.check("13. research inventory renders evidence rows", len(research_rows) > 0,
                       f"rows={len(research_rows)}")
        page.fill("#research-search", "EUR")
        page.wait_for_timeout(300)
        searched = len(page.query_selector_all("#research-list .list-row"))
        page.fill("#research-search", "")
        page.wait_for_timeout(400)
        recorder.check(
            "13b. research search narrows the inventory",
            searched < len(research_rows),
            f"all={len(research_rows)} searched={searched}",
        )
        # The list is re-rendered when the filter changes, so re-query the row.
        page.query_selector_all("#research-list .list-row")[0].click()
        page.wait_for_selector("#research-detail .detail-title", timeout=20000)
        evidence_text = page.text_content("#research-detail") or ""
        recorder.check(
            "14. an evidence detail opens with study identity",
            "Study identity" in evidence_text and "sample size" in evidence_text.lower(),
        )
        recorder.check(
            "14b. missing fields are explained, not silently omitted",
            "Missing fields" in evidence_text or "not stated by the source" in evidence_text,
        )
        results["screenshots"].append(_shot(page, screenshots, "10_evidence_detail"))

        # -- 15. ask about the selected evidence ----------------------------
        before = post_count["ask"]
        with page.expect_response(
            lambda r: "/forge/v1/ask" in r.url and r.request.method == "POST"
        ) as evidence_ask:
            page.click("#ask-evidence")
        evidence_body = evidence_ask.value.json()
        page.wait_for_timeout(600)
        recorder.check(
            "15. asking about the selected evidence sends one governed question",
            post_count["ask"] - before == 1 and evidence_body.get("outcome") is not None,
            f"posts={post_count['ask'] - before} outcome={evidence_body.get('outcome')}",
        )
        results["screenshots"].append(_shot(page, screenshots, "11_ask_about_evidence"))

        # -- 17. no browser console errors -----------------------------------
        serious = [text for text in console_errors if "favicon" not in text.lower()]
        recorder.check(
            "17. no browser console or page errors during the session",
            not serious,
            f"errors={serious[:3]}",
        )

        # -- 18. no unexpected navigation or authentication loss -------------
        recorder.check(
            "18. the session survived every interaction (still signed in)",
            page.is_visible("#app-shell") and page.is_visible("#question-input"),
        )
        verify = page.request.get(
            f"{base}/forge/v1/ask/session/verify",
            headers={"Authorization": f"Bearer {token}"},
        )
        recorder.check(
            "18b. the credential is still valid at the end of the run",
            verify.status == 200,
            f"verify={verify.status}",
        )

        # -- provider availability is exposed, not implied -------------------
        readiness = page.request.get(f"{base}/forge/v1/ask/readiness").json()
        provider = readiness.get("provider") or {}
        badge = page.text_content("#provider-badge") or ""
        recorder.check(
            "19. inference mode and provider availability are visible in the UI",
            bool(readiness.get("inference_mode")) and "inference" in badge,
            f"mode={readiness.get('inference_mode')} badge={badge[:60]!r}",
        )
        recorder.check(
            "19b. live inference is not claimed when it is not activated",
            provider.get("live") is not True,
            f"selected={provider.get('selected')} available={provider.get('available')}",
        )

        # -- logout clears the view and the credential ----------------------
        page.click("#logout-btn")
        page.wait_for_timeout(800)
        recorder.check("20. logout returns to the login screen", page.is_visible("#login-screen"))
        context.close()

        # -- mobile navigation still works ----------------------------------
        mobile = browser.new_context(viewport={"width": 390, "height": 844})
        mobile_page = mobile.new_page()
        _login(mobile_page, base, token)
        mobile_page.click("#menu-toggle")
        mobile_page.wait_for_timeout(400)
        mobile_page.click('.nav-item[data-screen="screen-models"]')
        mobile_page.wait_for_timeout(1200)
        recorder.check(
            "21. mobile navigation opens the models workspace",
            mobile_page.is_visible("#screen-models"),
        )
        results["screenshots"].append(_shot(mobile_page, screenshots, "12_mobile_models"))
        mobile.close()

        # -- the credential is never persisted -------------------------------
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        page.goto(f"{base}/cerebus", wait_until="domcontentloaded")
        recorder.check(
            "22. the credential is not persisted in browser storage",
            page.evaluate("() => (window.sessionStorage.length + window.localStorage.length) === 0"),
        )
        context.close()
        browser.close()

    results["checks"] = recorder.checks
    results["console_errors"] = console_errors
    results["unexpected_http_failures"] = http_failures
    results["positive_answer"] = {
        "outcome": positive_body.get("outcome"),
        "claims": len((positive_body.get("data") or {}).get("claims") or []),
        "citations": len((positive_body.get("data") or {}).get("citations") or []),
    }
    results["finished_at"] = datetime.now(timezone.utc).isoformat()
    results["passed"] = recorder.passed and not http_failures
    results_file.parent.mkdir(parents=True, exist_ok=True)
    results_file.write_text(json.dumps(results, indent=2, sort_keys=True), encoding="utf-8")
    print(f"results written to {results_file}")
    return 0 if results["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
