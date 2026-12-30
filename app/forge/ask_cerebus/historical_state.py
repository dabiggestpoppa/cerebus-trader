"""Deterministic historical-state answers for Ask CEREBUS (BA-60 / Phase 4).

The six BA-59 research-answer capabilities keep using the existing governed
corpus chain.  This module only adds an explicit historical-state route for
questions about the *selected historical evaluation state*: the completed H1
Gold structure computed at a replay cutoff for one recorded provider.

Properties:

* observed runtime state is kept distinct from historical statistics;
  statistical questions fail closed with ``UNRATIFIED_HISTORICAL_STATISTIC``;
* unsupported questions fail closed instead of inventing an answer;
* all six required capabilities are answered deterministically from the
  structure payload (no LLM, no network, no wall clock);
* prefixed and unprefixed canonical model identifiers are reconciled;
* every answer carries source citations and the exact cutoff/provider.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

__all__ = [
    "HistoricalContextError",
    "HistoricalStateResult",
    "GOLD_MODEL_IDS",
    "detect_historical_capability",
    "detect_unsupported_historical_question",
    "resolve_historical_state",
    "answer_historical_state",
    "CAPABILITIES",
]

GOLD_MODEL_IDS = (
    "MOD.XAU.GAME.L1_L2_L3.V1",
    "XAU.GAME.L1_L2_L3.V1",
)
_GOLD_MODEL_ALIASES = frozenset(
    {
        "MOD.XAU.GAME.L1_L2_L3.V1",
        "XAU.GAME.L1_L2_L3.V1",
        "MOD.XAU.GAME",
        "XAU.GAME",
    }
)
CAPABILITIES = (
    "asian_range",
    "weekly_tier",
    "structural_levels",
    "model_conditions",
    "rekey",
    "missing_data",
)

_CAPABILITY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "rekey",
        re.compile(r"\brekey\b", re.IGNORECASE),
    ),
    (
        "missing_data",
        re.compile(
            r"\bmissing\b.{0,40}\b(data|evidence|bars?|window|partition|observations?)\b"
            r"|\b(data|evidence|bars?|window|observations?)\b.{0,40}\bmissing\b"
            r"|\bwhat\b.{0,30}\b(missing|unavailable)\b"
            r"|\b(data|evidence)\s+(gaps?|unavailable|incomplete)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "asian_range",
        re.compile(r"\basian\s+(range|high|low|session\s+range)\b", re.IGNORECASE),
    ),
    (
        "weekly_tier",
        re.compile(
            r"\bweekly\s+tier\b|\bweek(?:ly)?\s+range\s+tier\b"
            r"|\bwhich\s+tier\b|\btier\s+(?:was|is)\s+active\b"
            r"|\bweekly\s+range\b",
            re.IGNORECASE,
        ),
    ),
    (
        "structural_levels",
        re.compile(
            r"\bstructural\s+levels?\b|\blevels?\s+(?:were|was|are)\s+available\b"
            r"|\bwhat\s+(?:structural\s+)?levels?\b|\bavailable\s+levels?\b"
            r"|\brekey\s+nodes?\b",
            re.IGNORECASE,
        ),
    ),
    (
        "model_conditions",
        re.compile(
            r"\bmodel\s+conditions?\b.{0,60}\b(satisfied|met|fulfilled|active|triggered)\b"
            r"|\bconditions?\b.{0,30}\b(?:had|have|were|was)\b.{0,20}\b(satisfied|met|fulfilled|active|triggered)\b"
            r"|\bwhich\b.{0,20}\bconditions?\b"
            r"|\bsatisfied\s+conditions?\b",
            re.IGNORECASE,
        ),
    ),
)

_HISTORICAL_CUE = re.compile(
    r"\bat\s+this\s+time\b|\bat\s+this\s+cutoff\b|\bat\s+this\s+timestamp\b"
    r"|\bselected\s+historical\b|\bselected\s+replay\b|\bhistorical\s+(state|evaluation|context)\b"
    r"|\bin\s+the\s+replay\b|\bat\s+the\s+selected\s+time\b|\bat\s+the\s+cutoff\b",
    re.IGNORECASE,
)
_STATISTIC_PATTERN = re.compile(
    r"\bwin\s*rate\b|\bwinrate\b|\bprobability\b|\bodds\b|\bexpectancy\b|\bprofit\s*factor\b"
    r"|\bp\s*&\s*l\b|\bpnl\b|\bexpected\s+return\b|\bhow\s+often\b|\bstatistics?\b"
    r"|\bfrequency\b|\blikelihood\b|\bsuccess\s+rate\b|\bcompletion\s+rate\b",
    re.IGNORECASE,
)
_ADVICE_PATTERN = re.compile(
    r"\bshould\s+i\b|\bbuy\b|\bsell\b|\bentry\s+now\b|\btrade\s+now\b|\bforecast\b"
    r"|\bpredict\b|\bfuture\s+price\b|\bwill\s+gold\b|\btarget\s+price\b"
    r"|\brecommendation\b|\btrade\s+signal\b|\bsignal\s+now\b",
    re.IGNORECASE,
)
_LONDON_RANGE = re.compile(r"\bmonday\s+london\s+range\b|\blondon\s+range\b|\bmlr\b", re.IGNORECASE)
_MODEL_TOKEN = re.compile(r"\b(?:MOD\.[A-Z0-9][A-Z0-9_.-]*|XAU\.GAME(?:\.[A-Z0-9_.-]+)?)\b", re.IGNORECASE)


class HistoricalContextError(ValueError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class HistoricalStateResult:
    outcome: str  # ANSWER or REFUSAL
    http_status: int
    payload: dict[str, Any]
    code: str | None = None
    stage: str = "historical_state"


def detect_historical_capability(query: str) -> str | None:
    text = query or ""
    for capability, pattern in _CAPABILITY_PATTERNS:
        if pattern.search(text):
            return capability
    # Seed break/reload is answered by the rekey capability only when the
    # question is explicitly historical; the BA-59 research question
    # "Explain M1 Seed Break and Seed Reload." must stay on the corpus chain.
    if _HISTORICAL_CUE.search(text) and re.search(
        r"\bseed\s+(?:break|reload)\b", text, re.IGNORECASE
    ):
        return "rekey"
    return None


def detect_unsupported_historical_question(query: str) -> tuple[str, str] | None:
    """Return a bounded refusal code for an unsupported historical ask."""

    text = query or ""
    if not _HISTORICAL_CUE.search(text):
        return None
    if _LONDON_RANGE.search(text):
        return (
            "CANONICAL_GAP_LONDON_MLR",
            "Monday London Range has no canonical bounds (GAP-2); the Gold Monday Range is a different object and is never substituted for it.",
        )
    if _STATISTIC_PATTERN.search(text):
        return (
            "UNRATIFIED_HISTORICAL_STATISTIC",
            "Historical statistics are not ratified for promotion on this path and remain distinct from observed historical runtime states; no statistic is produced.",
        )
    if _ADVICE_PATTERN.search(text):
        return (
            "HISTORICAL_ADVICE_OR_FORECAST_UNSUPPORTED",
            "The historical-state path reports observed model state only; advice, forecasts and trade signals are unsupported.",
        )
    return (
        "UNSUPPORTED_HISTORICAL_STATE_QUESTION",
        "Only six historical-state capabilities are supported: Asian range, weekly tier, structural levels, satisfied model conditions, rekey state and missing data/evidence.",
    )


def _parse_as_of(raw: Any) -> datetime | None:
    if raw is None or str(raw).strip() == "":
        return None
    try:
        text = str(raw).strip()
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise HistoricalContextError(
            "HISTORICAL_CONTEXT_INVALID",
            "as_of is not an ISO-8601 timestamp",
        ) from None
    if moment.tzinfo is None:
        raise HistoricalContextError(
            "HISTORICAL_CONTEXT_INVALID",
            "as_of must include an explicit timezone",
        )
    return moment.astimezone(timezone.utc)


def parse_historical_context(context: Any) -> dict[str, Any]:
    if not isinstance(context, dict) or not context:
        raise HistoricalContextError(
            "HISTORICAL_CONTEXT_REQUIRED",
            "A selected historical instrument/cutoff context is required for historical-state answers.",
        )
    instrument = str(context.get("instrument_id") or "").strip().upper()
    if not instrument:
        raise HistoricalContextError(
            "HISTORICAL_CONTEXT_REQUIRED",
            "instrument_id is required in the selected historical context.",
        )
    if instrument in {"XAU/USD", "GOLD"}:
        instrument = "XAUUSD"
    if instrument != "XAUUSD":
        raise HistoricalContextError(
            "HISTORICAL_STATE_INSTRUMENT_UNSUPPORTED",
            f"Historical state is supported only for XAUUSD Gold; received {instrument!r}.",
        )
    as_of = _parse_as_of(context.get("as_of"))
    provider = context.get("provider")
    provider_text = str(provider).strip() if provider not in (None, "") else None
    return {
        "instrument_id": instrument,
        "as_of": as_of,
        "provider": provider_text,
        "as_of_text": as_of.isoformat().replace("+00:00", "Z") if as_of else None,
    }


def _check_model_tokens(query: str) -> tuple[str, str] | None:
    tokens = {match.group(0).upper() for match in _MODEL_TOKEN.finditer(query or "")}
    for token in tokens:
        if token in _GOLD_MODEL_ALIASES:
            continue
        if token.startswith("MOD.") or token.startswith("XAU."):
            return (
                "HISTORICAL_MODEL_MISMATCH",
                f"The selected historical context is the Gold model ({GOLD_MODEL_IDS[0]} / {GOLD_MODEL_IDS[1]}); identifier {token!r} is not reconciled to it.",
            )
    return None


def _claim(text: str, *, label: str, layer: str | None, refs: tuple[str, ...]) -> dict[str, Any]:
    return {
        "epistemic_label": label,
        "layer": layer,
        "source_refs": list(refs),
        "text": text,
        "claim_status": "OBSERVED_HISTORICAL_STATE",
    }


def _section(heading: str, bullets: list[str]) -> dict[str, Any]:
    return {"heading": heading, "bullets": [bullet for bullet in bullets if bullet]}


def _citation(
    ref: str, ref_type: str, status: str, generation: str = "V1"
) -> dict[str, Any]:
    return {
        "source_ref_id": ref,
        "source_ref_type": ref_type,
        "source_status": status,
        "generation": generation,
    }


def _base_citations(structure: dict[str, Any]) -> list[dict[str, Any]]:
    citations = [
        _citation("MOD.XAU.GAME.L1_L2_L3.V1", "MODEL", "CANONICAL_FROZEN", "V1"),
        _citation("XAU.GAME.L1_L2_L3.V1", "MODEL_ALIAS", "UNPREFIXED_ALIAS", "V1"),
    ]
    for source in structure.get("sources") or []:
        path = str(source)
        if path.endswith(".pine"):
            ref_type, status = "PINE_SOURCE", "FROZEN"
        elif "/models/" in path:
            ref_type, status = "MODEL_FREEZE", "FROZEN"
        else:
            ref_type, status = "MODEL_CARD", "CANONICAL"
        citations.append(_citation(path, ref_type, status, "V1" if "V1" in path else "—"))
    provider = structure.get("provider")
    if provider:
        citations.append(
            _citation(
                f"OBS:{structure.get('instrument_id', 'XAUUSD')}:H1:{provider}",
                "RECORDED_OBSERVATIONS",
                "RECORDED_PROVIDER_SLICE",
                str(structure.get("timeframe", "H1")),
            )
        )
        if (structure.get("m5_evidence") or {}).get("available"):
            citations.append(
                _citation(
                    f"OBS:{structure.get('instrument_id', 'XAUUSD')}:M5:{provider}",
                    "RECORDED_OBSERVATIONS",
                    "RECORDED_PROVIDER_SLICE",
                    "M5",
                )
            )
    return citations


def _base_payload(
    structure: dict[str, Any],
    *,
    capability: str,
    context_info: dict[str, Any],
    inference_mode: str,
) -> dict[str, Any]:
    layers = structure.get("layers") or {}
    return {
        "outcome_service": "ANSWER",
        "outcome": "ANSWER",
        "inference_mode": inference_mode,
        "plan_id": "",
        "package_id": "",
        "route_id": "historical-gold-state-offline",
        "stage": "historical_state",
        "as_of": structure.get("cutoff"),
        "cited_refs": [c["source_ref_id"] for c in _base_citations(structure)],
        "citations": _base_citations(structure),
        "numbers": [],
        "sections": [],
        "claims": [],
        "limitations": list(structure.get("limitations") or []) + [
            "This is observed historical model state for the selected cutoff; it is not live data, a trade signal, or a statistical claim.",
            "Historical statistics are not ratified or promoted on this path.",
        ],
        "historical_state": {
            "contract": "BA60_HISTORICAL_ASK_V1",
            "state_kind": "OBSERVED_HISTORICAL_STATE",
            "statistics_policy": "UNRATIFIED_STATISTICS_NOT_PROMOTED",
            "capability": capability,
            "instrument_id": structure.get("instrument_id"),
            "provider": structure.get("provider"),
            "available_providers": structure.get("available_providers") or [],
            "cutoff": structure.get("cutoff"),
            "evaluation_bar": structure.get("evaluation_bar"),
            "structure_status": structure.get("status"),
            "structure_state": structure.get("state"),
            "layer_statuses": {
                name: (layers.get(name) or {}).get("status") for name in ("L1", "L2", "L3")
            },
            "missing_required_windows": (
                (structure.get("data_quality") or {}).get("missing_required_windows") or []
            ),
            "model_ids": list(GOLD_MODEL_IDS),
            "canonical_model_id": "MOD.XAU.GAME.L1_L2_L3.V1",
            "unprefixed_model_id": "XAU.GAME.L1_L2_L3.V1",
            "context": {
                "as_of_requested": context_info.get("as_of_text"),
                "provider_requested": context_info.get("provider"),
                "instrument_id": context_info.get("instrument_id"),
            },
        },
    }


def _refusal(
    code: str,
    detail: str,
    *,
    findings: list[str] | None = None,
    limitations: list[str] | None = None,
    extra: dict[str, Any] | None = None,
) -> HistoricalStateResult:
    payload: dict[str, Any] = {
        "outcome_service": "REFUSAL",
        "outcome": "REFUSAL",
        "stage": "historical_state",
        "code": code,
        "detail": detail,
        "findings": list(findings or []),
        "limitations": list(limitations or []),
        "sections": [],
        "claims": [],
        "citations": [],
        "numbers": [],
        "historical_state": {
            "state_kind": "OBSERVED_HISTORICAL_STATE",
            "statistics_policy": "UNRATIFIED_STATISTICS_NOT_PROMOTED",
        },
    }
    if extra:
        payload.update(extra)
    return HistoricalStateResult(
        outcome="REFUSAL",
        http_status=200,
        payload=payload,
        code=code,
    )


def resolve_historical_state(
    query: str,
    context: Any,
    provider_fn: Callable[..., dict[str, Any]] | None,
    *,
    inference_mode: str = "deterministic-offline",
) -> HistoricalStateResult | None:
    """Intercept a historical-state question, or return None for normal chain.

    None is returned for BA-59 research questions and any question that is not
    an explicit historical-state/unsupported-historical ask; those continue
    through the unchanged corpus retrieval/validation path.
    """

    capability = detect_historical_capability(query)
    unsupported = None if capability else detect_unsupported_historical_question(query)
    if capability is None and unsupported is None:
        return None
    if capability is not None:
        model_error = _check_model_tokens(query)
        if model_error is not None:
            return _refusal(model_error[0], model_error[1])
    else:
        assert unsupported is not None
        return _refusal(unsupported[0], unsupported[1])
    assert capability is not None

    try:
        context_info = parse_historical_context(context)
    except HistoricalContextError as exc:
        return _refusal(exc.code, exc.detail)
    if provider_fn is None:
        return _refusal(
            "HISTORICAL_STATE_UNAVAILABLE",
            "No recorded historical structure resolver is attached; the historical-state answer fails closed.",
        )
    try:
        structure = provider_fn(
            instrument_id=context_info["instrument_id"],
            as_of=context_info["as_of"],
            provider=context_info["provider"],
        )
    except ValueError as exc:
        return _refusal("HISTORICAL_CONTEXT_INVALID", str(exc))
    except Exception:
        return _refusal(
            "HISTORICAL_STATE_UNAVAILABLE",
            "The historical structure calculation could not be completed; no state is invented.",
        )
    if not isinstance(structure, dict):
        return _refusal(
            "HISTORICAL_STATE_UNAVAILABLE",
            "The historical structure resolver returned no evaluation.",
        )

    return answer_historical_state(
        structure,
        capability=capability,
        context_info=context_info,
        inference_mode=inference_mode,
    )


def answer_historical_state(
    structure: dict[str, Any],
    *,
    capability: str,
    context_info: dict[str, Any],
    inference_mode: str = "deterministic-offline",
) -> HistoricalStateResult:
    if capability not in CAPABILITIES:
        return _refusal(
            "UNSUPPORTED_HISTORICAL_STATE_QUESTION",
            f"Unsupported historical-state capability {capability!r}.",
        )

    structure_status = structure.get("status")
    reason = structure.get("reason")
    reason_text = structure.get("reason_text")
    if structure_status != "AVAILABLE" and capability != "missing_data":
        code = reason or "HISTORICAL_STATE_UNAVAILABLE"
        if reason == "PROVIDER_SELECTION_REQUIRED":
            detail = reason_text or "Multiple providers exist; select one provider for the historical evaluation."
            return _refusal(
                "PROVIDER_SELECTION_REQUIRED",
                detail,
                findings=[f"available_providers: {', '.join(structure.get('available_providers') or [])}"],
            )
        if reason == "PROVIDER_NOT_AVAILABLE":
            return _refusal(
                "PROVIDER_NOT_AVAILABLE",
                reason_text or "The requested provider has no recorded observations.",
                findings=[f"available_providers: {', '.join(structure.get('available_providers') or [])}"],
            )
        return _refusal(
            code if code else "HISTORICAL_STATE_UNAVAILABLE",
            reason_text or "No completed historical evaluation state exists at the selected cutoff.",
            findings=[f"available_providers: {', '.join(structure.get('available_providers') or []) or 'none'}"],
        )

    payload = _base_payload(
        structure,
        capability=capability,
        context_info=context_info,
        inference_mode=inference_mode,
    )
    layers = structure.get("layers") or {}
    l1 = layers.get("L1") or {}
    l2 = layers.get("L2") or {}
    l3 = layers.get("L3") or {}
    quality = structure.get("data_quality") or {}
    model_refs = ("MOD.XAU.GAME.L1_L2_L3.V1", "XAU.GAME.L1_L2_L3.V1")
    cutoff = structure.get("cutoff") or "—"
    provider = structure.get("provider") or "—"
    eval_bar = structure.get("evaluation_bar") or {}
    facts: dict[str, Any] = {
        "capability": capability,
        "provider": structure.get("provider"),
        "cutoff": structure.get("cutoff"),
        "evaluation_bar": eval_bar,
        "state": structure.get("state"),
        "layer_statuses": {name: (layers.get(name) or {}).get("status") for name in ("L1", "L2", "L3")},
        "model_ids": list(GOLD_MODEL_IDS),
        "statistics_policy": "UNRATIFIED_STATISTICS_NOT_PROMOTED",
    }
    claims: list[dict[str, Any]] = []
    sections: list[dict[str, Any]] = []

    if capability == "asian_range":
        ar = l1.get("asian_range") or {}
        building = l1.get("building_session")
        facts.update(
            {
                "status": l1.get("status"),
                "reason": l1.get("reason"),
                "session_date": l1.get("session_date"),
                "locked_session_date": l1.get("locked_session_date"),
                "asian_range": ar or None,
                "tier": l1.get("tier"),
                "relative_state": l1.get("relative_state"),
                "relative_ratio": l1.get("relative_ratio"),
                "relative_lookback_sessions": l1.get("relative_lookback_sessions"),
                "relative_lookback_complete": l1.get("relative_lookback_complete"),
                "completeness": l1.get("completeness"),
                "building_session": building,
                "setup": l1.get("setup"),
                "action": l1.get("action"),
                "source_timeframe": l1.get("source_timeframe"),
                "final_m5_candle": l1.get("final_m5_candle"),
                "m5_refinement": l1.get("m5_refinement"),
                "m5_evidence": structure.get("m5_evidence"),
                "concepts": l1.get("concepts"),
            }
        )
        status = l1.get("status")
        source_tf = l1.get("source_timeframe") or "H1"
        if status == "LOCKED":
            final_m5 = l1.get("final_m5_candle") or {}
            text = (
                f"At cutoff {cutoff}, the L1 Asian session {l1.get('session_date')} is LOCKED: "
                f"range {ar.get('low')}–{ar.get('high')} (size {ar.get('size')}, mid {ar.get('mid')}), "
                f"tier {l1.get('tier')}, relative state {l1.get('relative_state')}, "
                f"range source {source_tf}."
                + (
                    f" Final M5 candle opened {final_m5.get('open_time_ny')} and closed {final_m5.get('close_time')}."
                    if source_tf == "M5" and final_m5.get("open_time_ny")
                    else ""
                )
            )
            claims.append(_claim(text, label="OBSERVED_HISTORICAL_STATE", layer="L1", refs=model_refs))
            sections.append(
                _section(
                    "L1 Asian range (locked)",
                    [
                        f"session {l1.get('session_date')} · low {ar.get('low')} · high {ar.get('high')} · size {ar.get('size')} · mid {ar.get('mid')}",
                        f"tier {l1.get('tier')} · relative {l1.get('relative_state')} (lookback {l1.get('relative_lookback_sessions')}/20 complete={str(bool(l1.get('relative_lookback_complete'))).lower()})",
                        f"frozen Pine interface state: {l1.get('setup')} / {l1.get('action')}",
                        f"range source timeframe {source_tf} · final M5 candle {final_m5.get('open_time') or '—'} → {final_m5.get('close_time') or '—'} (open {final_m5.get('open') or '—'}, close {final_m5.get('close') or '—'})",
                        f"structural concepts: setup recognized={((l1.get('concepts') or {}).get('structural_setup_recognition') or {}).get('recognized')} · structural rekey status {((l1.get('concepts') or {}).get('structural_rekey_status')) or '—'} · required confirmation {((l1.get('concepts') or {}).get('required_confirmation_timeframe')) or '—'} · confirmation status {(((l1.get('concepts') or {}).get('observed_confirmation_evidence') or {}).get('status')) or '—'} · entry eligibility {((l1.get('concepts') or {}).get('entry_eligibility')) or '—'}",
                    ],
                )
            )
        elif status == "BUILDING":
            parts = [f"At cutoff {cutoff}, the current Asian session is BUILDING and is not finalized as AVAILABLE."]
            if building:
                parts.append(
                    f"Current session {building.get('session_date')} provisional high {building.get('high')} low {building.get('low')} size {building.get('size')} "
                    f"({building.get('observed_slots')}/{building.get('expected_slots')} {building.get('source') or source_tf} slots observed)."
                )
            if ar:
                parts.append(
                    f"Latest locked session {l1.get('session_date')} remains {ar.get('low')}–{ar.get('high')} (size {ar.get('size')}, tier {l1.get('tier')})."
                )
            claims.append(_claim(" ".join(parts), label="INCOMPLETE_DATA", layer="L1", refs=model_refs))
            sections.append(
                _section(
                    "L1 Asian range (building)",
                    [
                        f"current session {building.get('session_date') if building else '—'} BUILDING · provisional {building.get('low') if building else '—'}–{building.get('high') if building else '—'}",
                        f"latest locked session {l1.get('session_date') or 'none'} · {ar.get('low') if ar else '—'}–{ar.get('high') if ar else '—'}",
                    ],
                )
            )
        elif status == "INCOMPLETE" and l1.get("reason") == "ASIAN_RELATIVE_LOOKBACK_INCOMPLETE":
            comp = l1.get("completeness") or {}
            missing_l1 = [
                w
                for w in ((structure.get("data_quality") or {}).get("missing_required_windows") or [])
                if w.get("layer") == "L1"
            ]
            missing_info = missing_l1[0] if missing_l1 else {}
            samples = missing_info.get("missing_session_samples") or []
            lookback_sessions = l1.get("relative_lookback_sessions") or 0
            claims.append(
                _claim(
                    f"At cutoff {cutoff}, the L1 session {l1.get('session_date')} completed "
                    f"{comp.get('present_slots')}/{comp.get('expected_slots')} expected H1 slots and its observed Asian range is "
                    f"{ar.get('low')}–{ar.get('high')} (size {ar.get('size')}, mid {ar.get('mid')}, tier {l1.get('tier')}). "
                    f"The L1 layer is INCOMPLETE because the required 20-session Asian relative lookback is not complete "
                    f"({lookback_sessions}/20 sessions present); relative state is not finalized. The setup/action fields are the "
                    f"frozen Pine interface computed from the observed session and are not a trade signal."
                    + (f" Missing required sessions include {', '.join(samples[:4])}." if samples else ""),
                    label="INCOMPLETE_DATA",
                    layer="L1",
                    refs=model_refs,
                )
            )
            bullets = [
                f"session {l1.get('session_date')} · observed {ar.get('low') if ar else '—'}–{ar.get('high') if ar else '—'} · size {ar.get('size') if ar else '—'} · tier {l1.get('tier') or '—'}",
                f"session completeness {comp.get('present_slots')}/{comp.get('expected_slots')} · missing {comp.get('missing_slots')}",
                f"20-session relative lookback: sessions present {lookback_sessions}/20 · complete={str(bool(l1.get('relative_lookback_complete'))).lower()}",
            ] + ([f"missing required sessions (sample): {', '.join(samples[:6])}"] if samples else [])
            sections.append(_section("L1 Asian range (observed session; L1 INCOMPLETE)", bullets))
        elif status == "INCOMPLETE":
            comp = l1.get("completeness") or {}
            claims.append(
                _claim(
                    f"At cutoff {cutoff}, the L1 Asian session {l1.get('session_date')} is INCOMPLETE: "
                    f"{comp.get('present_slots')}/{comp.get('expected_slots')} expected {source_tf} slots present, {comp.get('missing_slots')} missing. "
                    f"No finalized tier or setup signal is claimed.",
                    label="INCOMPLETE_DATA",
                    layer="L1",
                    refs=model_refs,
                )
            )
            sections.append(
                _section(
                    "L1 Asian range (incomplete)",
                    [
                        f"session {l1.get('session_date')} · observed {ar.get('low') if ar else '—'}–{ar.get('high') if ar else '—'}",
                        f"completeness {comp.get('present_slots')}/{comp.get('expected_slots')} · missing {comp.get('missing_slots')}",
                    ],
                )
            )
        else:
            claims.append(
                _claim(
                    f"No locked Asian session is available at cutoff {cutoff} (status {status or 'UNAVAILABLE'}).",
                    label="UNAVAILABLE_EVIDENCE",
                    layer="L1",
                    refs=model_refs,
                )
            )
    elif capability == "weekly_tier":
        mr = l2.get("monday_range") or {}
        facts.update(
            {
                "status": l2.get("status"),
                "reason": l2.get("reason"),
                "week_start": l2.get("week_start"),
                "monday_range": mr,
                "tier": mr.get("tier") or l2.get("tier"),
                "weekly_pace": l2.get("weekly_pace"),
                "weekly_consumption": l2.get("weekly_consumption"),
                "normal_week_median": l2.get("normal_week_median"),
                "normal_week_lookback_weeks": l2.get("normal_week_lookback_weeks"),
                "normal_week_lookback_complete": l2.get("normal_week_lookback_complete"),
                "monday_london_range": l2.get("monday_london_range"),
                "legacy_weekly_state": l2.get("legacy_weekly_state"),
            }
        )
        mr_status = mr.get("status")
        tier = mr.get("tier") or l2.get("tier")
        if mr_status == "LOCKED" and tier:
            text = (
                f"At cutoff {cutoff}, the L2 weekly tier for week {l2.get('week_start')} is {tier} "
                f"(Monday Range {mr.get('low')}–{mr.get('high')}, size {mr.get('size')}, LOCKED)."
            )
            if l2.get("normal_week_lookback_complete"):
                text += f" Weekly pace is {l2.get('weekly_pace')} against a 26-week median of {l2.get('normal_week_median')}."
            else:
                text += f" Weekly consumption lookback is INCOMPLETE ({l2.get('normal_week_lookback_weeks')}/26 completed weeks); no pace claim is made."
            claims.append(_claim(text, label="OBSERVED_HISTORICAL_STATE", layer="L2", refs=model_refs))
            sections.append(
                _section(
                    "L2 weekly tier",
                    [
                        f"tier {tier} · week {l2.get('week_start')} · Monday Range {mr.get('low')}–{mr.get('high')} (size {mr.get('size')})",
                        f"weekly pace {l2.get('weekly_pace')} · lookback {l2.get('normal_week_lookback_weeks')}/26 complete={str(bool(l2.get('normal_week_lookback_complete'))).lower()}",
                        "Monday Range is Sunday 17:00 → Monday 17:00 NY; Monday London Range remains UNAVAILABLE (canonical gap GAP-2).",
                    ],
                )
            )
        elif mr_status == "BUILDING":
            claims.append(
                _claim(
                    f"At cutoff {cutoff}, the Monday Range for week {l2.get('week_start')} is BUILDING; no weekly tier is finalized before Monday Range completion. "
                    f"Legacy state: {l2.get('legacy_weekly_state')}.",
                    label="INCOMPLETE_DATA",
                    layer="L2",
                    refs=model_refs,
                )
            )
            sections.append(
                _section(
                    "L2 weekly tier (building)",
                    [
                        f"Monday Range BUILDING · observed slots {mr.get('observed_mr_slots')}/{mr.get('expected_mr_slots')}",
                        "tier not finalized",
                    ],
                )
            )
        elif l2.get("status") == "STALE":
            claims.append(
                _claim(
                    f"The weekly state is STALE at cutoff {cutoff}: no completed H1 observations exist in the current week ({l2.get('reason')}).",
                    label="UNAVAILABLE_EVIDENCE",
                    layer="L2",
                    refs=model_refs,
                )
            )
        else:
            comp = mr.get("completeness") or {}
            if mr_status == "LOCKED" and tier and l2.get("status") == "INCOMPLETE":
                claims.append(
                    _claim(
                        f"The Monday Range tier {tier} is locked for week {l2.get('week_start')}, but the L2 weekly calculation is INCOMPLETE "
                        f"because the 26-week lookback is incomplete ({l2.get('normal_week_lookback_weeks')}/26 completed weeks).",
                        label="INCOMPLETE_DATA",
                        layer="L2",
                        refs=model_refs,
                    )
                )
            else:
                claims.append(
                    _claim(
                        f"At cutoff {cutoff}, no weekly tier is finalized: Monday Range status {mr_status or 'UNAVAILABLE'}"
                        + (
                            f" with {comp.get('missing_slots')} missing expected slots"
                            if mr_status == "INCOMPLETE"
                            else ""
                        )
                        + ".",
                        label="INCOMPLETE_DATA" if mr_status == "INCOMPLETE" else "UNAVAILABLE_EVIDENCE",
                        layer="L2",
                        refs=model_refs,
                    )
                )
    elif capability == "structural_levels":
        levels = list(structure.get("levels") or [])
        by_layer: dict[str, list[dict[str, Any]]] = {"L1": [], "L2": [], "L3": []}
        for level in levels:
            by_layer.setdefault(str(level.get("layer")), []).append(level)
        facts.update(
            {"levels": levels, "level_count": len(levels), "levels_by_layer": by_layer},
        )
        if levels:
            bullets = [
                f"{lvl.get('layer')} · {lvl.get('label')} = {lvl.get('price')} ({lvl.get('kind')})"
                for lvl in levels
            ]
            sections.append(_section("Available structural levels", bullets))
            claims.append(
                _claim(
                    f"At cutoff {cutoff}, {len(levels)} structural levels are available from the complete required windows "
                    f"(L1 {len(by_layer.get('L1', []))}, L2 {len(by_layer.get('L2', []))}, L3 {len(by_layer.get('L3', []))}).",
                    label="OBSERVED_HISTORICAL_STATE",
                    layer=None,
                    refs=model_refs,
                )
            )
        else:
            reasons = [
                f"{name} {((layers.get(name) or {}).get('status') or 'UNAVAILABLE')}"
                for name in ("L1", "L2", "L3")
            ]
            claims.append(
                _claim(
                    f"No structural level is emitted at cutoff {cutoff}: required windows are not complete or available ({'; '.join(reasons)}).",
                    label="INCOMPLETE_DATA",
                    layer=None,
                    refs=model_refs,
                )
            )
            sections.append(_section("Available structural levels", ["none — see layer states"]))
    elif capability == "model_conditions":
        seed = l3.get("seed") or {}
        prior = l3.get("quarter_prior") or {}
        m1 = l3.get("m1") or {}
        acc = l3.get("acceptance") or {}
        acc_states = acc.get("states") or {}
        tp = l2.get("tuesday_path") or {}
        mr = l2.get("monday_range") or {}
        satisfied: list[dict[str, Any]] = []
        if l1.get("status") == "LOCKED":
            satisfied.append({"layer": "L1", "condition": "Asian session LOCKED", "detail": f"tier {l1.get('tier')}, relative {l1.get('relative_state')}"})
        if mr.get("status") == "LOCKED":
            satisfied.append({"layer": "L2", "condition": "Monday Range LOCKED", "detail": f"tier {l2.get('tier')}, range {mr.get('low')}–{mr.get('high')}"})
        if l2.get("weekly_occ"):
            satisfied.append({"layer": "L2", "condition": "Weekly OCC", "detail": l2.get("weekly_direction")})
        if tp.get("locked"):
            satisfied.append({"layer": "L2", "condition": "Tuesday 15:00 NY checkpoint LOCKED", "detail": f"direction {tp.get('direction')}, pace {tp.get('pace_at_lock')}"})
        if seed.get("status") == "LOCKED":
            satisfied.append({"layer": "L3", "condition": "D1-D3 seed LOCKED", "detail": f"direction {seed.get('direction')}, range {seed.get('range')}"})
        if seed.get("break_triggered"):
            satisfied.append({"layer": "L3", "condition": "M1 Seed Break triggered", "detail": f"seed edge {seed.get('directional_edge')}"})
        if seed.get("reload_triggered"):
            satisfied.append({"layer": "L3", "condition": "M1 Seed Reload triggered", "detail": "H1 recovery through seed 25"})
        if prior.get("status") == "LOCKED":
            satisfied.append({"layer": "L3", "condition": "D2-D11 quarter prior LOCKED", "detail": f"direction {prior.get('direction')}"})
        if m1.get("status") == "LOCKED":
            satisfied.append({"layer": "L3", "condition": "Full M1 LOCKED", "detail": f"direction {m1.get('direction')}, range {m1.get('range')}"})
        for name, info in acc_states.items():
            if isinstance(info, dict) and info.get("active"):
                satisfied.append({"layer": "L3", "condition": f"Promoted state {name}", "detail": f"acceptance counts {acc.get('counts')}"})
        if l3.get("m2_reload_aoi"):
            satisfied.append({"layer": "L3", "condition": "M2 Normal Reload AOI", "detail": "context only, no standalone entry"})
        facts.update(
            {
                "satisfied_conditions": satisfied,
                "acceptance_counts": acc.get("counts"),
                "acceptance_status": acc.get("status"),
                "seed_status": seed.get("status"),
                "quarter_prior_status": prior.get("status"),
                "m1_status": m1.get("status"),
                "tuesday_path_status": tp.get("status"),
                "monday_range_status": mr.get("status"),
                "l1_status": l1.get("status"),
            }
        )
        if satisfied:
            bullets = [f"{item['layer']} · {item['condition']} — {item['detail']}" for item in satisfied]
            sections.append(_section("Satisfied frozen model conditions", bullets))
            claims.append(
                _claim(
                    f"At cutoff {cutoff}, {len(satisfied)} frozen model condition(s) are satisfied: "
                    + "; ".join(f"{item['condition']} ({item['layer']})" for item in satisfied)
                    + ".",
                    label="OBSERVED_HISTORICAL_STATE",
                    layer=None,
                    refs=model_refs,
                )
            )
        else:
            claims.append(
                _claim(
                    f"No complete frozen model condition is verified at cutoff {cutoff}; layer states: "
                    + ", ".join(f"{n}={((layers.get(n) or {}).get('status') or 'UNAVAILABLE')}" for n in ("L1", "L2", "L3"))
                    + ".",
                    label="INCOMPLETE_DATA",
                    layer=None,
                    refs=model_refs,
                )
            )
            sections.append(_section("Satisfied frozen model conditions", ["none verified — see missing data"]))
    elif capability == "rekey":
        rekey = l3.get("rekey") or {}
        seed = l3.get("seed") or {}
        m1 = l3.get("m1") or {}
        m1_levels = m1.get("levels") or {}
        l1_concepts = l1.get("concepts") or {}
        confirmation_evidence = rekey.get("confirmation_evidence") or {}
        seed_events = seed.get("events") or []
        facts.update(
            {
                "rekey": rekey,
                "state": rekey.get("state"),
                "basis": rekey.get("basis"),
                "source_state": rekey.get("source_state"),
                "structural_setup_recognition": l1_concepts.get("structural_setup_recognition"),
                "structural_rekey_status": rekey.get("structural_state"),
                "required_confirmation_timeframe": rekey.get("required_confirmation_timeframe"),
                "observed_confirmation_evidence": confirmation_evidence,
                "confirmation_status": rekey.get("confirmation_status"),
                "confirmation_observed": rekey.get("confirmation_observed"),
                "entry_eligibility": rekey.get("entry_eligibility"),
                "entry_eligibility_reason": rekey.get("entry_eligibility_reason"),
                "invalidation": rekey.get("invalidation"),
                "l1_setup": l1.get("setup"),
                "l1_action": l1.get("action"),
                "l1_source_timeframe": l1.get("source_timeframe"),
                "l1_final_m5_candle": l1.get("final_m5_candle"),
                "seed_status": seed.get("status"),
                "seed_break_triggered": seed.get("break_triggered"),
                "seed_reload_visited": seed.get("reload_visited"),
                "seed_reload_triggered": seed.get("reload_triggered"),
                "seed_reload_invalidated": seed.get("reload_invalidated"),
                "seed_events": seed_events,
                "seed_break_event": seed.get("break_event"),
                "seed_revisit_event": seed.get("revisit_event"),
                "seed_recovery_event": seed.get("recovery_event"),
                "seed_completion_event": seed.get("completion_event"),
                "seed_invalidation_event": seed.get("reload_invalidation_event") or seed.get("break_invalidation_event"),
                "seed_chronology_policy": seed.get("chronology_policy"),
                "m1_status": m1.get("status"),
                "m1_levels": {key: m1_levels.get(key) for key in ("25", "50", "68")},
                "close": eval_bar.get("close"),
                "m5_evidence": structure.get("m5_evidence"),
                "quarter_zone": structure.get("quarter_zone"),
            }
        )
        state = rekey.get("state") or "NOT_ACTIVE"
        basis = "; ".join(rekey.get("basis") or []) or "No basis recorded."
        structural_status = rekey.get("structural_state") or "—"
        required_tf = rekey.get("required_confirmation_timeframe") or "—"
        confirmation_status = rekey.get("confirmation_status") or "—"
        entry = rekey.get("entry_eligibility") or "NOT_ELIGIBLE"
        invalidation = rekey.get("invalidation") or {}
        invalidation_text = (
            f"invalidation {invalidation.get('price')} ({invalidation.get('rule') or invalidation.get('timeframe') or '—'})"
            if invalidation.get("price")
            else "no numeric invalidation defined"
        )
        evidence_time = confirmation_evidence.get("timestamp") or confirmation_evidence.get("candle_close") or "—"
        if state == "CONFIRMED":
            label = "OBSERVED_HISTORICAL_STATE"
            text = (
                f"Rekey state at cutoff {cutoff} is CONFIRMED (source {rekey.get('source_state') or '—'}); "
                f"structural setup: {l1.get('setup') or '—'} / {l1.get('action') or '—'}; "
                f"structural rekey status {structural_status}; required confirmation timeframe {required_tf}; "
                f"observed confirmation evidence {confirmation_status} on candle closing {evidence_time}; "
                f"entry eligibility {entry} ({rekey.get('entry_eligibility_reason') or '—'}); {invalidation_text}. "
                f"Basis: {basis}."
            )
        elif state == "DEVELOPING":
            label = "OBSERVED_HISTORICAL_STATE"
            text = (
                f"Rekey state at cutoff {cutoff} is DEVELOPING, not confirmed. "
                f"Structural setup: {l1.get('setup') or '—'} / {l1.get('action') or '—'}; "
                f"structural rekey status {structural_status}; required confirmation timeframe {required_tf}; "
                f"observed confirmation status {confirmation_status} ({confirmation_evidence.get('reason') or 'not observed'}); "
                f"entry eligibility {entry} ({rekey.get('entry_eligibility_reason') or '—'}); {invalidation_text}. "
                + (
                    "H1 structure is never treated as M5 confirmation. "
                    if required_tf == "M5"
                    else ""
                )
                + f"Basis: {basis}."
            )
        elif state in {"INCOMPLETE", "STALE", "UNAVAILABLE"}:
            label = "INCOMPLETE_DATA"
            text = (
                f"Rekey state at cutoff {cutoff} is {state}; confirmation is not available. "
                f"required confirmation timeframe {required_tf}; confirmation status {confirmation_status}; "
                f"entry eligibility {entry}. Basis: {basis}."
            )
        else:
            label = "OBSERVED_HISTORICAL_STATE"
            text = (
                f"No rekey state is active/confirmed at cutoff {cutoff}. "
                f"Structural setup: {l1.get('setup') or '—'}; required confirmation timeframe {required_tf}; "
                f"confirmation status {confirmation_status}; entry eligibility {entry}. Basis: {basis}."
            )
        claims.append(_claim(text, label=label, layer="L3", refs=model_refs))
        bullets = [
            f"state {state} · source {rekey.get('source_state') or '—'}",
            f"basis: {basis}",
            f"structural setup recognition: {l1.get('setup') or '—'} / {l1.get('action') or '—'} (recognized={((l1_concepts.get('structural_setup_recognition') or {}).get('recognized'))})",
            f"structural rekey status: {structural_status}",
            f"required confirmation timeframe: {required_tf} · observed confirmation status: {confirmation_status} (observed={bool(rekey.get('confirmation_observed'))})",
            f"confirmation evidence: {confirmation_evidence.get('event') or confirmation_evidence.get('rule_status') or '—'} · candle open {confirmation_evidence.get('candle_open') or '—'} → close {confirmation_evidence.get('candle_close') or evidence_time}",
            f"entry eligibility: {entry} ({rekey.get('entry_eligibility_reason') or '—'}) · {invalidation_text}",
            f"seed break {bool(seed.get('break_triggered'))} · reload visited {bool(seed.get('reload_visited'))} · reload triggered {bool(seed.get('reload_triggered'))} · reload invalidated {bool(seed.get('reload_invalidated'))}",
            f"M1 25/50/68: {m1_levels.get('25') or '—'} / {m1_levels.get('50') or '—'} / {m1_levels.get('68') or '—'} · close {eval_bar.get('close') or '—'}",
        ]
        if seed.get("chronology_policy"):
            bullets.append(f"seed chronology: {seed.get('chronology_policy')}")
        for event in seed_events:
            ev = event.get("evidence") or {}
            bullets.append(
                f"seed event {event.get('event')} at {event.get('timestamp')} "
                f"(candle {event.get('candle_open')} → {event.get('candle_close')}; evidence {', '.join(f'{k}={v}' for k, v in ev.items())})"
            )
        sections.append(_section("Rekey status", bullets))
    else:  # missing_data
        missing = list(quality.get("missing_required_windows") or [])
        structure_reason = structure.get("reason")
        bullets: list[str] = []
        if structure_status != "AVAILABLE":
            bullets.append(f"structure UNAVAILABLE: {structure_reason or 'unknown'} — {structure.get('reason_text') or ''}".strip())
            available = structure.get("available_providers") or []
            bullets.append(f"available providers: {', '.join(available) if available else 'none'}")
        else:
            bullets.append(
                f"cutoff {cutoff} · evaluation bar {eval_bar.get('open_time') or '—'} · last bar close {quality.get('last_bar_close') or '—'} · stale={str(bool(quality.get('stale'))).lower()}"
            )
            if quality.get("stale"):
                bullets.append(
                    f"STALE: {quality.get('expected_slots_after_last_close')} expected H1 slots closed after the last stored bar and at/before the cutoff."
                )
            for name in ("L1", "L2", "L3"):
                layer = layers.get(name) or {}
                bullets.append(
                    f"{name}: {layer.get('status') or 'UNAVAILABLE'}"
                    + (f" — {layer.get('reason')}" if layer.get("reason") else "")
                )
            if missing:
                for window in missing:
                    if "completeness" in window:
                        comp = window["completeness"] or {}
                        bullets.append(
                            f"missing required window {window.get('layer')} · {window.get('window')}: "
                            f"{comp.get('present_slots')}/{comp.get('expected_slots')} slots, missing {comp.get('missing_slots')}"
                            + (f" (e.g. {', '.join(comp.get('missing_slot_samples') or [])})" if comp.get("missing_slot_samples") else "")
                        )
                    elif "missing_slots" in window:
                        bullets.append(
                            f"missing required window {window.get('layer')} · {window.get('window')}: missing {window.get('missing_slots')} slots"
                            + (f" (e.g. {', '.join(window.get('missing_slot_samples') or [])})" if window.get("missing_slot_samples") else "")
                        )
                    elif "complete_weeks" in window:
                        bullets.append(
                            f"missing required window {window.get('layer')} · {window.get('window')}: complete weeks {window.get('complete_weeks')}/{window.get('required_weeks')}"
                            + (f" (required prior weeks present {window.get('prior_weeks_present')})" if window.get("prior_weeks_present") is not None else "")
                            + (f" (e.g. missing weeks {', '.join(window.get('missing_week_samples') or [])})" if window.get("missing_week_samples") else "")
                        )
                    elif "sessions_present" in window:
                        bullets.append(
                            f"missing required window {window.get('layer')} · {window.get('window')}: "
                            f"sessions present {window.get('sessions_present')}/{window.get('required_sessions')}, "
                            f"complete sessions {window.get('complete_sessions')}"
                            + (f" (e.g. missing sessions {', '.join(window.get('missing_session_samples') or [])})" if window.get("missing_session_samples") else "")
                        )
                    else:
                        bullets.append(f"missing required window: {window}")
            else:
                bullets.append("No missing required evaluation window was detected for the selected evaluation.")
            m5_ev = structure.get("m5_evidence") or {}
            bullets.append(
                f"M5 evidence: available={bool(m5_ev.get('available'))} · completed bars by cutoff {m5_ev.get('bars_completed_by_cutoff') or 0} · "
                f"L1 source {m5_ev.get('source_timeframe') or 'H1'} · final Asian M5 candle {(m5_ev.get('final_asian_candle') or {}).get('open_time') or '—'} → {(m5_ev.get('final_asian_candle') or {}).get('close_time') or '—'} · "
                f"L1 confirmation rule {m5_ev.get('l1_confirmation_rule_status') or '—'} / status {m5_ev.get('l1_confirmation_status') or '—'}"
            )
            if structure.get("quarter_zone"):
                qz = structure.get("quarter_zone") or {}
                bullets.append(f"quarter zone: {qz.get('status')} — {qz.get('reason')}: {qz.get('note')}")
            for item in structure.get("limitations") or []:
                if "M5" in item or "London" in item:
                    bullets.append(f"disclosed evidence not evaluated/missing: {item}")
        facts.update(
            {
                "data_quality": quality,
                "missing_required_windows": missing,
                "structure_status": structure_status,
                "structure_reason": structure_reason,
                "provider": structure.get("provider"),
                "available_providers": structure.get("available_providers") or [],
                "limitations": structure.get("limitations") or [],
                "monday_london_range": structure.get("monday_london_range"),
            }
        )
        claims.append(
            _claim(
                (
                    f"Missing data/evidence at cutoff {cutoff}: "
                    + ("; ".join(bullets[:4]) if bullets else "none reported")
                    if structure_status == "AVAILABLE"
                    else f"Historical evaluation is unavailable: {structure.get('reason') or 'unavailable'}."
                ),
                label="INCOMPLETE_DATA" if structure_status == "AVAILABLE" and (missing or quality.get("stale") or structure.get("state") in {"INCOMPLETE", "STALE", "BUILDING"}) else "UNAVAILABLE_EVIDENCE",
                layer=None,
                refs=model_refs,
            )
        )
        sections.append(_section("Missing data and evidence", bullets or ["see historical state metadata"]))

    payload["facts"] = facts
    payload["claims"] = claims
    payload["sections"] = sections
    payload["historical_state"]["facts_capability"] = capability
    payload["cited_refs"] = list(dict.fromkeys(
        [*payload["cited_refs"], *(ref for claim in claims for ref in claim.get("source_refs") or [])]
    ))
    return HistoricalStateResult(
        outcome="ANSWER",
        http_status=200,
        payload=payload,
        code=None,
        stage="historical_state",
    )
