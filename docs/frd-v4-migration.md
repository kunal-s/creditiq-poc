# FRD v3.1 to v4.0: what moved where

Companion to `docs/functional-requirements-v4.md` (draft). It records, for review, where each part of FRD v3.1 went, and what has to happen before v4.0 replaces v3.1.

## 1. Section map

| v3.1 section | v4.0 | Treatment |
| --- | --- | --- |
| Header table | Document control | Expanded: owner, approvers, revision history, approvals |
| §1 How to use this document | §1.2 Conventions, §3 Approach | Kept. The claim "nothing depends on a later feature" is replaced by an explicit build-order vs processing-order note |
| §2.1 Outcome | §1.4.1 | Kept |
| — | §1.3 Background | **New** |
| §2.2 In scope | §1.4.2 | Kept; configuration (F-00.6) and CAM review added so the table matches the features |
| §2.3 Out of scope | §1.4.3 | Kept; "configuration editing screens" and "copilot chat" reworded so they no longer contradict F-00.6 and decision 11 |
| — | §2 References | **New** (test plan and brief versions to be added, O-5) |
| §3 Principles | §4.5 Constraints | Kept as business rules. Mechanics moved: import-linter, hash-keyed recording, named sampling parameters, excluded licence examples |
| §4 Users and roles | §4.3 | Kept; the Administrator row matches the screens in scope |
| — | §4.1 Context diagram, §4.4 Operating environment, §4.6 User documentation | **New** |
| §5 End-to-end flow | §4.2 | Kept, diagram simplified |
| §6 Screen map | §5.1 | Kept without routes; Administration row covers Settings and Document types; "Not built" list moved to §1.4.3 |
| §7 Core objects and statuses | §5.2 | Kept |
| — | §5.3 Data dictionary | **New**: points to the published configuration |
| F-00 to F-27 | §5, same IDs | Condensed to what must be true and how it is accepted. Requirement numbers kept so tickets still resolve |
| Screen mocks (ASCII) | Removed | To the design documents and the UI skill |
| Per-feature algorithm diagrams (F-04, F-05, F-09, F-10, F-17, F-19, F-23, F-25) | Removed | To the design documents |
| — | §6 Non-functional requirements | **New**, gathered from principles and features; gaps marked _to confirm_ |
| C.1, C.2 Traceability | Appendix B | Kept |
| C.3 Inputs from RBL | §7.1 | Kept |
| — | §7.2 Assumptions, §7.3 Dependencies | **New** |
| C.4 Decisions | §8.1 (in force), §8.2 (open) | Current state only; dated history stays in v3.1 and the revision log |
| C.5 The base this build starts from | Removed | Repository history, not a requirement. Kept in v3.1 and git |
| C.6 Architecture decisions and build waves | Appendix C pointer | To `docs/design/architecture-decisions.md` |
| — | Appendix A Glossary | **New** |

## 2. Requirements condensed or moved

| v3.1 requirement | v4.0 |
| --- | --- |
| F-01.1 (SQLite) | Storage technology removed; the restart and uniqueness requirements kept |
| F-02.3 (job queue in SQLite) | Resumability and idempotence kept; the mechanism moved |
| F-03.1 (401/403) | Stated as unauthenticated and forbidden |
| F-05.6 (page images with pypdfium2) | Moved to design |
| F-07.2 (`config/quality.yaml`) | "Configured thresholds" |
| F-08.1 (period read from title, header, footer, table columns, then model) | The outcome (period from the document itself, never elsewhere) kept; the order of sources moved |
| F-09.3 (keyword zones, weights, warning words, fuzzy matching) | The outcome (look-alikes kept apart; placed only when clearly ahead) kept; the method moved |
| F-09.4 (placement methods listed) | "How it was placed" kept; the list moved |
| F-15.3 (bank-statement table reconstruction) | Merged into the reconciliation requirement |
| F-15.13 (header detection, column anchors, table-structure model) | Moved; the unknown-unit rule kept in F-15.14 |
| F-15.15 (evidence-matching rules for model values) | Merged into F-15.4 |
| F-17.1 (`min(caps) × Σ weight × component`, example caps) | Components and the "never the model's own confidence" rule kept; the formula moved |
| F-19.1, F-19.2 (rule IDs ID-, TO-, BA-, OB-, BR-, FS-, TX-) | Rewritten as the configured cross-verification facts now in use; see §3 |
| F-19.7 (reference format, key-figure lines) | Content kept; formats moved |
| F-19.10 (`case_documents` in `config/crosschecks.yaml`) | One sentence under F-19.2 |
| F-20.2 (band) | The decision 10 banding rule written into the requirement |
| F-23 (decision 11 review actions) | New F-23.6, so the requirement and the decision agree |
| F-25 status note (8 Oct) | Removed: build status is not a requirement |
| — | New F-22.5 (statement figures in the configured unit, from F-00.6) |

## 3. Changes in substance (please check)

These go beyond rewording. Each follows what is decided or built; confirm or correct.

1. **Document types (F-00.4).** v3.1 listed about 40 types; AD-2b then said nine. v4.0 lists the 22 types in the current configuration plus the message. Partner GST and analysis reports wait for RBL's samples.
2. **Cross-verification (F-19.2).** The rule-ID table is replaced by the nine facts in the current configuration (VF-01 to VF-05, VF-07, VF-09 to VF-11). Two v3.1 checks are not among them and are open points: RM-declared turnover against evidenced turnover (O-2), and prior-year figures, which are switched off (O-3).
3. **Scope.** v3.1 excluded configuration editing screens and a copilot, but specified both (F-00.6, decision 11). v4.0 includes exactly those two and excludes the rest. Screens in the code outside this scope are open point O-1.
4. **Constraint 4.** CAM templates and case document types are named in the constraint as its two recorded exceptions, not only in the decisions table.
5. **Review queue (F-17.4).** Escalated discrepancies added, as F-19.8 already sends them there.

## 4. Before v4.0 replaces v3.1

1. Review the open points in §8.2, especially O-1 to O-3.
2. Fill in the owner and approvers, and the versions in §2 (O-5).
3. Move the method detail out of v3.1 into `docs/design/` (architecture decisions, document intelligence, extraction, configuration), then keep v3.1 only as history.
4. Update `CLAUDE.md` "Read first": the FRD governs what is built and how it is accepted; the design document for each area governs how.
5. Fix the stale pointer in `config/verification_fields.yaml` (its header says "Build order: … F-24"; cross-verification is F-19).
6. Optionally, consolidate the overlapping cross-verification documents in `docs/` into the two that Appendix C names.
