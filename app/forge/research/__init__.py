"""Governed ingestion of the local canonical research corpus (BA-54).

This package reads the *actual* canonical artifacts that are present in this
repository (``corpus/canonical``) and turns them into typed, source-backed
records.  It creates no new evidence authority: the records reuse the Book I
``EvidenceStatus`` / ``ProductExposure`` vocabulary and the Book IV evidence
contract, and every record keeps the identity of the file it came from
(repository-relative path plus content digest).

Two rules are enforced structurally:

* a field that the source does not state is ``None`` — never a default, never
  an inference;
* a statistic is served only with its full identity (population, sample size,
  conditioning event, target definition, measure).  A bare percentage cannot
  be represented.

Nothing here opens a socket, reads a wall clock or writes to the corpus.  The
only inputs are files on disk under ``corpus/canonical``.
"""

from __future__ import annotations

from .canonical_research import (
    CANONICAL_RESEARCH_ROOT,
    CanonicalResearchBundle,
    EvidenceRecord,
    ModelRecord,
    ClaimRecord,
    load_canonical_research,
    parse_evidence_card,
)
from .statistic_registry import (
    EV_GATE_09,
    STATISTIC_REGISTRY_STATUS,
    StatisticEntry,
    StatisticIdentity,
    StatisticRegistry,
    build_statistic_registry,
)

__all__ = [
    "CANONICAL_RESEARCH_ROOT",
    "CanonicalResearchBundle",
    "ClaimRecord",
    "EvidenceRecord",
    "ModelRecord",
    "load_canonical_research",
    "parse_evidence_card",
    "EV_GATE_09",
    "STATISTIC_REGISTRY_STATUS",
    "StatisticEntry",
    "StatisticIdentity",
    "StatisticRegistry",
    "build_statistic_registry",
]
