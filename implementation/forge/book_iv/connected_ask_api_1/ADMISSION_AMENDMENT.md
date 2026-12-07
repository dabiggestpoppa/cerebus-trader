# BA-51 — Connected Ask CEREBUS Admission Amendment

Status: **ADOPTED for BA-51.** This is an admission amendment, not a
relaxation of any frozen contract.

## 1. The original IV.6 requirement

`implementation/forge/book_iv/bloc_iv_6/PLAN.md` §4.3, "Harness constraints",
first clause:

> **No production route.** Evaluation is a test/py-level composition, not a
> `/ask` endpoint. `app/forge/service/routes.py` is untouched.

`RATIFICATION.md` §4 repeats it as a bloc attestation:

> `app/forge/service/routes.py` and `app/forge/policy.py` are unchanged and are
> both pinned; no route was added (`test_x010`).

Both statements are scoped to **Bloc IV.6**, whose declared scope is
"Planning only. No implementation, no route, no migration." (PLAN.md:8). They
constrain what the *evaluation bloc* may deliver: IV.6 must not smuggle an
application surface into the harness, and the frozen FORGE router must not be
rewritten as part of evaluation work.

## 2. Interpretation

The requirement is a **build-stage scoping rule for IV.6**, not a continuing
architectural prohibition on ever exposing Ask CEREBUS over HTTP. Evidence:

1. It is stated under "Harness constraints" — constraints on the evaluation
   harness, alongside "no new dependency", "no clock drift" and "no randomness".
2. Its stated purpose is to keep evaluation a test-level composition rather
   than a route, not to declare the capability permanently unexposable.
3. The pinned artifacts are `routes.py` and `policy.py` — the *FORGE router*
   and the *policy port*. The requirement protects those bytes, not the
   absence of every future application surface.
4. Books I–III already describe an intelligence API surface, and Book V exists
   precisely to present answer DTOs to a consumer. A governance rule that
   forbade any consumer from ever reaching the ratified chain would contradict
   the ratified Book V presentation contract.

Accordingly, BA-51 admits one connected endpoint under the amendment below.

## 3. Amendment (narrow and explicit)

**A-51.1 — Surface.** Exactly one new route pair is admitted:

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/forge/v1/ask` | One authenticated governed question |
| `GET` | `/forge/v1/ask/readiness` | Dependency readiness for that endpoint |

**A-51.2 — Location.** The routes live in a new module,
`app/forge/service/ask_routes.py`, mounted by its own factory. The frozen
`app/forge/service/routes.py` remains **byte-identical** and its pin
(`e83fa101f97b7f99a1ee9894d27f4672f0efbfda`) is unchanged. This is not a
circumvention: the IV.6 constraint explicitly attaches to that file and that
bloc's delivery, and the connected surface is documented here as a Book IV
admission rather than hidden outside the governance record.

**A-51.3 — No new architecture.** The endpoint composes the existing services
in their ratified order: authentication (`ForgeAuthenticationService`),
`AuthorizationContext`, `interpret`, `AskCerebusRetrievalService`,
`ContextPackager`, `GatewayService`, IV.5 `validate_answer`, Book V
`PresentationAdapter`. No retrieval, packaging, routing, validation or
presentation logic is re-implemented at the HTTP boundary.

**A-51.4 — Security and entitlement preserved.**

- Authentication is mandatory; there is no anonymous path. Failures are
  uniform (`AUTHENTICATION_REQUIRED`) and reveal nothing.
- Authorization is an exact-atom capability check
  (`corpus.read.member`) on a trusted `AuthorizationContext` derived from
  authenticated identity roles. No wildcard, no prefix, no admin bypass.
- Retrieval remains policy-first over a published generation; exposure rules
  inside the package are unchanged.
- IV.5 and Book V are called unchanged and their outputs are not post-edited.
- No prompt, credential, provider body, reasoning trace or exception text is
  returned. Responses are `no-store` with a correlation id.

**A-51.5 — Inference is injected.** The default composition injects a
deterministic offline provider. No live provider is activated by the endpoint,
and no network client is constructed by it. A live provider must be supplied
by an explicitly authorized operator composition.

**A-51.6 — Reversibility.** Removing `_attach_ask_router()` from `app/main.py`
removes the entire surface. Nothing else in the application reads it.

## 4. The route-set guards, amended exactly as far as this admission

Five historical guards assert the complete FORGE route set:

- `tests/test_forge_identity.py::TestAuthenticationContract::test_no_new_public_route`
- `tests/test_forge_persistence.py::TestSecurity::test_no_public_data_routes`
- `tests/test_forge_policy.py::TestScopeGuards::test_no_new_public_route`
- `tests/test_forge_qa.py::test_o2_no_public_qa_route_is_added`
- `tests/test_forge_retrieval.py::TestBoundaryIntegrity::test_no_route_is_added`

Each asserted exact set equality, so each one failed as soon as the endpoint
was mounted. They are amended by **adding the two admitted paths to the
expected set**, with the citation above. The assertions remain **exact
equality**: any further route still fails all five. Nothing about the
forbidden markers (administrative, session, corpus, object, SQL, answer, qa,
query paths) was removed.

The O2 guard additionally scanned every `app/forge/service/*.py` source for the
literal route strings `"/answer"`, `"/ask"`, `"/qa"`, `"/query"`. That scan is
preserved for every module; the single exception is `ask_routes.py`, where the
check is inverted to require the two admitted literals and still forbid the
other three. `routes.py` is scanned exactly as before and remains free of any
`/ask` literal.

## 5. What this amendment does not do

- It does not modify IV.6 evaluation semantics, its fixtures, its pins or its
  receipts.
- It does not add a route to `routes.py`, change `policy.py`, add a migration,
  or weaken any frozen hash.
- It does not authorize a public deployment, a live provider, or any
  unsupervised inference.
