# Cross-validation: technical review

| | |
|---|---|
| Also called | Cross-verification (the code and the other documents use this name); the **Cross-checks** tab on screen |
| Requirements | FRD F-18 (fact alignment), F-19 (cross-checks); test plan TC-20 to TC-23; criteria C4 and C5 |
| Code | [engine/facts.py](../engine/facts.py), [engine/crosschecks.py](../engine/crosschecks.py), [engine/xv_cards/](../engine/xv_cards/), [engine/xv.py](../engine/xv.py), [engine/txn_labels.py](../engine/txn_labels.py), [engine/review_items.py](../engine/review_items.py) |
| Configuration | [config/crosschecks.yaml](../config/crosschecks.yaml), [config/tolerances.yaml](../config/tolerances.yaml), [config/alignment.yaml](../config/alignment.yaml) |
| Related | [cross-verification-logic.md](cross-verification-logic.md) (per-rule logic with worked examples), [cross-verification-logic-v2.md](cross-verification-logic-v2.md) (one-page rule table) |
| As at | 18 November 2026 (branch `dev`, commit `51fbf41`) |

Part A describes how the layer is built today. Part B reviews it and lists what could be better, ranked, each item with its evidence and a suggested fix. Where this document and [cross-verification-logic.md](cross-verification-logic.md) disagree, this one reflects the current code (see B.18).

## How this review was done

- Read the layer end to end: entry point, fact alignment, transaction labelling, evaluators, cards, persistence, board, decisions, escalations, configuration loading and publish validation, and the database and threading setup.
- Ran the cross-check test suite: 12 files, **224 tests, all passing** in 67 s.
- Timed fact alignment and rule evaluation on the 7 cases in the local data root, through a read-only connection: 20–125 ms per case (A.10).
- Reproduced B.1 with a temporary test, deleted afterwards.

Each finding in Part B is marked:
- **Reproduced**: shown by running code.
- **Verified in code**: traced in the source, not run.
- **Known**: already recorded in [cross-verification-logic.md](cross-verification-logic.md) §15 or the backlog.
- **Observation**: a judgement about design or maintainability.

---

## Part A: How it is built

### A.1 Shape of the layer

Three layers, each a plain Python module over SQLite:

1. **Fact alignment** (`facts.compute`): reads the case's documents and the RM's sourcing message and builds one typed `CaseFacts` object (Pydantic) in which values from different documents are comparable.
2. **Rule evaluation** (`crosschecks.evaluate`): runs each enabled rule from the published configuration against `CaseFacts` and returns `Finding` objects (pass, fail, incomplete, not applicable). A card builder then adds presentation data to each.
3. **Persistence and the board** (`crosschecks.run`, `xv.view`, `xv.decide`): replaces the case's findings, raises and withdraws review items, and serves the board and the decisions on it.

```mermaid
flowchart LR
  D["Documents read<br/>(values, corrections,<br/>review status)"] --> A
  M["Case record<br/>(RM's sourcing message)"] --> A
  L["Transaction labels<br/>rules → model → person"] --> A
  A["facts.compute()<br/>CaseFacts"] --> E["crosschecks.evaluate()<br/>one evaluator per rule"]
  R["Published config<br/>crosschecks + tolerances<br/>+ alignment"] --> E
  E --> K["xv_cards.enrich()<br/>cards"]
  K --> W["crosschecks.run()<br/>replace findings,<br/>raise / withdraw review items"]
  W --> B["Board: xv.view()<br/>accept / dismiss / escalate"]
  W --> Q["Query list"]
  W --> S["Stage progress"]
  W --> C["Draft CAM, PD note"]
```

| Module | Lines | Role |
|---|---|---|
| [engine/facts.py](../engine/facts.py) | ~1,100 | Fact alignment, transaction inputs, cleansing, obligations |
| [engine/crosschecks.py](../engine/crosschecks.py) | 1,380 | `Context`, all 30 evaluators, shared helpers, `evaluate`, `run` |
| [engine/xv_cards/](../engine/xv_cards/) | ~2,000 in 6 files | Card builders by family, registered by decorator |
| [engine/xv.py](../engine/xv.py) | 339 | References, run records, board view, decisions, query additions |
| [engine/review_items.py](../engine/review_items.py) | — | Raising, reopening and escalating review items |

### A.2 Runtime model

- **Process and threads.** One `uvicorn` process serves the API. Request handlers are synchronous FastAPI endpoints, run on its thread pool. Background jobs (document processing) run on a separate daemon thread, `creditiq-jobs` ([engine/jobs.py](../engine/jobs.py)).
- **Database.** SQLite in WAL mode. Each request and the job loop open their own connection (`isolation_level=None`, `busy_timeout` 10 s, foreign keys on; [engine/db.py:678](../engine/db.py#L678)). Writes use `transaction()`, which is `BEGIN IMMEDIATE … COMMIT`, rolled back on any exception ([db.py:695](../engine/db.py#L695)).
- **Configuration.** Read through [engine/configstore/reader.py](../engine/configstore/reader.py). Each call reads `published.json` to find the current version, then loads that version's section from an `lru_cache` (32 entries) and validates it with Pydantic.

### A.3 When it runs

Everything starts at `refresh_case` ([engine/pipeline.py:586](../engine/pipeline.py#L586)), which runs these steps, each in its own transaction:

1. `parties.refresh`
2. `bank_txns.refresh`, plus `bank_txns.run_model_pass` **only when a model client is passed**, which happens only on the document-processing job paths
3. `crosschecks.run`
4. `queries.refresh`
5. `_update_stage`

`refresh_case` is called:

- after a document is processed (on the job thread, with a model client);
- after every review decision ([engine/review.py:253](../engine/review.py#L253), after the decision's own transaction has committed), every statement-line edit, and several API actions such as case creation and header edits (on request threads, without a model client);
- for **every case** when a configuration is published, from the command line or the Administration screen, through `refresh_all_cases` ([pipeline.py:571](../engine/pipeline.py#L571)). That loop catches each case's exception and reports it, and passes **no** model client.

If the published configuration predates the cross-check sections, `NoPublishedConfig` is caught and the checks wait for the next publish.

Every run is a full recompute. Only references, escalations and review decisions carry over between runs (A.7).

### A.4 Layer 1: fact alignment

[engine/facts.py:1083](../engine/facts.py#L1083):

```python
def compute(conn, root, case) -> CaseFacts:
    b = _build(conn, root, case)                      # documents in (created_at, id) order
    txns, coverage = _transactions(b)
    accounts, declared = _accounts(b, txns)
    finals = label_statement(conn, root, case.id, _inputs(b, txns, accounts))
    credits, by_month = _cleanse(b, txns, finals, accounts)
    years = _financial_years(b)
    tax_years = _tax_years(b)
    return CaseFacts(identities=..., persons=..., turnover=..., credits=..., obligations=...,
                     accounts=..., facilities=..., declaration=..., months=..., balances=..., ...)
```

The result is served at `GET /api/cases/{id}/facts`, so anything a check compared can be inspected.

| Fact | How it is built |
|---|---|
| **Field values** | Only classified documents are read (`accepted`, `in_review`, `extracted`, `classified`). A person's correction overrides the extracted value (the *effective* value). A value typed or corrected by a person is flagged `manual`; a value still in review is flagged `pending`. Each value keeps its field ids and evidence (document and page). |
| **Identities** | PAN, GSTIN, CIN and legal name per document. A director KYC's PAN is a person's PAN and is never treated as the company's. Characters 3–12 of a GSTIN are the holder's PAN, so each GSTIN also counts as a statement of the company PAN. The RM's confirmed identifiers are a source too. |
| **People** | Memorandum (subscribers and directors), bureau report (related parties), every director KYC, and the RM's `promoters` field. Each person carries the DIN, PAN and designation printed there. |
| **Periods** | The financial year starts in April. A bank month counts as covered only when **every** account's statement covers it. GSTR-3B returns are placed by the months they cover; a quarterly return is one figure for its three months and is never split. |
| **Transaction labels** | `label_statement` → `txn_labels.label_case` gives each statement row a final label from three layers: configured rules, then the model's recorded answer (from `txn_model_labels`, **for the current config version only**), then a person's override (`txn_class_overrides`). The Banking view uses the same function. |
| **Cleansed credits** | A credit is removed when its final label is in `bank_credit_exclusions` ([config/alignment.yaml](../config/alignment.yaml)): `own_transfer_in`, `loan_disbursal`, `reversal_refund`, `failed_debit_reversal`. Each removal is kept with its transaction. A credit with no settled label is **counted** in net credits and tallied as `unsettled`. |
| **Inferred obligations** | Debits labelled `loan_emi`, grouped by lender and account. A group is an instalment when it has debits in at least 3 months and at least 3 amounts within 5% of the median. |
| **Account set** | Accounts are collected from statements, the declaration's accounts table, the RM's "existing banking" note and account numbers in transfer narrations. Each is keyed by bank plus last four digits; two entries merge when the last four match and the bank names are the same entity. |
| **Facilities** | Each facility as the declaration, each sanction letter and the bureau report record it. A declaration of **nil** facilities counts as a statement. |
| **Name matching** | `normalise_name` lowercases, strips honorifics and punctuation, and puts company suffixes in one form. `similarity` is the better of the `difflib` character ratio and the word-sorted ratio. Lender names first lose noise words. `same_lender` also treats two lenders as one when their first significant word (at least 4 characters) is the same. |

### A.5 Layer 2: rule evaluation

#### Rules as configuration

Each rule is an entry in [config/crosschecks.yaml](../config/crosschecks.yaml):

```yaml
  - id: TO-02
    title: GST outward supplies against cleansed bank credits
    area: turnover
    variable: turnover_gst_vs_bank
    sources: [gstr_3b, bank_statement]
    comparison: tolerance
    tolerance: turnover_variance
    severity: moderate
    blocking: false
    explanation: "{period}: {left_label} {left} against {right_label} {right}, ..."
    query: "Please explain the difference between GST outward supplies ({left}) and ..."
    pd_question: "{explanation} Are sales received in accounts not shown to us, or in cash?"
```

**Who can change what:**
- All fields can be changed by editing the YAML and publishing from the command line.
- The Administration screen can change only `enabled`, `severity` and `blocking` for each rule ([engine/admin_config.py:264](../engine/admin_config.py#L264)).

**Publish validation** ([engine/configstore/schema.py:905-934](../engine/configstore/schema.py#L905-L934)) checks that:
- `variable` is one of the known values (a `Literal` type);
- `tolerance` names a key that exists in tolerances;
- a `tolerance` comparison names a tolerance;
- every source is a known document type;
- rule ids are unique, and each rule has a `finding_title`.

It does **not** check the message templates (see B.9).

Today 30 rules are defined and **24 are enabled**. BR-01 to BR-04 and FS-01, FS-02 carry `enabled: false`.

#### Dispatch

`Context` ([crosschecks.py:96](../engine/crosschecks.py#L96)) is built once per run, and it does I/O. It reads tolerances, alignment, the published version, the enabled rules and the document types from the config store, and works out the checklist items that apply to the case (`completeness.applicable_items`). It holds those, the facts and the case's fixed `as_of` date.

The rule's `variable` selects an evaluator ([crosschecks.py:1288](../engine/crosschecks.py#L1288)); one function serves several rules:

```python
EVALUATORS = {
    "entity_pan": _identity, "gstin": _identity, "legal_name": _identity, "cin": _identity,
    "promoter_set": _promoter_set, "director_identifiers": _director_identifiers, ...
    **{v: _turnover for v in TURNOVER_PAIRS},
    "turnover_itr_vs_audited": _itr_turnover, ...
    "turnover_gst_vs_bank_window": _turnover_window,
    "declared_accounts_with_statements": _declared_accounts,
    "facilities_reconcile": _facilities_reconcile,
    "emis_to_declared_lenders": _emis_declared,
    "borrowings_serviced": _borrowings_serviced,
}

def evaluate(root, case, facts):
    ctx = Context(root, case, facts)
    out = []
    for rule in ctx.rules:                     # enabled rules only
        evaluator = EVALUATORS.get(rule.variable)
        if evaluator is not None:
            found = evaluator(ctx, rule)       # not wrapped: an exception ends the run (B.5)
            for f in found:
                xv_cards.enrich(ctx, rule, f)  # wrapped: a failing card falls back
            out.extend(found)
    return out
```

#### Shared machinery

Every evaluator ends in one of two helpers:

- **`_finding`** ([crosschecks.py:144](../engine/crosschecks.py#L144)):
  - Applies the **review gate** (F-17.2): if any side relies on a value still in review, a pass or fail becomes **incomplete**, with "Waiting for review of …".
  - Fills the `explanation` and `query` templates with `str.format_map`. A placeholder that is not supplied becomes an empty string (`_Fmt.__missing__`).
  - Gives the finding a **stable id**, `stable_id("FND", case, rule, scope)` (the first 12 hex characters of a SHA-1), so the same check on the same case keeps its id across runs, whatever the values.
  - Records the `config_version`.
- **`_absent`** ([crosschecks.py:187](../engine/crosschecks.py#L187)): when there are fewer than two sources, it asks the checklist. If the checklist expects a missing source document, the check is **incomplete** and names it; otherwise it is **not applicable**. A shortage of sources never produces a pass or a fail.

Each side of a finding is a `FindingSide`: label, value, up to a few evidence pages, `relies_on_manual`, `awaiting_review`, `differs`, field ids and source types.

A rule's **scope** splits it into several findings: TO-01 to TO-04 give one per financial year, TO-05 one per window of months.

#### Two evaluators in detail

**Identity** (`_identity`, [crosschecks.py:268](../engine/crosschecks.py#L268)), used by ID-01, ID-02, ID-03 and ID-05:

1. Collect values from the rule's sources and the case record.
2. Group them (`_groups`): each value joins the first group whose **first** member it matches. Identifiers must be equal. Legal names match by similarity, or when one normalised name is a leading part of the other (at least 8 characters and 2 words), so a bank's shortened account name still matches.
3. One group means **pass**. Several groups mean **fail**. If one group is clearly the largest, every other group is marked `differs`; otherwise all groups are. The sentence names a reference group first: the clear majority, or else the group holding the source the rule lists first ([crosschecks.py:390](../engine/crosschecks.py#L390)).
4. Fewer than two distinct statements goes to `_absent`.

**Turnover** (`_turnover` and `_compare_year`, [crosschecks.py:758](../engine/crosschecks.py#L758)), used by TO-01 to TO-04:

1. Each rule compares a pair of figures fixed in code by `TURNOVER_PAIRS`, such as (`financials`, `gst`).
2. For each financial year that has both figures: if either covers fewer than 12 months the year is **incomplete**, with the missing months named. Otherwise `variance = |a − b| / max(a, b)` is compared with the tolerance.
3. If only one figure exists for a year, that year is incomplete. If neither exists anywhere, the check goes to `_absent`.
4. TO-04 falls back to a full year of GST when there is no audited figure, and is not applicable when nothing was declared.

#### Tolerances

[config/tolerances.yaml](../config/tolerances.yaml). All are provisional until RBL supplies its own.

| Key | Value | Used by |
|---|---|---|
| `turnover_variance` | 1% | TO-01, TO-02, TO-03, TO-05, TX-03, TX-04, TX-05 |
| `declared_turnover_variance` | 2% | TO-04 |
| `name_match` | 0.90 | every name, lender and bank comparison |
| `emi_amount_match` / `emi_min_occurrences` | 5% / 3 months | inferring instalments (OB-02, OB-03) |
| `turnover_window_min_months` | 3 | TO-05 |
| `itr_due_days` | 214 | TX-01 |
| `profit_variance` | 10% | TX-02 |
| `facility_amount_match` | 5% | OB-01 |
| `comparatives_variance`, `balance_variance` | 1% | FS-01, FS-02 (switched off) |

#### The 24 enabled rules

| Area (test plan) | Rules | Serious | Moderate | Mild |
|---|---|---|---|---|
| Identity consistency (TC-20) | ID-01 PAN, ID-02 GSTIN, ID-03 legal name, ID-04 promoter set, ID-05 CIN, ID-06 director DIN/PAN, ID-07 CIN particulars, ID-08 memorandum directors, ID-09 names part by part | 4 | 2 | 3 |
| Turnover (TC-21) | TO-01 audited vs GST, TO-02 GST vs bank, TO-03 audited vs bank, TO-04 declared vs audited, TO-05 GST vs bank over shared months, TX-01 returns on file, TX-02 profit, TX-03/04/05 tax-return turnover vs audited / GST / bank | – | 8 | 2 |
| Bank accounts (TC-22) | BA-01 declared accounts have statements, BA-02 accounts on file are declared | – | 2 | – |
| Existing obligations (TC-23) | OB-01 facilities reconcile, OB-02 EMIs go to declared lenders, OB-03 borrowings in the books are serviced | 2 | 1 | – |

Four rules **block submission** when they fail and are not yet decided: ID-01, ID-02, ID-04, ID-05. Per-rule logic and worked examples are in [cross-verification-logic.md](cross-verification-logic.md), sections 9–12.

### A.6 Cards

[engine/xv_cards/__init__.py:61](../engine/xv_cards/__init__.py#L61). A builder registered for the rule's variable (`@builds(...)`) lays out the card. There is one module per family: [identity](../engine/xv_cards/identity.py), [numbers](../engine/xv_cards/numbers.py), [accounts](../engine/xv_cards/accounts.py), [obligations](../engine/xv_cards/obligations.py), [authority](../engine/xv_cards/authority.py). A card holds:

- 2 to 4 **source columns**, each with provenance, headline value, coverage, the rows behind it and their pages;
- **gaps** per leg against the tolerance, using the rule's own variance so a leg is breached exactly when the rule failed;
- up to three **highlights** for the area's overview card;
- the rupee **amount** used for ranking;
- the **request** that would complete an incomplete check.

A card never changes the outcome, explanation or sides. If a builder raises an error, the error is logged and the card falls back to plain columns built from the sides; tests set `STRICT = True` so errors raise instead.

### A.7 Persisting a run

`crosschecks.run` ([crosschecks.py:1338](../engine/crosschecks.py#L1338)) first computes the facts and evaluates every rule **outside** any transaction. Then, in one `BEGIN IMMEDIATE` transaction:

1. **`xv.assign_refs`**: gives each failure the reference `XV-<case>-NN` the first time it fails (table `finding_refs`, keyed by rule and scope). The reference is kept on every later run.
2. **`xv.record_run`**: numbers the run `XR-<case>-NNN` (table `crosscheck_runs`, one row per case, overwritten each run) with how many rules ran and how many document types were compared.
3. Deletes the case's rows in **`findings`** and inserts the new set. Sides, detail, missing and card are stored as JSON text columns.
4. For each failure, calls `raise_item` ([engine/review_items.py:18](../engine/review_items.py#L18)): an `INSERT … ON CONFLICT(case_id, kind, ref) DO NOTHING` on `review_items`, with the ref `finding:<id>`. An existing item, **open or decided, is left exactly as it is**, summary included. A new item carries any unresolved escalation from `finding_escalations`.
5. Deletes **open** finding items whose finding no longer fails. **Decided** items stay as the record.

### A.8 The board, decisions and what follows

**Board** (`xv.view`, [engine/xv.py:161](../engine/xv.py#L161); `GET /api/cases/{id}/cross-verification`):
- Only findings of enabled rules are shown, grouped by area in configuration order.
- Failures are ranked by `rank_key`: severity, then rupee gap, then rule order. Then come incomplete, passed and not-applicable checks.
- Each area gets severity counts, a status, its top finding and three highlights.
- The board is `blocked` while any undecided failure has `blocking`.
- The screen ([src/components/case/CrossVerification.tsx](../src/components/case/CrossVerification.tsx)) counts and ranks nothing itself.

**Decisions** (`xv.decide`, [xv.py:246](../engine/xv.py#L246); `POST …/findings/{id}/decision`):
- A comment of at least 3 characters is required. Only a failure can be decided, and only once.
- **Accept** closes the review item as `confirm`; **dismiss** closes it as `waive`. Both go through `review.decide`, which commits the decision and then calls `refresh_case`.
- **Escalate** re-reads the review item under a write lock and writes `{by, at, comment}` into the item's `detail` JSON. It also upserts the same escalation into `finding_escalations` (`keep_escalation`) and logs `finding.escalated`. An escalated item keeps blocking until a holder of `finding.escalation` (the Credit Manager) accepts or dismisses it.
- The finding itself is never changed by a decision. A decision is tied to the finding id, that is to the **rule and scope**, not to the values compared.

**Query list**:
- A failed rule with a `query` adds a clarification to the pre-login query list, unless it was dismissed.
- For an incomplete check, `xv.add_query` adds "Please provide …"; adding it twice changes nothing.

**Stage progress** ([engine/progress.py](../engine/progress.py)): the stage is `needs_attention` while any failure is undecided, and `done` otherwise.

**Downstream**: blocking findings appear on the Completeness summary; the draft CAM lists failed findings except dismissed ones; the PD note asks each failed rule's `pd_question`.

### A.9 Data model and API

| Table | Purpose |
|---|---|
| `findings` | The latest run's findings per case; replaced every run; indexed on `case_id` |
| `finding_refs` | `XV-` reference per (case, rule, scope), never reused |
| `crosscheck_runs` | The latest run per case (one row, overwritten) |
| `review_items` (kind `finding`) | Decision record; unique on (case, kind, ref); escalation in `detail` JSON |
| `finding_escalations` | Escalation per (case, rule, scope), kept across withdrawn items |
| `query_additions` | Requests put on the query list from incomplete checks |
| `txn_model_labels` | The model's answer per (case, narration cluster, direction), stamped with a config version |
| `txn_class_overrides` | A person's label decisions |

| Endpoint | What it returns or does |
|---|---|
| `GET /api/cases/{id}/facts` | The aligned `CaseFacts` |
| `GET /api/cases/{id}/findings` | The raw findings |
| `GET /api/cases/{id}/cross-verification` | The board view |
| `POST /api/cases/{id}/cross-verification/findings/{fid}/decision` | Accept, dismiss or escalate |
| `POST /api/cases/{id}/cross-verification/findings/{fid}/query` | Put an incomplete check's request on the query list |

### A.10 Performance (measured)

Read-only timing of `facts.compute` and `crosschecks.evaluate` on the 7 cases in the local data root, on 18 November 2026:

| Documents | Findings | `facts.compute` | `evaluate` (incl. cards) |
|---|---|---|---|
| 79 | 24 | 123 ms | 8 ms |
| 33–37 | 24–27 | 21–37 ms | 2–5 ms |

Fact alignment dominates, and rule evaluation is negligible. A refresh also reads the documents a second time in `bank_txns.refresh` (`facts.statement_inputs` repeats `_build` and `_transactions`), so a refresh does roughly twice the alignment work shown.

### A.11 Tests

12 files, **224 tests, all passing** (67 s):

| File | Tests |
|---|---|
| `test_crosschecks.py` | 17 |
| `test_crosschecks_areas.py` | 30 |
| `test_crosschecks_facilities.py` | 15 |
| `test_crosschecks_names.py` | 12 |
| `test_crosschecks_switch.py` | 7 |
| `test_crosschecks_tax_turnover.py` | 10 |
| `test_facts.py` | 11 |
| `test_xv.py` | 28 |
| `test_xv_cards_identity.py` | 36 |
| `test_xv_cards_numbers.py` | 16 |
| `test_xv_cards_others.py` | 17 |
| `test_xv_highlights.py` | 3 |

They are integration tests: [tests/triangulation.py](../tests/triangulation.py) writes document and field rows into a temporary SQLite store with a published configuration, then the test refreshes the case and reads findings through the API or the engine. Switched-off rules are covered through the `all_rules_enabled` fixture. Screen tests: [e2e/cross-verification-board.spec.ts](../e2e/cross-verification-board.spec.ts), [e2e/cross-verification.spec.ts](../e2e/cross-verification.spec.ts).

### A.12 What is done well

- **Determinism by construction.** Fixed document order (`ORDER BY created_at, id`), content-hashed ids, the case's `as_of` date in place of the clock, and recorded model answers.
- **Absence is never a verdict.** `_absent` and the review gate make "could not check" a first-class outcome that names what is missing.
- **Rules are data, logic is code, and the boundary is validated at publish** (unknown variables, tolerance keys and sources are refused).
- **Presentation cannot change a verdict.** Cards run after the outcome and fail safe.
- **Evidence is carried end to end.** Every side keeps field ids and pages, and manual or pending values are flagged.
- **Strong scenario tests.** The suite covers each test-plan row, switching rules off and on, tolerance changes and the board's arithmetic.

---

## Part B: Review and room for improvement

| # | Item | Priority | Status |
|---|---|---|---|
| B.1 | Publishing a configuration drops the model's transaction labels | High | **Reproduced** |
| B.2 | Unsettled credits count as business turnover, without a word on the card | High | Verified in code (also seen in B.1's reproduction) |
| B.3 | A decision outlives a change in the evidence it was made on | High | Verified in code |
| B.4 | Concurrent refreshes of one case can write stale findings | Medium | Verified in code |
| B.5 | One failing evaluator stops every check on the case | Medium | Verified in code |
| B.6 | Lenders sharing a first word are merged | Medium | Known |
| B.7 | Whole-year turnover checks rarely complete on a typical file | Medium | Known |
| B.8 | Detection rate and accuracy (C4, C5) are not yet measured | Medium | Known |
| B.9 | Message templates are not validated at publish | Low | Verified in code |
| B.10 | Some rule fields look as if they govern the check but do not | Low | Verified in code |
| B.11 | Fallback values in code are out of step with configuration | Low | Verified in code |
| B.12 | Configuration is read piecemeal within one run | Low | Verified in code |
| B.13 | An escalation is stored in two places | Low | Verified in code |
| B.14 | Matching precision: grouping order, the name-prefix rule, transliteration | Low | Verified in code / Observation |
| B.15 | Repeated work per refresh | Low | Measured |
| B.16 | Code structure and typing | Low | Observation |
| B.17 | Gaps in the tests | Medium | Observation |
| B.18 | The main logic document is out of date | Low | Verified in code |

### B.1 Publishing a configuration drops the model's transaction labels (High, reproduced)

**What happens:**
- The model's labels are stored in `txn_model_labels` stamped with the config version they were given under, and `load_state` reads back **only those for the current version** ([engine/txn_labels.py:38](../engine/txn_labels.py#L38)). That part is deliberate: `test_a_new_configuration_version_asks_again` asserts it, so the model is asked again under the new categories.
- The gap: a publish re-runs every case through `refresh_all_cases` with **no model client** ([pipeline.py:579](../engine/pipeline.py#L579)). The model is not asked again until a document is next processed for that case, and nothing says the bank figures are now missing labels.

**Reproduction.** A temporary test used the fixtures of `tests/test_bank_txns_model.py`:
1. The model files a ₹3,10,000 credit as `loan_disbursal`.
2. An **unrelated** tolerance (`profit_variance`) is changed and published.
3. `refresh_all_cases` runs, as the CLI and the Administration screen do.

| | Net business credits | Excluded |
|---|---|---|
| Before the publish | ₹7,200 | ₹3,10,000 |
| After the publish | ₹3,17,200 | ₹0 |

**Effect:** any publish, even a severity change on the Administration screen, can move TO-02, TO-03, TO-05 and TX-05 (credits), and OB-02 and OB-03 (debits filed as `loan_emi`). This breaks F-19.6 ("changing one tolerance changes exactly its findings"). `test_changing_one_tolerance_changes_exactly_its_findings` cannot catch it, because its case has no model labels.

**Suggested fix:**
1. Key a recorded answer to what it depends on (the transaction-classification section and the model settings), not to the whole configuration version. Answers then survive a publish that does not touch classification.
2. When classification did change, have the publish re-run queue a model pass for each affected case, and until it completes, make the bank-based checks **incomplete** ("bank figures wait for transaction labels") rather than computing on partial labels.
3. Turn the reproduction above into a permanent test.

### B.2 Unsettled credits count as business turnover, without a word on the card (High)

**What happens:** in `_cleanse` ([engine/facts.py:832-836](../engine/facts.py#L832-L836)), a credit with no settled label is tallied in `acct.unsettled` and then **added to `acct.net`**. Neither `crosschecks.py` nor any card builder reads `unsettled`. B.1's reproduction shows the result: the ₹3,10,000 credit, now unlabelled, counts as business inflow.

**Effect:** a turnover check against bank credits can pass or fail on credits nobody has classified, and the card does not say the figure is provisional. The review gate (F-17.2) waits for unreviewed *field values*, but not for unsettled *transactions*.

**Suggested fix:**
- Show the unsettled amount and count on the bank column of the TO-02, TO-03, TO-05 and TX-05 cards.
- Above a configured share of the period's credits (a new tolerance, for example `unsettled_credit_share`), make the check **incomplete** with "N credits worth INR X wait for a label".

### B.3 A decision outlives a change in the evidence it was made on (High)

**What happens:**
- A finding's id is `stable_id("FND", case, rule, scope)`, independent of the values compared.
- On each run, `raise_item` does `ON CONFLICT … DO NOTHING` ([engine/review_items.py:28-34](../engine/review_items.py#L28-L34)), so once a person has accepted or dismissed a finding, that decided item stays. Its summary keeps the old explanation, even when the finding now fails **for a different reason**.

**Example:** ID-01 fails because the bureau report prints a different PAN, and an analyst dismisses it as a bureau typo. Later a new GSTR-3B arrives carrying a third PAN. ID-01 still fails, with different sides, but the board shows it as already dismissed. Because a dismissed blocking finding no longer blocks, the new mismatch on a **blocking** rule never reaches a person.

**Suggested fix:**
1. When a decision is recorded, store a fingerprint of the finding's evidence on the review item: a hash of each side's (source, value), excluding labels and pages.
2. On each run, if a decided item's fingerprint differs from the current finding's, reopen it with `reopen_item` (which already exists), showing "the evidence has changed since this was decided" and keeping the earlier decision in the log.
3. Add a test: decide a failure, change one side's value, re-run, and expect an open item.

### B.4 Concurrent refreshes of one case can write stale findings (Medium)

**What happens:**
- `refresh_case` runs on the job thread (after a document is processed) and on request threads (after a decision, an edit or a header change), each with its own connection.
- `crosschecks.run` computes facts and findings **before** opening its write transaction, and the transaction simply replaces the findings.
- `parties.refresh`, `bank_txns.refresh`, `queries.refresh` and `_update_stage` are separate transactions.
- There is no lock per case.

**Effect:** if a decision's refresh starts, a document then finishes processing, and the decision's refresh commits last, the case shows findings that ignore the new document until the next refresh. The stage, query list and "blocked" status can disagree with each other in the meantime. The window is small (refreshes take about 20–125 ms, A.10) and the next refresh repairs it, so this is a correctness gap, not a frequent fault.

**Suggested fix:** serialise refreshes per case. With one API process, a `threading.Lock` per case id around `refresh_case` is enough. Alternatively, keep a generation counter on the case, bumped by every write that affects the facts, and skip the write in `run` when the generation it read is no longer current.

### B.5 One failing evaluator stops every check on the case (Medium)

**What happens:**
- Card builders are wrapped in `try/except`; evaluators are not ([crosschecks.py:1325-1330](../engine/crosschecks.py#L1325-L1330)).
- An exception in any one of the 24 evaluators, for example from an unexpected extracted value or a bad template (B.9), propagates out of `crosschecks.run`, whose transaction rolls back, and out of `refresh_case`.

**Effect:**
- The case keeps the previous run's findings, with nothing to say they are stale.
- On a review decision, the decision has already committed ([engine/review.py:101](../engine/review.py#L101)) but the request returns an error, so the person sees a failure for an action that succeeded.
- On a publish, `refresh_all_cases` reports the case as failed, but only in the publish result.

**Suggested fix:**
- Wrap each evaluator the way cards are wrapped. On an exception, log it and emit an **incomplete** finding for that rule ("this check could not be evaluated"), so the other 23 still run and the board shows the gap.
- Keep `STRICT` for tests so errors still surface there.

### B.6 Lenders sharing a first word are merged (Medium, known)

`same_lender` treats two names as one lender when their first significant word (at least 4 characters) matches. That correctly joins "Tidewater Finance Limited" and "TIDEWATER FIN", but it also joins "Indian Bank" and "Indian Overseas Bank". In OB-01 and OB-02, debits to an undeclared lender can then pass as instalments to a declared one: a missed finding on a serious rule.

**Suggested fix** (in the backlog): match on the full resolved name, and accept an abbreviation only when the instalment amount also agrees, as the policy engine's DSCR already does.

### B.7 Whole-year turnover checks rarely complete on a typical file (Medium, known)

TO-01 to TO-04 compare complete April–March years only, so a file with, say, September-to-August returns and statements leaves them incomplete. TO-05 compares shared months, but only GST against bank.

**Suggested fix:**
- Add a windowed variant for audited figures against GST or bank, prorated or over the overlapping months, clearly labelled as such.
- State once per area, not once per year, why the whole-year checks are incomplete.
- Take the declared turnover's year from the sourcing message instead of assuming the latest completed year.

### B.8 Detection rate and accuracy (C4, C5) are not yet measured (Medium, known)

C4 asks that at least 85% of the discrepancies evidenced in RBL's records are found; C5 that at least 85% of flags are accepted as valid. Both wait for RBL's case set (F-25, F-26).

Meanwhile, a dismissal is recorded only as a free-text comment, so false-positive patterns per rule cannot be counted.

**Suggested fix:** add an optional reason category to "dismiss" (document error, tolerance too tight, wrong match, already known) and report accept and dismiss rates per rule. That gives the evidence to tune each tolerance.

### B.9 Message templates are not validated at publish (Low)

**What happens:** `explanation`, `query` and `pd_question` are filled with `str.format_map` when a rule fails, and publish validation does not inspect them. Checked directly in Python:

| Template fragment | Result |
|---|---|
| `{rihgt}` (a typo) | Silently becomes an empty string (`_Fmt.__missing__`) |
| `{variance` (unclosed) | `ValueError` at the moment the rule fails |
| `{left:,}` (a format spec on a string) | `ValueError` |
| `{left.upper}` | Prints `<built-in method upper of str object …>` |

**Effect:** a broken template passes publish and only fails when a case first fails that rule. Through B.5, that then stops every check on the case. The templates are edited only in YAML, not on the Administration screen, so this guards developers, not administrators.

**Suggested fix:** at publish, parse each template with `string.Formatter().parse`. Refuse unknown placeholder names (against the set each template may use), attribute or index access, format specs and unbalanced braces.

### B.10 Some rule fields look as if they govern the check but do not (Low)

**What happens:**
- `comparison` is read in one place only, to decide whether a tolerance is shown ([crosschecks.py:180](../engine/crosschecks.py#L180)). The comparison performed is fixed by the evaluator.
- For the turnover rules, the figures compared are fixed in code by `TURNOVER_PAIRS` ([crosschecks.py:57](../engine/crosschecks.py#L57)), and `sources` only decides which missing documents are named.
- [cross-verification-logic.md](cross-verification-logic.md) §3 nonetheless says "nothing about a rule's sources … is in the code".

**Effect:** a developer who edits these fields and publishes sees the edit accepted, but the check does not change. The Administration screen does not expose these fields, so administrators are not affected.

**Suggested fix:** validate at publish that `comparison` and `sources` match what the evaluator for that `variable` supports, and correct the sentence in the logic document.

### B.11 Fallback values in code are out of step with configuration (Low)

**What happens:**
- `Context` uses `self.tol("name_match", 0.85)` ([crosschecks.py:116](../engine/crosschecks.py#L116)), `_identity` uses `ctx.tol(rule.tolerance, 0.85)`, and `_turnover` uses `ctx.tol(rule.tolerance, 10)`. The configuration says 0.90 and 1%.
- Nothing requires `name_match`, `emi_amount_match` or `emi_min_occurrences` to exist in `tolerances.yaml`.

**Effect:** if `name_match` were removed from tolerances, every name comparison would silently loosen to 0.85.

**Suggested fix:** make those keys required at publish and remove the numeric defaults, so a missing key fails loudly.

### B.12 Configuration is read piecemeal within one run (Low)

**What happens:** within one refresh, `facts.compute` (alignment, transaction classification), `Context` (tolerances, alignment, version, rules, document types) and `run` (rules again, document types again) each ask the reader. Each reader call looks up the current version in `published.json` again.

**Effect:**
- A publish that lands mid-refresh can produce findings computed under a mix of two versions, stamped with one of them.
- Each lookup also repeats a file read and Pydantic validation.
- Both effects are small, but the fix is simple and also helps B.1.

**Suggested fix:** resolve the version once at the start of `refresh_case`, load a single configuration snapshot for that version, and pass it down.

### B.13 An escalation is stored in two places (Low)

**What happens:** `xv.decide` writes the escalation into the review item's `detail` JSON and also into `finding_escalations` (`keep_escalation`). `run` copies it back into new items from `finding_escalations`, and `resolve_escalation` clears it. Two copies are kept in step by hand.

**Suggested fix:** make `finding_escalations` the single source and read it when building the board item, instead of copying it into `detail`.

### B.14 Matching precision (Low)

- **Grouping depends on order.** `_groups` compares each value only with each group's first member ([crosschecks.py:256](../engine/crosschecks.py#L256)). Similarity is not transitive (A ≈ B and B ≈ C does not imply A ≈ C), so for legal names the groups, and whether ID-03 passes, can depend on document order. Document order is fixed, so results are repeatable, but they are not order-independent. Suggested fix: group by connected components (union-find over all pairs) or by similarity to a chosen reference.
- **The name-prefix rule can join two companies.** `_same_name` accepts any normalised name that is the start of another (at least 8 characters, 2 words), so "kestrel fabricators" matches "kestrel fabricators and engineers pvt ltd", a different company. Suggested fix: apply the prefix rule only to bank-statement account names (where truncation happens), or only when the shorter name ends mid-word or at the bank's field width.
- **Transliteration.** `difflib` ratios handle reordering and punctuation. Common spelling variants ("Mohd" / "Mohammed", "Sri" / "Shri", "Lakshmi" / "Laxmi") depend on staying above 0.90. Suggested fix: a configured `name_equivalents` list applied in `normalise_name`, which keeps matching deterministic and free of licence issues.

### B.15 Repeated work per refresh (Low, measured)

Performance is not a problem today (A.10). Three known costs could still be removed:
- A refresh reads every document twice: `bank_txns.refresh` calls `facts.statement_inputs`, then `facts.compute` repeats `_build` and `_transactions`.
- `xv._finding` rebuilds the whole board view to find one item, and `decide` calls it twice, then `review.decide` refreshes the case.
- A publish re-runs every case one after another inside the publish request.

**Suggested fix:** none needed now. If cases grow, build `CaseFacts` once per refresh and pass it to `bank_txns`, look up a single board item directly, and move the publish re-run to a background job.

### B.16 Code structure and typing (Low)

- **`Context` does I/O.** It reads configuration and checklist state in its constructor, so an evaluator cannot be tested on a hand-built `CaseFacts` without a data root. Building `Context` from a configuration snapshot (B.12) and a precomputed set of expected types would make the evaluators pure functions and allow fast unit tests.
- **One large module.** `crosschecks.py` holds all 30 evaluators in 1,380 lines, while the cards are already split by family. Split the evaluators the same way (`crosschecks/identity.py`, `turnover.py`, `accounts.py`, `obligations.py`, `authority.py`), registered by decorator as `xv_cards` is. Do it alongside a functional change, not as a change on its own.
- **Outcome typing.** Evaluators pass the outcome as a bare `str`, and `_finding` silences the type checker (`# type: ignore[arg-type]`, [crosschecks.py:171](../engine/crosschecks.py#L171)). Typing the parameter as the `Literal` lets the checker catch a misspelt outcome.
- **Duplicate variance.** `_variance` uses absolute values and `_compare_year` inlines `max(a, b)`. They agree for non-negative turnover, but one helper removes the chance of drift.

### B.17 Gaps in the tests (Medium)

The scenario coverage is good (A.11). What is missing lines up with this review's findings:

| Missing test | Would catch |
|---|---|
| A case with model-labelled transactions, then an unrelated publish | B.1 |
| Unsettled credits on a bank-based turnover check | B.2 |
| Decide a failure, change one side's value, re-run | B.3 |
| Two refreshes of one case interleaved | B.4 |
| An evaluator that raises | B.5 |
| Publish with malformed or unknown template placeholders | B.9 |
| Grouping with a non-transitive set of names in different orders | B.14 |

Direct unit tests of evaluators on hand-built `CaseFacts` would also make the suite faster than the current 67 s; they depend on B.16.

### B.18 The main logic document is out of date (Low)

[cross-verification-logic.md](cross-verification-logic.md) (as at 11 October 2026) still describes:

- §5.5 and §5.6: cleansing and instalment detection by narration phrases and a `_counterparty` parser. Since commit `5d9f1d1` (21 October), both read the final transaction label (A.4), and unsettled credits exist.
- §2: `refresh_case` without the `bank_txns.refresh` and model-pass steps.
- §3: the claim that a rule's sources are not in the code (B.10).
- §5.4: nothing on quarterly GSTR-3B returns (commit `faa2152`, 22 October).

**Suggested fix:** update those sections, or point them to this document.

---

## Suggested order of work

1. **B.3** (decisions tied to evidence) and **B.5** (evaluator isolation): small, contained changes that close a gap in an audit-facing control and a single point of failure.
2. **B.1** and **B.12** together: one configuration snapshot per refresh, and model answers keyed to the classification section. Then **B.2**, to make provisional bank figures visible.
3. **B.4**: a lock per case.
4. **B.6**, **B.9**, **B.10**, **B.11**: tighten matching and publish validation.
5. Add the tests in **B.17** with each change above. Take up B.14–B.16 when the code is next touched for a functional reason.
