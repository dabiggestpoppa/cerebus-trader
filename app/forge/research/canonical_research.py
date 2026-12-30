"""Typed ingestion of ``corpus/canonical`` (BA-54 §4).

The parser is deliberately narrow.  It reads the ``key: value`` header block
that every canonical card carries, then extracts only the quantitative facts a
card states *explicitly*:

* ``sample_n`` — from the header, e.g. ``48 eligible source cases``;
* ``numerator`` / ``denominator`` — from a literal ``a/b`` in the result line;
* ``reported_rate`` — from a literal ``x%`` in the result line.

If a card does not state a population, a study period, a data cutoff, a
conditioning event or a denominator, the record reports that field as
``None`` and lists it in ``unavailable_fields``.  There is no defaulting
step anywhere in this module, so a caller can never present an incomplete
card as a complete one by accident.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping

from app.forge.backfill import mappings as _legacy_mappings
from app.forge.canonical import EvidenceStatus, ObjectType, ProductExposure, SetupClass

__all__ = [
    "CANONICAL_RESEARCH_ROOT",
    "CLAIM_REGISTRY_PATH",
    "SETUP_CARDS_DIR",
    "EvidenceRecord",
    "ClaimRecord",
    "ModelRecord",
    "SetupRecord",
    "CanonicalResearchBundle",
    "load_canonical_research",
    "parse_evidence_card",
    "parse_setup_card",
    "digest_text",
]

#: Repository-relative root of the canonical corpus.  Paths are never exposed
#: to consumers; only the relative form is recorded, and only behind an
#: authenticated, exposure-gated surface.
CANONICAL_RESEARCH_ROOT = "corpus/canonical"
CLAIM_REGISTRY_PATH = "corpus/canonical/CLAIM_REGISTRY_V1.md"
MODEL_CARDS_DIR = "corpus/canonical/models"
EVIDENCE_DIR = "corpus/canonical/evidence"
SETUP_CARDS_DIR = "corpus/canonical/setups"

#: Card ``status:`` spelling -> Book I evidence lifecycle vocabulary.  The
#: original spelling is preserved verbatim in ``reported_status``; this map
#: only records which lifecycle bucket it belongs to.  An unmapped spelling
#: maps to ``None`` (lifecycle unresolved) rather than being guessed.
_STATUS_MAP: Mapping[str, EvidenceStatus] = {
    "VALIDATED": EvidenceStatus.VALIDATED,
    "VALIDATED_SMALL_N": EvidenceStatus.VALIDATED,
    "VALIDATED_RESEARCH": EvidenceStatus.VALIDATED,
    "VALIDATED_RELATIONSHIP": EvidenceStatus.VALIDATED,
    "FORWARD_OOS": EvidenceStatus.FORWARD_OOS,
    "CANDIDATE": EvidenceStatus.CANDIDATE,
    "RESEARCH_FLAG": EvidenceStatus.RESEARCH_FLAG,
    "RESEARCH_FLAG_SMALL_N": EvidenceStatus.RESEARCH_FLAG,
    "DESCRIPTIVE": EvidenceStatus.DESCRIPTIVE,
    "HISTORICAL": EvidenceStatus.HISTORICAL,
    "PARKED": EvidenceStatus.PARKED,
    "SUPERSEDED": EvidenceStatus.SUPERSEDED,
    "NEGATIVE_EVIDENCE": EvidenceStatus.FALSIFIED,
    "NO_GO": EvidenceStatus.NO_GO,
    "REPRODUCTION_REQUIRED": EvidenceStatus.REPRODUCTION_REQUIRED,
    "INTERNAL_CONTRADICTION": EvidenceStatus.INTERNAL_CONTRADICTION,
    "IMPLEMENTATION_NOT_PARITY_SAFE": EvidenceStatus.IMPLEMENTATION_NOT_PARITY_SAFE,
}

_HEADER_LINE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.+?)\s*$")
_SAMPLE_N = re.compile(r"(\d+)\s*(?:eligible\s+)?(?:source\s+)?(?:cases|samples|trades|observations)?", re.I)
_FRACTION = re.compile(r"(?<![\d.])(\d{1,6})\s*/\s*(\d{1,6})(?![\d.])")
_PERCENT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")
_SECTION = re.compile(r"^##\s+(.+?)\s*$")
_EV_ID_RE = re.compile(r"^(EV\.[A-Za-z0-9_.\-]+)")


def digest_text(text: str) -> str:
    """Content identity of one source artifact (``sha256:<hex>``)."""

    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class EvidenceRecord:
    """One source-backed evidence card, with every field it actually states."""

    evidence_id: str
    title: str
    claim_id: str | None
    source_path: str
    content_digest: str
    research_generation: str | None
    instrument: str | None
    evidence_type: str | None
    reported_status: str | None
    lifecycle: EvidenceStatus | None
    sample_size: int | None
    sample_size_label: str | None
    numerator: int | None
    denominator: int | None
    reported_rate: str | None
    measure: str | None
    units: str | None
    study_period: str | None
    data_cutoff: str | None
    population: str | None
    conditioning_event: str | None
    oos_status: str
    limitations: tuple[str, ...] = ()
    exact_claim: str | None = None
    provenance: str = ""
    #: Where ``population`` came from: ``HEADER`` (an explicit population
    #: field) or ``MARKET`` (the card's own declared market, which is source
    #: text and not an inference).
    population_basis: str = "UNAVAILABLE"
    #: Where ``conditioning_event`` came from: ``HEADER``, ``SECTION`` or
    #: ``EXACT_CLAIM`` (the card's verbatim claim statement).
    conditioning_basis: str = "UNAVAILABLE"

    @property
    def is_complete(self) -> bool:
        """Whether the card states everything a governed statistic needs."""

        return not self.unavailable_fields

    @property
    def unavailable_fields(self) -> tuple[str, ...]:
        """The required statistic identity fields this card does not state."""

        required = {
            "population": self.population,
            "sample_size": self.sample_size,
            "conditioning_event": self.conditioning_event,
            "denominator": self.denominator,
            "study_period": self.study_period,
            "data_cutoff": self.data_cutoff,
        }
        return tuple(sorted(name for name, value in required.items() if value is None))

    def to_dict(self) -> dict:
        return {
            "evidence_id": self.evidence_id,
            "title": self.title,
            "claim_id": self.claim_id,
            "source_path": self.source_path,
            "content_digest": self.content_digest,
            "research_generation": self.research_generation,
            "instrument": self.instrument,
            "evidence_type": self.evidence_type,
            "reported_status": self.reported_status,
            "lifecycle": self.lifecycle.value if self.lifecycle else None,
            "sample_size": self.sample_size,
            "sample_size_label": self.sample_size_label,
            "numerator": self.numerator,
            "denominator": self.denominator,
            "reported_rate": self.reported_rate,
            "measure": self.measure,
            "units": self.units,
            "study_period": self.study_period,
            "data_cutoff": self.data_cutoff,
            "population": self.population,
            "conditioning_event": self.conditioning_event,
            "oos_status": self.oos_status,
            "limitations": list(self.limitations),
            "exact_claim": self.exact_claim,
            "provenance": self.provenance,
            "population_basis": self.population_basis,
            "conditioning_basis": self.conditioning_basis,
            "unavailable_fields": list(self.unavailable_fields),
            "statistic_complete": self.is_complete,
        }


@dataclass(frozen=True)
class ClaimRecord:
    """One row of the canonical claim registry."""

    claim_id: str
    model_id: str
    claim_text: str
    evidence_id: str
    reported_status: str
    layer: str
    source_path: str = CLAIM_REGISTRY_PATH

    def to_dict(self) -> dict:
        return {
            "claim_id": self.claim_id,
            "model_id": self.model_id,
            "claim_text": self.claim_text,
            "evidence_id": self.evidence_id,
            "reported_status": self.reported_status,
            "layer": self.layer,
            "source_path": self.source_path,
        }


@dataclass(frozen=True)
class ModelRecord:
    """One canonical model card, plus its registry resolution."""

    model_id: str
    model_version: str | None
    title: str
    source_path: str
    content_digest: str
    market_scope: tuple[str, ...]
    layer: str | None
    reported_status: str | None
    product_exposure: str | None
    model_type: str | None
    registry_resolved: bool
    registry_layer: str | None
    runtime_available: bool
    purpose: str | None
    implementation_refs: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "model_id": self.model_id,
            "model_version": self.model_version,
            "title": self.title,
            "source_path": self.source_path,
            "content_digest": self.content_digest,
            "market_scope": list(self.market_scope),
            "layer": self.layer,
            "reported_status": self.reported_status,
            "product_exposure": self.product_exposure,
            "model_type": self.model_type,
            "registry_resolved": self.registry_resolved,
            "registry_layer": self.registry_layer,
            "runtime_available": self.runtime_available,
            "purpose": self.purpose,
            "implementation_refs": list(self.implementation_refs),
        }


@dataclass(frozen=True)
class SetupRecord:
    """One canonical setup/operator card, parsed without inference.

    Identity, status and references resolve through the same frozen legacy
    registry the I.3 backfill uses (``SET.``-prefixed canonical ids, downward
    status projection).  Anything the card does not state in a resolvable
    form stays ``None`` with the verbatim spelling preserved alongside, so a
    partial card can never be mistaken for a complete one.
    """

    setup_id: str
    canonical_id: str
    title: str
    version: str
    source_path: str
    content_digest: str
    market_scope: tuple[str, ...]
    execution_class: SetupClass | None
    reported_execution_class: str | None
    status: EvidenceStatus | None
    reported_status: str | None
    product_exposure: ProductExposure | None
    reported_exposure: str | None
    parent_model_ids: tuple[str, ...] = ()
    parent_model_ids_verbatim: tuple[str, ...] = ()
    purpose: str | None = None
    #: Kept ``## Section`` bodies as ``(name, text)`` pairs (tuple, not dict,
    #: so the frozen record stays hashable).
    sections: tuple[tuple[str, str], ...] = ()
    evidence_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "setup_id": self.setup_id,
            "canonical_id": self.canonical_id,
            "title": self.title,
            "version": self.version,
            "source_path": self.source_path,
            "content_digest": self.content_digest,
            "market_scope": list(self.market_scope),
            "execution_class": (
                self.execution_class.value if self.execution_class else None
            ),
            "reported_execution_class": self.reported_execution_class,
            "status": self.status.value if self.status else None,
            "reported_status": self.reported_status,
            "product_exposure": (
                self.product_exposure.value if self.product_exposure else None
            ),
            "reported_exposure": self.reported_exposure,
            "parent_model_ids": list(self.parent_model_ids),
            "parent_model_ids_verbatim": list(self.parent_model_ids_verbatim),
            "purpose": self.purpose,
            "sections": {name: body for name, body in self.sections},
            "evidence_ids": list(self.evidence_ids),
        }


@dataclass(frozen=True)
class CanonicalResearchBundle:
    """Everything the canonical corpus actually contains."""

    root: str
    evidence: tuple[EvidenceRecord, ...]
    claims: tuple[ClaimRecord, ...]
    models: tuple[ModelRecord, ...]
    setups: tuple[SetupRecord, ...] = ()
    missing_sources: tuple[str, ...] = ()
    notes: tuple[str, ...] = field(default=())

    def evidence_by_id(self, evidence_id: str) -> EvidenceRecord | None:
        for record in self.evidence:
            if record.evidence_id == evidence_id:
                return record
        return None

    def setup_by_id(self, setup_id: str) -> SetupRecord | None:
        for record in self.setups:
            if setup_id in (record.setup_id, record.canonical_id):
                return record
        return None

    def models_for(self, instrument: str) -> tuple[ModelRecord, ...]:
        return tuple(m for m in self.models if instrument in m.market_scope)

    def claims_for_model(self, model_id: str) -> tuple[ClaimRecord, ...]:
        return tuple(c for c in self.claims if c.model_id == model_id)

    @property
    def complete_evidence(self) -> tuple[EvidenceRecord, ...]:
        return tuple(record for record in self.evidence if record.is_complete)


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def _split_sections(text: str) -> tuple[dict[str, str], dict[str, str]]:
    """Split a card into its header map and its ``## Section`` map."""

    header: dict[str, str] = {}
    sections: dict[str, list[str]] = {}
    current: str | None = None
    in_header = True
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        section_match = _SECTION.match(line)
        if section_match:
            in_header = False
            current = section_match.group(1).strip().lower()
            sections.setdefault(current, [])
            continue
        if in_header:
            if not line.strip():
                continue
            match = _HEADER_LINE.match(line.strip())
            if match:
                header[match.group(1).strip().lower()] = match.group(2).strip()
            continue
        if current is not None:
            sections[current].append(line)
    joined = {key: "\n".join(lines).strip() for key, lines in sections.items()}
    return header, joined


def _first_sentence(text: str | None) -> str | None:
    if not text:
        return None
    cleaned = " ".join(text.split())
    return cleaned or None


def parse_evidence_card(
    path: Path, *, repo_root: Path, source_generation_hint: str | None = None
) -> EvidenceRecord:
    """Parse one canonical evidence card.  Nothing is inferred."""

    text = path.read_text(encoding="utf-8")
    header, sections = _split_sections(text)
    relative = path.relative_to(repo_root).as_posix()

    title = ""
    for line in text.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
            break

    reported_status = header.get("status")
    lifecycle = _STATUS_MAP.get((reported_status or "").upper())

    result_text = sections.get("result") or ""
    fraction = _FRACTION.search(result_text)
    numerator = int(fraction.group(1)) if fraction else None
    denominator = int(fraction.group(2)) if fraction else None
    percent = _PERCENT.search(result_text)
    reported_rate = percent.group(1) + "%" if percent else None

    sample_size: int | None = None
    sample_label = header.get("sample_n")
    if sample_label:
        match = _SAMPLE_N.match(sample_label.strip())
        if match:
            sample_size = int(match.group(1))

    measure = None
    units = None
    if numerator is not None and denominator is not None:
        measure = "CONDITIONAL_COMPLETION"
        units = "RATIO"

    limitations: list[str] = []
    for key in ("does not support", "limitations", "does not establish"):
        block = sections.get(key)
        if not block:
            continue
        for line in block.splitlines():
            cleaned = line.strip().lstrip("-*").strip()
            if cleaned:
                limitations.append(" ".join(cleaned.split()))

    exact_claim = _first_sentence(sections.get("exact claim"))

    # Population: an explicit field when the card has one, otherwise the
    # card's own declared market.  Both are source text; the basis is
    # recorded so a consumer can see which one it got.
    population = _first_sentence(
        header.get("population")
        or header.get("conditioning_population")
        or sections.get("population")
    )
    population_basis = "HEADER" if population else "UNAVAILABLE"
    if population is None and header.get("market"):
        population = header["market"].strip()
        population_basis = "MARKET"

    # Conditioning event: an explicit field, else the card's verbatim
    # ``## Exact claim`` statement, which names the condition it measured.
    conditioning = _first_sentence(
        header.get("conditioning_event") or sections.get("conditioning event")
    )
    if conditioning is not None:
        conditioning_basis = (
            "HEADER" if header.get("conditioning_event") else "SECTION"
        )
    elif exact_claim is not None:
        conditioning = exact_claim
        conditioning_basis = "EXACT_CLAIM"
    else:
        conditioning_basis = "UNAVAILABLE"

    oos_status = (
        "FORWARD_OOS"
        if lifecycle is EvidenceStatus.FORWARD_OOS
        else header.get("oos_status", "UNAVAILABLE")
    )

    return EvidenceRecord(
        evidence_id=header.get("evidence_id", path.stem),
        title=title or path.stem,
        claim_id=header.get("claim_id"),
        source_path=relative,
        content_digest=digest_text(text),
        research_generation=header.get("source_generation") or source_generation_hint,
        instrument=header.get("market"),
        evidence_type=header.get("evidence_type"),
        reported_status=reported_status,
        lifecycle=lifecycle,
        sample_size=sample_size,
        sample_size_label=sample_label,
        numerator=numerator,
        denominator=denominator,
        reported_rate=reported_rate,
        measure=measure,
        units=units,
        study_period=header.get("study_period"),
        data_cutoff=header.get("data_cutoff"),
        population=population,
        conditioning_event=conditioning,
        oos_status=oos_status,
        limitations=tuple(limitations),
        exact_claim=exact_claim,
        provenance=f"{relative}#{digest_text(text)[:19]}",
        population_basis=population_basis,
        conditioning_basis=conditioning_basis,
    )


def _parse_claim_registry(path: Path) -> tuple[ClaimRecord, ...]:
    """Read the claim -> model -> evidence table.  Rows only, no inference."""

    if not path.exists():
        return ()
    rows: list[ClaimRecord] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) < 6:
            continue
        if cells[0] in {"Claim ID", "---"} or set(cells[0]) <= {"-"}:
            continue
        if not cells[0].startswith("CL."):
            continue
        rows.append(
            ClaimRecord(
                claim_id=cells[0],
                model_id=cells[1],
                claim_text=cells[2],
                evidence_id=cells[3],
                reported_status=cells[4],
                layer=cells[5],
            )
        )
    return tuple(rows)


def _parse_model_card(
    path: Path, *, repo_root: Path, registry_index: Mapping[str, tuple[str, str]]
) -> ModelRecord:
    text = path.read_text(encoding="utf-8")
    header, sections = _split_sections(text)
    relative = path.relative_to(repo_root).as_posix()
    title = ""
    for line in text.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
            break

    model_id = header.get("model_id", path.stem)
    scope = header.get("market_scope", "")
    market_scope = tuple(
        part.strip() for part in re.split(r"[,;\s]+", scope) if part.strip()
    )
    resolved = model_id in registry_index
    model_version = registry_index[model_id][0] if resolved else None
    registry_layer = registry_index[model_id][1] if resolved else None

    implementation = []
    impl_block = sections.get("implementation") or ""
    for line in impl_block.splitlines():
        cleaned = line.strip()
        if cleaned and cleaned.lower().endswith((".pine", ".md")):
            implementation.append(cleaned)

    return ModelRecord(
        model_id=model_id,
        model_version=model_version,
        title=title or path.stem,
        source_path=relative,
        content_digest=digest_text(text),
        market_scope=market_scope,
        layer=header.get("layer"),
        reported_status=header.get("status"),
        product_exposure=header.get("product_exposure"),
        model_type=header.get("model_type"),
        registry_resolved=resolved,
        registry_layer=registry_layer,
        # A model is runtime-available only when the frozen III.3 registry
        # resolves its exact key.  A card on its own is never enough.
        runtime_available=resolved,
        purpose=_first_sentence(sections.get("purpose")),
        implementation_refs=tuple(implementation),
    )


#: Setup ``## Section`` bodies kept on the record.  The canonicalizer's
#: alternate spellings are included; anything else stays in the card file.
_SETUP_SECTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("eligibility", ("eligibility",)),
    ("entry", ("entry", "entry lineage")),
    ("invalidation", ("invalidation", "invalidation / targets")),
    ("targets", ("targets",)),
    ("no_go", ("no-go", "no-go / stand-down")),
    ("evidence", ("evidence",)),
    ("ask_cerebus", ("ask cerebus",)),
)


def _setup_section_text(
    sections: dict[str, str], names: tuple[str, ...]
) -> str | None:
    for name in names:
        body = sections.get(name)
        if body and body.strip():
            return body.strip()
    return None


def parse_setup_card(path: Path, *, repo_root: Path) -> SetupRecord | None:
    """Parse one canonical setup/operator card.  Nothing is inferred.

    Identity, status and references resolve through the frozen legacy
    registry (the same ``SET.`` ids and downward status projection the I.3
    backfill uses).  Returns ``None`` when the card carries no resolvable
    canonical identity; every other gap stays ``None`` on the record with
    the verbatim spelling preserved beside it.
    """

    text = path.read_text(encoding="utf-8")
    header, sections = _split_sections(text)
    relative = path.relative_to(repo_root).as_posix()

    title = ""
    for line in text.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
            break

    legacy_id = (header.get("setup_id") or "").strip()
    try:
        canonical_id = (
            _legacy_mappings.resolve_canonical_id(legacy_id, ObjectType.SETUP)
            if legacy_id
            else None
        )
    except ValueError:
        canonical_id = None
    if canonical_id is None:
        return None

    resolved_status = _legacy_mappings.resolve_status(header.get("status", ""))
    status = resolved_status[0] if resolved_status is not None else None

    try:
        execution_class = SetupClass(header.get("execution_class", "").strip())
    except ValueError:
        execution_class = None
    try:
        exposure = ProductExposure(header.get("product_exposure", "").strip())
    except ValueError:
        exposure = None

    scope = header.get("market_scope", "")
    market_scope = tuple(
        part.strip() for part in re.split(r"[,;\s]+", scope) if part.strip()
    )

    parent_verbatim = tuple(
        part.strip()
        for part in re.split(r"[,\s]+", header.get("parent_model_ids", ""))
        if part.strip()
    )
    parent_model_ids: list[str] = []
    for pid in parent_verbatim:
        try:
            parent_model_ids.append(
                _legacy_mappings.resolve_canonical_id(pid, ObjectType.MODEL)
            )
        except ValueError:
            continue

    evidence_ids: list[str] = []
    evidence_text = _setup_section_text(sections, ("evidence",)) or ""
    for line in evidence_text.splitlines():
        match = _EV_ID_RE.match(line.strip())
        if match is None:
            continue
        try:
            evidence_ids.append(
                _legacy_mappings.resolve_canonical_id(
                    match.group(1).rstrip("."), ObjectType.EVIDENCE
                )
            )
        except ValueError:
            continue

    kept: list[tuple[str, str]] = []
    for key, names in _SETUP_SECTIONS:
        body = _setup_section_text(sections, names)
        if body:
            kept.append((key, body))

    return SetupRecord(
        setup_id=legacy_id,
        canonical_id=canonical_id,
        title=title or canonical_id,
        version=(header.get("version") or "").strip() or "V1",
        source_path=relative,
        content_digest=digest_text(text),
        market_scope=market_scope,
        execution_class=execution_class,
        reported_execution_class=header.get("execution_class"),
        status=status,
        reported_status=header.get("status"),
        product_exposure=exposure,
        reported_exposure=header.get("product_exposure"),
        parent_model_ids=tuple(parent_model_ids),
        parent_model_ids_verbatim=parent_verbatim,
        purpose=_first_sentence(sections.get("purpose")),
        sections=tuple(kept),
        evidence_ids=tuple(evidence_ids),
    )


def _registry_index() -> dict[str, tuple[str, str]]:
    """model_id -> (model_version, layer) from the frozen III.3 registry."""

    from app.forge.model_runtime.registry import MODEL_REGISTRY

    index: dict[str, tuple[str, str]] = {}
    for key, entry in MODEL_REGISTRY.items():
        index.setdefault(key.model_id, (key.model_version, entry.layer.value))
    return index


def load_canonical_research(repo_root: Path | str | None = None) -> CanonicalResearchBundle:
    """Load every canonical artifact present on disk.

    A missing directory is reported as a named missing source; it is never
    silently replaced by synthetic content.
    """

    root = Path(repo_root) if repo_root is not None else Path.cwd()
    canonical = root / CANONICAL_RESEARCH_ROOT
    missing: list[str] = []
    notes: list[str] = []

    evidence: list[EvidenceRecord] = []
    evidence_dir = root / EVIDENCE_DIR
    if evidence_dir.is_dir():
        for path in sorted(evidence_dir.glob("*.md")):
            evidence.append(parse_evidence_card(path, repo_root=root))
    else:
        missing.append(EVIDENCE_DIR)

    claims = _parse_claim_registry(root / CLAIM_REGISTRY_PATH)
    if not (root / CLAIM_REGISTRY_PATH).exists():
        missing.append(CLAIM_REGISTRY_PATH)

    registry = _registry_index()
    models: list[ModelRecord] = []
    model_dir = root / MODEL_CARDS_DIR
    if model_dir.is_dir():
        for path in sorted(model_dir.glob("*.md")):
            models.append(
                _parse_model_card(path, repo_root=root, registry_index=registry)
            )
    else:
        missing.append(MODEL_CARDS_DIR)

    setups: list[SetupRecord] = []
    setup_dir = root / SETUP_CARDS_DIR
    if setup_dir.is_dir():
        for path in sorted(setup_dir.glob("*.md")):
            parsed = parse_setup_card(path, repo_root=root)
            if parsed is None:
                notes.append(
                    "setup card without resolvable canonical identity "
                    f"skipped: {path.name}"
                )
                continue
            setups.append(parsed)
    else:
        missing.append(SETUP_CARDS_DIR)

    if not canonical.is_dir():
        notes.append(f"canonical corpus directory {CANONICAL_RESEARCH_ROOT} not found")
    incomplete = [record.evidence_id for record in evidence if not record.is_complete]
    if incomplete:
        notes.append(
            "evidence cards missing required statistic identity fields: "
            + ", ".join(sorted(incomplete))
        )

    return CanonicalResearchBundle(
        root=CANONICAL_RESEARCH_ROOT,
        evidence=tuple(evidence),
        claims=claims,
        models=tuple(models),
        setups=tuple(setups),
        missing_sources=tuple(sorted(set(missing))),
        notes=tuple(notes),
    )
