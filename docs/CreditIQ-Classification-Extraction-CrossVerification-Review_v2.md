# CreditIQ document intelligence: code review and generalisation plan

Classification, extraction and cross-verification for the PoC

| | |
|---|---|
| Scope | Document-processing service (`services/ingestion`), its configuration (`config/ingestion`), and the statement-line and cross-verification layer of the case engine (`engine/`, `config/`) |
| Code reviewed | Branch `dev` at commit `51fbf41`; Part B re-checked at `f9e3b8d` |
| Version | v2, 23 November 2026: Part B (Sections 3.2, 4.3 and 5.2) rewritten for the PoC, split into field-level and system-level gaps, merged with the cross-verification review of the same date; the metrics page's 22 values that are not implemented, implemented differently or switched off assessed for severity (3.2.3); revised the same day after review: S-01 and S-37 removed, S-12 narrowed to quarterly GST, S-04 and S-06 moved after the PoC, S-02 brought into the PoC, severity lowered for S-05, S-09 and the matching of people and lenders, and the fields to add named in 3.2.4; the Must and Should values then checked field by field for their documents, adding F-26 and F-27 and a CV column to 3.2.4; then S-05, S-09, S-19, S-25, S-43 and S-44 removed from 3.2.5 (the first four planned against their CV values and stories, S-09 and S-19 out of the PoC plan), and 4.3 and 5.2 brought in line; then the PoC plan narrowed to Critical and High items (24 November 2026), the Medium and Low ones moved to 3.2.6; Part A unchanged |
| Inputs | Defined plan "Classification and extraction: generalisation plan" (Part A); earlier review of the sample annual reports |
| Companion file | `CreditIQ-Data Pipeline Target-Workflow.drawio`, three editable pages, opens in draw.io or diagrams.net |

## 1. Purpose and scope

The review checks whether the PoC code reads varied bank documents through general methods, or depends on fixed values and patterns that match only the samples seen so far. Part A covers classification and extraction and is compared with the defined plan. Part B covers cross-verification, which had no plan, so a full plan is written for it in the same structure.

For each flow the review traces the order of stages, where rules, OCR and the model are used, and where each fallback happens. Every hard-coded value, regular expression, fixed heading and type-specific branch that decides an outcome is listed with its file and line.

The main sections stay on what the PoC needs. Three kinds of finding sit elsewhere:

- Gaps the defined plan already covers in part. The team completes them within the named stories, and Section 6 turns each one into a test case to check at sign-off.
- Edge cases and items for after the PoC, in Section 7.
- The classification thresholds and margins in `signals.yaml`. They are placeholders until RBL's documents arrive, so they are not reviewed.

Gap IDs are kept from the earlier draft so that references still hold; numbers missing from Section 3 appear in Section 6, Section 7 or Appendix A. Line references point to the code at the commit above.

## 2. Current processing flow

### 2.1 Stage sequence

Every uploaded file passes through one fixed sequence in the document-processing service (`services/ingestion/ingestion/pipeline.py:151-275`). Each stage records its output with an input and output hash.

| # | Stage | Code | Rule source | Model fallback |
|---|---|---|---|---|
| 1 | Quality gate | `stages/quality.py` | `quality.yaml`, `routing.yaml` | None |
| 2 | File integrity | `stages/integrity_file.py` | `integrity.yaml` | None |
| 3 | Read pages | `stages/read.py:45-130` | Text layer when trusted, PaddleOCR otherwise, cells for spreadsheets | None |
| 4 | Route profile | `stages/route.py:9-26` | Fixed heuristics | None; the profile is recorded and never acted on |
| 5 | Classify file | `stages/classify.py:70-109` | `signals.yaml` regex signals on the first 20 non-blank pages | One model call on the first 6,000 characters of the file, guarded by the regex signals |
| 6 | Other documents in the file | `stages/siblings.py:105-140` | Same regex signals, page by page, same category only | Model reads fields of the part found |
| 7 | Split into documents | `stages/instances.py:13-73` | `instances` rules in `signals.yaml` (start pattern or key pattern) | None |
| 8 | Extract fields | `stages/extract/run.py:58-97`, `fields.py` | `fields.yaml` identifiers, aliases and patterns | Model reads every field for model-first types, or the fields the rules left empty; each value is verified on its line |
| 9 | Extract tables | `stages/extract/run.py:99-111`, `tables.py` | `fields.yaml` table layouts: exact header regex, one regex per column heading word | None |
| 10 | Validate | `stages/validate.py` | `validators.yaml` | None |
| 11 | Integrity on pages and figures | `stages/integrity_page.py` | `integrity.yaml` | None |
| 12 | Score and decide | `stages/score.py` | `confidence.yaml`, `decision.yaml` | None |

The case engine then turns tables into canonical lines (`engine/statements.py:144-195`, rules in `config/statements.yaml`), builds facts (`engine/facts.py`) and the spread (`engine/spread.py`), and runs the cross-verification checks (Part B).

### 2.2 Where the rules sit

| Area | Configuration | Code holding type-specific knowledge |
|---|---|---|
| Type signals | `config/ingestion/signals.yaml` (12 types, regex only) | `classify.py` scoring formula with fixed weights 0.5, 0.4, 0.2 and 0.3 |
| Types and categories | `config/ingestion/document_types.json` | `siblings.py` uses `category` to limit the second pass |
| Field rules | `config/ingestion/fields.yaml` | `identifiers.py:8-18` repeats the identifier formats held in `signals.yaml:31-35` |
| Table layouts | `config/ingestion/fields.yaml`, one block per printed layout | `tables.py:24` number pattern; `tables.py:57-76` anchors a column on one word |
| Statement lines | `config/statements.yaml`, one anchored regex per line | `engine/statements.py:74` unit words; `engine/spread.py:43` maps only audited statements to a spread basis |
| Periods | Patterns in `signals.yaml` and `fields.yaml` | `engine/util.py:167-189` snaps every period to 31 March |

### 2.3 Summary

The pipeline is well governed. Configuration is versioned, model answers are recorded and replayed, every model value is checked against its line, and integrity findings never reject a file silently. The weakness is in the matching. Most decisions that matter (the type, the year, where a table starts, which row is share capital, the unit) rest on a regular expression written for one sample layout. Each new sample has been handled by adding a layout variant, and the profit and loss statement now has four, each tied to one sample's headings. Every bank, auditor and accounting package prints these documents differently, so the list of variants will keep growing.

The defined plan (Part A) handles most of this with keyword scoring by zone, fuzzy matching, page-level typing, periods as date ranges, keyword table headers and line wordings. For the PoC, this review adds what the plan leaves out: a fallback when no table layout matches, bank statement and GST tables, statement lines mapped by section with a tie-out to the printed totals, and a provisional statement type, which scenario 4 of the plan already expects.

## 3. Gaps identified

Severity: High means figures are lost or wrong on common documents. Medium means some layouts fail or need manual work.

### 3.1 Part A: classification and extraction

Every gap below is outside the defined plan. The last column names the story in Section 5.1 that closes it, either added by this review or extended.

#### 3.1.1 Classification and identifiers

| ID | Gap | Code location | Failure on real documents | Severity | Plan |
|---|---|---|---|---|---|
| A-10 | The type list is closed at 12 types. Provisional and projected statements, CMA data, stock statements, GSTR-9, Form 26AS, the ITR acknowledgement, partnership deeds and Udyam registration have no type. | `config/ingestion/document_types.json`; `engine/spread.py:43` maps only `audited_financial_statements` | Scenario 4 of the plan expects a page "typed as provisional", but no such type exists. The spread has provisional and projected columns that nothing can fill. | High | New Story 1.10 |
| A-24 | Identifier formats are strict regexes. One OCR confusion (O for 0) means no candidate is found, although a GSTIN carries a check digit that could confirm a corrected reading. | `stages/extract/identifiers.py:8-49` | "AAACR5O55K" (letter O) is not found as a PAN, and the identity check then reports the identifier as missing. | Medium | New Story 2.6 |

#### 3.1.2 Field extraction

| ID | Gap | Code location | Failure on real documents | Severity | Plan |
|---|---|---|---|---|---|
| A-22 | A model value is accepted only when its folded text is a substring of the cited lines. | `stages/extract/llm_extract.py:41-43, 84-88` | The model reports "123456" for "1,23,456", "31-03-2025" for "31.03.2025", or corrects an OCR split. The value is rejected as not on the page and the field stays empty. | Medium | New Story 6.6 |
| A-23 | The pages the model reads are chosen by layout-specific regexes. | `fields.yaml:255-258` (`PART B-TI ...`), `fields.yaml:399-400` (`Statement Summary`) | An ITR printed from accounting software, or a bank statement with no "Statement Summary" page, gives the model the first page only. | Medium | New Story 6.7 |

#### 3.1.3 Tables

| ID | Gap | Code location | Failure on real documents | Severity | Plan |
|---|---|---|---|---|---|
| A-02 | The route profile counts table-heavy pages, but nothing acts on the count. Scanned tables have no table-structure path. | `stages/route.py:12-17` | Plain OCR drops totals printed in shaded bands (seen on both sample balance sheets), so the balance-sheet tie-out cannot run. | High | New Stories 5.7, 5.8 |
| A-28 | When no layout matches, the table is reported as "table_not_found" and nothing else is tried. | `stages/extract/run.py:99-111` | Any unseen layout loses the whole statement, and the spread, ratios and cross-checks have no figures. | High | New Stories 5.7, 5.8 |
| A-29 | The bank statement table has one layout: a header starting "Date Particulars Reference", with separate Debit and Credit columns. | `fields.yaml:418-433` | "Txn Date / Narration / Chq./Ref.No. / Withdrawal Amt. / Deposit Amt. / Closing Balance", or a single Amount column with a Dr/Cr marker, is not read. Epic 5 of the plan is written for financial statements only. | High | New Story 5.10 |
| A-30 | GST tables are found by headings specific to the GST portal printout ("Nature of Supplies Total taxable Integrated Central", "Descripti Tax"). | `fields.yaml:297-365, 379-395` | A GSTR-3B downloaded from accounting software, or a summary in a consultant's format, is not read. GST turnover is then missing for every cross-check. | High | New Story 5.11 |
| A-31 | The number pattern accepts brackets, a leading minus, ₹ or Rs, and Cr or Dr suffixes. It does not accept a trailing minus, "Nil", "Dr." or "Cr." prefixes, or digits split by OCR spaces. | `tables.py:24`; `normalise.py:131-151` | "1,234-" or "1 23 456" becomes label text and the row loses its amount. | Medium | Story 5.4, extended |

#### 3.1.4 Statement lines and derived figures

| ID | Gap | Code location | Failure on real documents | Severity | Plan |
|---|---|---|---|---|---|
| A-35 | The first matching row wins. Section context (non-current against current, a sub-line against its total) is not used. | `engine/statements.py:102-114` | In Ind AS, "Borrowings" under non-current and under current liabilities cannot be told apart, and a note sub-line can be taken for the total. | High | New Story 5.12 |
| A-36 | Derived figures are fixed sums. `current_assets` leaves out `current_investments`, a configured line, and EBITDA ignores exceptional items. | `config/statements.yaml:63-68, 48` | The current ratio is understated for any company holding current investments. | Medium | Story 1.7, extended |
| A-38 | Mapped lines are not reconciled to the printed totals. The balance-sheet check compares the two printed totals only. | `integrity/arithmetic.py:283-303`; `engine/statements.py:144-195` | A row mapped to the wrong line, or left unmapped, passes unnoticed as long as the two printed totals agree. | High | New Story 5.13 |

### 3.2 Part B: cross-verification

**(v2)** This part is now scoped to the PoC and split into field-level and system-level gaps. It merges the v1 findings with the cross-verification review of 23 November 2026 (`CreditIQ-CrossVerification-Review.md`), which also read the financial metrics page ("Company Financials Metrics and Ratios", cross-verification map CV-01 to CV-31) and the code at commit `f9e3b8d`.

- **What counts for the PoC.** The PoC judges cross-verification by TC-22 identity, TC-23 turnover, TC-24 bank accounts and TC-25 existing obligations, against C4 (at least 85% of the discrepancies in RBL's record are found) and C5 (at least 85% of flags accepted as valid). A gap is listed in 3.2.4 and 3.2.5 only when cross-verification itself is at fault and it moves C4 or C5 on those tests, or would make the trial's results unreliable. Since the third review only Critical and High gaps are listed there; other cross-verification gaps are in 3.2.6, deferred until after the PoC.
- **Field-level gap:** a value a check needs never reaches it, because the document, table, line or field is not read. **System-level gap:** the value is available, but the check, the matching or the tolerance is wrong or missing. A field that is read but not used is a system-level gap.
- **Covered by Part A, not repeated here.** When a value is misread (a wrong digit in a PAN, a lost unit, a misplaced line) the documents disagree and the check is right to flag them; the fix is in Part A. The fields Part A's stories deliver (bank and GST tables by role, periods, units, number forms, line wordings and sections, identifier candidates) are therefore not listed in Part B; Section 9.3 gives the dependencies. The v1 gaps B-12, B-19, B-20, B-21, B-22, B-27 and B-39 are closed this way.
- **IDs.** F-xx and S-xx follow the cross-verification review, so references to it still hold; the "Source" column gives the v1 gap (B-xx), the evaluation finding (G-xx) or the page item each row came from. Severity: **Critical** where a wrong result can reach the officer without anyone noticing; High and Medium as in Part A.
- **PoC:** **Must** moves C4 or C5 on the four tests, or keeps results stable during the trial; **Should** is cheap, or matters when RBL's cases show it.
- **Changes on review (23 November 2026).** Removed: S-01 (a check that passes or reads "not applicable" on missing evidence), because missing or incomplete data is a gap in the data, not in cross-verification, and the document checklist raises it before the checks run; and S-37 (code default tolerances). S-12 is narrowed for the same reason: months missing from the file are left to the checklist, and only quarterly GST stays, because a quarterly filer's data is complete and the checks still cannot compare it. Moved after the PoC (3.2.6): S-04 (GSTINs in more than one state) and S-06 (model labels across a publish). Brought into the PoC: S-02, so that a revised document is used for everything after it, including findings already decided. Lowered to Low for the PoC: S-05 (inflow cleansing), S-09 (tolerances, until RBL gives its absolute rule) and the matching of people and lenders (S-16, S-19, S-20, S-21), which rules do today, not the model, so some misses are expected. Removed on second review: S-05 (inflow cleansing), S-09 (tolerances), S-19 (legal-name forms), S-25 (outstanding borrowings and instalment amounts), S-43 (GSTR-1 against GSTR-3B) and S-44 (overdues with other lenders). S-05, S-25, S-43 and S-44 restated a value already assessed in 3.2.3 (CV-08, CV-30, CV-15, CV-18, CV-13, CV-19) and planned in its own story (B2.1, B2.2, B6.1, B6.2, B6.4, B6.5), so they are not repeated as gaps; S-09 and S-19, with their Stories B3.3 and B4.4, leave the PoC plan.
- **Fields for the Must and Should values (23 November 2026).** Each of the eight values the PoC needs (3.2.3) was checked against the fields its documents give. Five lack a field: CV-08 and CV-30 (GSTR-3B cess, which Part A Story 5.11 delivers), CV-13 (F-26), CV-19 (F-27) and CV-26 (F-16). CV-15, CV-16 and CV-18 have every field they need. The fields to add are in 3.2.4, each mapped to its value, and the story that uses a field also adds it.
- **Critical and High only (24 November 2026).** The PoC plan takes Critical and High items only. Moved to 3.2.6: S-23 and S-31 (Medium), S-16, S-20 and S-21 (Low), F-16 and F-26 (Medium), F-27 (Low), and the Medium values that were Should: CV-13, CV-15 and CV-18 (now under S-45), CV-16 (S-16) and CV-26 (S-23, F-16). A Medium or Low item that the baseline (5.2) shows often is brought back.

#### 3.2.1 Current cross-verification flow

`engine/pipeline.py:586-605` refreshes a case in a fixed order: parties, bank transactions, the model pass on bank narrations (only when a model client is passed), the cross-checks, then the queries. `engine/crosschecks.py:1338` calls `facts.compute` (`engine/facts.py:1083-1112`), which builds the facts the checks use: identities, person sets, financial years, tax years, turnover by year, month figures, cleansed bank credits, inferred obligations, the account set, facilities and year-end balances. `crosschecks.evaluate` (`crosschecks.py:1319-1331`) then runs each enabled rule through a Python evaluator chosen by the rule's `variable` (`crosschecks.py:1288-1316`). Each finding is pass, fail, incomplete or not applicable, with evidence on each side, and a fail raises a review item.

Checks today (`config/crosschecks.yaml`, tolerances in `config/tolerances.yaml`):

| Area | Checks | Basis today |
|---|---|---|
| Identity | ID-01 PAN, ID-02 GSTIN, ID-05 CIN (exact); ID-03 legal name (similarity 0.90 or prefix); ID-04 promoter set; ID-06 DIN and individual PAN; ID-07 what the CIN encodes; ID-08 MoA directors covered; ID-09 person names part by part | Exact strings and one name threshold |
| Authority | BR-01 to BR-04 (resolution limit, signatories, lender, dates) | Switched off |
| Turnover | TO-01 audited and GST, TO-02 GST and bank, TO-03 audited and bank, TO-04 declared, TO-05 GST and bank by month; TX-01 to TX-05 ITR | One 1% tolerance for every turnover pair; 12 months required |
| Financials | FS-01 restated comparatives, FS-02 year-end bank balances | Switched off |
| Accounts | BA-01 declared accounts have statements, BA-02 accounts on file are declared | Bank name text and last 4 digits |
| Obligations | OB-01 facilities by lender, OB-02 EMIs to declared lenders, OB-03 long-term borrowings against EMIs | First significant word of the lender name |

Several parts work well and should stay. Rule metadata, tolerances, noise words and transaction categories are versioned configuration. Every finding keeps its evidence, the configuration version, and whether a side relies on a manual or unreviewed value. "Incomplete" names the missing documents. The model is confined to unclear bank narrations, and a person's decision, with its comment, always wins.

#### 3.2.2 What the financial metrics page shows (v2)

The page maps 31 values. In the application today: Implemented 9, Implemented differently 7, Written but switched off 5, Not implemented 10. Eighteen are in the PoC tests (3.2.3 assesses every value that is not fully built):

| CV | Value | Rule today | Status in the page | Test | Gaps |
|---|---|---|---|---|---|
| CV-01 | Company PAN | ID-01 | Implemented | TC-22 | |
| CV-02 | GSTIN | ID-02 | Implemented differently: GSTR-1 left out | TC-22 | S-04 (after the PoC) |
| CV-03 | Legal name | ID-03 | Implemented | TC-22 | |
| CV-04 | CIN | ID-05, ID-07 | Implemented | TC-22 | |
| CV-05 | Promoters and directors | ID-04, ID-08, ID-09 | Implemented | TC-22 | F-19; S-21 after the PoC |
| CV-06 | Director identifiers | ID-06 | Implemented | TC-22 | F-19 |
| CV-08 | Annual turnover | TO-01 to TO-04, TX-03 to TX-05 | Implemented differently: seven pair rules, bank side not limited to customer receipts | TC-23 | S-03, S-08, S-12, S-15; S-04, S-31 after the PoC |
| CV-10 | Profit before tax | TX-02 | Implemented | TC-23 | |
| CV-13 | Output tax and value, GSTR-1 against GSTR-3B | None | Not implemented | TC-23 | F-26 (after the PoC) |
| CV-14 | Existing facilities and limits | OB-01 | Implemented | TC-25 | S-16, S-20 (after the PoC) |
| CV-15 | Outstanding borrowings | None | Not implemented | TC-25 | |
| CV-16 | Lenders paid by instalment are declared | OB-02 | Implemented differently: one direction, first-word match | TC-25 | S-22; S-16 after the PoC |
| CV-17 | Borrowings in the books are serviced | OB-03 | Implemented differently: presence only | TC-25 | S-26 (after the PoC) |
| CV-18 | Instalment amounts | None | Not implemented | TC-25 | |
| CV-19 | Overdues with other lenders | None | Not implemented | TC-25 | F-27 (after the PoC) |
| CV-25 | Accounts declared and accounts on file | BA-01, BA-02 | Implemented | TC-24 | S-17; F-16 after the PoC |
| CV-26 | Transfers between own accounts | Classification only | Implemented differently: an unmatched transfer is never reported | TC-24 | S-23 (after the PoC) |
| CV-30 | Turnover month by month | TO-05 | Implemented differently: GST against all bank credits | TC-23 | S-08, S-12, S-15 |

Across all of them: S-02, S-32 and S-33 (S-06 is after the PoC). The other thirteen values (CV-07, CV-09, CV-11, CV-12, CV-20 to CV-24, CV-27 to CV-29, CV-31) are outside the PoC tests; their severity and where they are handled are in 3.2.3.

Read against the code, a few statements in the page need correcting before it is used to plan work:

| Page item | What it says | What the code shows |
|---|---|---|
| §5.2.10 Overdue with other lenders | Cannot be built: overdue, DPD and asset class are not read | They are read (`config/ingestion/fields.yaml:508-531`); the page's own map (CV-19) says so. Only the rule is missing. |
| §5.2.11 Interest plausible for the debt | Needs the rate, which is not read | The sanction letter reads `interest_rate` and `tenure` (`config/ingestion/fields.yaml:497-506`). Only the rule is missing. |
| §5.2.6 Loans in the books against the bureau | "No, read first", then "both sides are read" | Both sides are read. Only the rule is missing. |
| §5.2.12, §5.2.13 | "No, read first" | FS-01 and FS-02 are written and switched off, not blocked by reading. |
| CV-08, CV-30 adjustments | Bank receipts compared with taxable value plus output tax | Described, not built (S-08). |
| Whole page | Application side read on 21 October 2026 | Nothing in the repository generates the page, so it drifts as the code changes. |

#### 3.2.3 Values on the metrics page that are not fully built (v2)

The page lists 22 of its 31 values as not implemented (10), implemented differently (7) or written but switched off (5). Each is assessed below, most severe first. **Severity** is the credit effect of leaving the value as it is, whatever the PoC; **PoC** says whether the PoC needs it (Must and Should as in 3.2, After for the production plan).

| CV | Value | Status in the page | What is missing or different | Fields read today | Severity | PoC | Why this severity | Handled in |
|---|---|---|---|---|---|---|---|---|
| CV-08 | Annual turnover | Implemented differently | Seven pair rules; bank side not limited to customer receipts; compared tax-exclusive; GSTR-1 left out | Yes, except GSTR-3B cess (not emitted today; Part A Story 5.11) | High | Must | Decides most turnover findings; today most GST-registered borrowers fail | S-08 (3.2.5); Stories B2.1, B2.2 (5.2); S-31, and S-26 for GSTR-1 (3.2.6) |
| CV-30 | Turnover month by month | Implemented differently | GST against all bank credits; compared tax-exclusive; GSTR-1 left out | Yes, except GSTR-3B cess (as CV-08) | High | Must | Same cause as CV-08, month by month | S-08 (3.2.5); Stories B2.1, B2.2 (5.2); S-26 for GSTR-1 |
| CV-19 | Overdues with other lenders | Not implemented | No rule (the page says the fields are not read; they are) | Yes; days past due and asset class only for the borrower as a whole, not per loan (F-27, not blocking) | High | Should (TC-25) | An overdue with another lender is a direct credit risk and is likely to be in RBL's record of discrepancies | Story B6.5 (5.2); F-27 (3.2.6) |
| CV-23 | Borrowing authorised covers the request | Switched off (BR-01) | Rule written, not run | Yes | High | After; first to switch on | A request above the board's authorised limit makes the borrowing unauthorised; the rule and its fields exist, so switching it on is cheap | S-27 (3.2.6) |
| CV-13 | Output tax and value, GSTR-1 against GSTR-3B | Not implemented | No rule | Partly: GSTR-1 is read only to section 8, so amendments and credit and debit notes are not (F-26) | Medium | After (Critical and High only) | Supplies invoiced in GSTR-1 but not declared in GSTR-3B are a common under-reporting signal; the spec asks for it (§5.2.5); the rule and GSTR-1's notes are missing | S-45, F-26 (3.2.6) |
| CV-15 | Outstanding borrowings | Not implemented | No rule | Yes | Medium | After (Critical and High only) | Debt in the books above what the bureau and declaration show points to undisclosed borrowing | S-45 (3.2.6) |
| CV-16 | Lenders paid by instalment are declared | Implemented differently | First-word lender match; one direction; bureau left out | Yes | Low for the lender match in the PoC; Medium for the rest | After (Critical and High only) | A wrong lender match hides an undeclared lender (C4) or invents one (C5); lenders are matched by rule, not the model, so some misses are expected in the PoC; the other direction is mostly covered by OB-01 and OB-03 | S-16, S-26 (3.2.6) |
| CV-18 | Instalment amounts | Not implemented | No rule | Yes | Medium | After (Critical and High only) | An EMI above what was declared means a larger obligation than the borrower stated | S-45 (3.2.6) |
| CV-26 | Transfers between own accounts | Implemented differently | Used to classify rows; an unmatched transfer is never reported | Yes, except accounts named only in sanction letters and the bureau report (F-16) | Medium | After (Critical and High only) | A transfer to an own account with no statement on file is an undeclared account | S-23, F-16 (3.2.6) |
| CV-07 | Authorised signatories are directors | Switched off (BR-02) | Rule written, not run | Yes; the current board is not (F-19) | Medium | After | A signatory who is not a director is a documentation defect, found at legal vetting today | S-27 (3.2.6); needs F-19 |
| CV-09 | Projected turnover | Not implemented | No document type, no rule | No | Medium | After | Projections drive the limit; an unrealistic one inflates it, but it is a judgement, not a document mismatch | S-28 (3.2.6) |
| CV-12 | GST paid in cash | Not implemented | No rule | Yes | Medium | After | GST paid from an account not on file points to an undeclared account; otherwise mostly timing | S-45 (3.2.6) |
| CV-17 | Borrowings in the books are serviced | Implemented differently | Presence only; long-term borrowings only; bureau left out | Yes | Medium | After | Presence still catches a loan with no instalment at all; an amount check needs repayment schedules | S-26 (3.2.6) |
| CV-20 | Interest against the debt | Not implemented | No rule; interest inside instalments is not separable | Yes | Medium | After | A plausibility test: finance costs far above the debt shown point to hidden borrowing, but only roughly | S-45 (3.2.6) |
| CV-21 | Working-capital limits and drawings | Not implemented | No rule | Yes (audited CC/OD by the model only) | Medium | After | OB-01 already compares declared limits with sanction letters and the bureau; the bank's limit adds a fourth source | S-45 (3.2.6) |
| CV-22 | Loans from directors | Not implemented | No rule | Yes (by the model only) | Medium | After | Promoter money in and out against the books shows related-party flows; useful, but not a PoC test | S-45 (3.2.6) |
| CV-24 | Year-end cash | Switched off (FS-02) | Rule written, not run; one-sided | Yes | Medium | After | Bank balances above the audited cash point to accounts outside the books | S-27 (3.2.6) |
| CV-29 | Previous-year figures restated | Switched off (FS-01) | Rule written, not run | Yes | Medium | After | Restated comparatives can hide an earlier loss; needs two years of statements | S-27 (3.2.6) |
| CV-02 | GSTIN | Implemented differently | GSTR-1 is not a source | Yes | Low | After | GSTR-1 and GSTR-3B carry the same registration; adding it adds a source, not a new kind of discrepancy | S-26 (3.2.6) |
| CV-11 | Income tax | Not implemented | No rule; current tax and the split of taxes paid are not read | Partly (F-23) | Low | After | Differences are mostly timing (advance tax, TDS); rarely a credit finding on their own | S-45 (3.2.6) |
| CV-27 | The years line up | Implemented differently | Years are lined up; a disagreement is never reported | Yes | Low | After | Part A Story 4.4 flags conflicting periods within a document; a disagreement across documents is rare once periods are read | S-14 (3.2.6) |
| CV-31 | Board resolution correctly dated | Switched off (BR-04) | Rule written; the resolution's own date is not read | No (F-24) | Low | After | A dating error in the resolution is caught at legal vetting | S-27 (3.2.6); needs F-24 |

Summary: 4 High (CV-08, CV-19, CV-23, CV-30), 14 Medium, 4 Low. CV-08 and CV-30 are High because of S-08. The PoC takes the Critical and High values only: CV-08 and CV-30 (Must), through S-08 in 3.2.5 and Stories B2.1 and B2.2, and CV-19 (Should), which has no rule at all and is planned directly in Story B6.5. CV-08 and CV-30 lack only the GSTR-3B cess, which Part A delivers; CV-19 needs no new field (days past due per loan, F-27, is Low and deferred). CV-23 is High but switched off on purpose; BR-01 is the first rule to switch on after the PoC. The Medium values that were Should (CV-13, CV-15, CV-16, CV-18, CV-26) are in 3.2.6.

#### 3.2.4 Field-level gaps (v2)

Each row names the field to add and the value it is for (CV, from the metrics page). The story under "Plan" adds the field and the rule that uses it. The PoC values in 3.2.3 (CV-08, CV-19, CV-30) were checked field by field; only the GSTR-3B cess is missing, and Part A delivers it. Critical and High only: F-16 and F-26 (Medium) and F-27 (Low) are in 3.2.6.

| ID | CV | Gap | Field to add | Code location | Failure on real documents | Severity | PoC | Plan | Source |
|---|---|---|---|---|---|---|---|---|---|
| F-19 | CV-05, CV-06 (ID-04, ID-06, ID-08); CV-07 after the PoC | The memorandum gives the first directors only (named at incorporation), not the current board. The value is read correctly; it is the wrong field for the check. | `audited_financial_statements`: new field `board_directors`, the directors who sign the balance sheet and the directors' report, one entry per person with name and DIN as printed; new field `director_changes`, the appointments and cessations the directors' report lists for the year, each with name, DIN, change and date. The memorandum's `directors` field stays as the first directors and is no longer used as the board for ID-08. | `config/ingestion/fields.yaml:32` | A director who resigned years ago fails ID-08 as "not accounted for"; a current director outside the memorandum is never checked. | High | Should (TC-22); Must if RBL's cases show it | Story B4.5 | Evaluation |

Not listed because Part A delivers it: the GSTR-3B cess in Table 3.1, which CV-08 and CV-30 need for the GST basis adjustment (S-08). Today it is read in the portal layout but not emitted (`fields.yaml:331`), and the summary layout has no cess column; Part A Story 5.11 reads it by role (9.3).

Fields that are read but not passed to the checks are system-level gaps, and the story that writes the rule passes them on: the bureau's per-facility status, `dpd_asset_class` and `suit_filed_wilful_default` (B6.5); and the return's filing section, acknowledgement number and ARN (B5.2). The GSTR-1 figures and the fields for outstanding borrowings wait for their rules after the PoC (S-45).

#### 3.2.5 System-level gaps (v2)

Critical and High only; the Medium and Low gaps are in 3.2.6. Most severe first; within a severity, Must before Should.

| ID | Area | Gap | Code location | Failure on real documents | Severity | PoC | Plan | Source |
|---|---|---|---|---|---|---|---|---|
| S-02 | Periods and copies | A finding an officer has decided is not reopened when its evidence changes: a later run leaves a decided review item as it is, even when a revised document changes the figures behind it. | `crosschecks.py:1338-1380` (`run`: an item that is still there, open or decided, is left as it is) | An officer accepts a turnover difference; a revised GSTR-3B then arrives with another figure; the evidence changes, the earlier decision still stands and nothing asks for a new one. | Critical | Must (revised documents during the PoC) | Story B5.3 | G-01 |
| S-03 | Periods and copies | When two copies of one filing are on file, the first GST return for a period is kept and both copies stay active. Which document wins for a year differs by check. | `facts.py:905-916`; `pipeline.py:283-293` | A revised GSTR-3B or ITR is ignored, so the check compares the superseded figure. | Critical | Should; Must if RBL's cases include revisions | Story B5.2 | v1 B-40, B-46; G-02 |
| S-15 | Periods and copies | Statement files of one account are not de-duplicated. | `facts.py:711-750` | A 6-month and a 12-month statement of one account count six months twice. | High | Must (TC-23) | Story B5.1 | v1 B-40 |
| S-12 | Periods and copies | Quarterly GST gives no monthly figure, and turnover checks need all 12 months of the financial year from both sources, so a borrower who files GST quarterly is never compared with the bank. Narrowed on review: months missing from the file are raised by the document checklist. | `crosschecks.py:785-819`; `facts.py:912-917` | The sample case (quarterly GST) cannot run its GST and bank checks. | High | Must (TC-23, C4) | Story B5.4 | v1 B-08, B-09; G-16 |
| S-08 | Basis and tolerances | Bank credits (tax-inclusive) are compared with GST taxable value (tax-exclusive) at 1%. There is no basis adjustment, although the output tax is already read. Required for CV-08 (annual turnover) and CV-30 (turnover month by month). | `crosschecks.py:793-795`; `statements.yaml:85`; `tolerances.yaml:5` | At 18% GST, bank credits are about 18% above GST, so almost every GST-registered borrower fails TO-02, TO-03 and TX-05. | High | Must (TC-23, C5) | Stories B3.1, B3.2 | v1 B-16, B-17; page §5.2.2 (Mismatched) |
| S-22 | Bank transactions | Transaction labels are unreliable: any unmatched NEFT, RTGS, IMPS, UPI or cheque credit becomes a customer receipt at confidence 0.7, above the model threshold; own-account transfers are found only by last 4 digits or the borrower's name; the EMI counterparty must come before "EMI", "LOAN" or "INSTAL"; bounce abbreviations are missed; name cues use a 4-character prefix. | `txn_intel/classify.py:38-42, 158-175`; `txn_classification.yaml:144-150, 181-194, 224-259, 328-341`; `facts.py:859` | An RTGS between the borrower's own accounts counts as business inflow; "EMI 12/36 HDFC BANK" gives no counterparty, so no obligation and no OB-02 finding; "I/W CHQ RTN" is not a return. | High | Must (TC-23, TC-25) | Stories B2.3 to B2.5 | v1 B-33, B-34, B-36, B-38 |
| S-17 | Matching | Accounts are keyed by the printed bank name and the last 4 digits; IFSC and full numbers are read but never used; any number after "a/c" in a narration becomes a borrower account. | `facts.py:752-800` | "HDFC Bank" and "HDFC BANK LTD" become two accounts; a supplier's account in a NEFT narration is reported as undeclared. | High | Must (TC-24, C5) | Story B4.3 | v1 B-11, B-25, B-26 |
| S-32 | Checks and findings | An exception in any evaluator aborts the whole run and leaves stale findings. | `crosschecks.py:1324-1330` | One malformed fact hides every change in findings, with nothing to say they are stale. | High | Must (stable results) | Story B1.1 | v1 B-47; G-10 |
| S-33 | Checks and findings | Findings are not compared with RBL's recorded discrepancies, and a dismissal is free text only. | `xv.py:246-252`; `reference.py:53` | C4 and C5 cannot be scored, and false alarms cannot be counted per check. | High | Must (C4, C5) | Stories B1.2, B1.3 | v1 B-49; G-12 |

#### 3.2.6 Deferred until after the PoC (v2)

Real gaps that do not change a PoC result, and, since the third review, the Medium and Low gaps taken out of the PoC plan; one that the baseline (5.2) shows often is brought back. They stay recorded here for the production plan, most severe first (a range is placed by its highest value).

| ID | Gap | Severity | Why deferred | Source |
|---|---|---|---|---|
| S-04 | One GST return is used per period, whatever its GSTIN, and ID-02 expects every GSTIN to be equal; until it is fixed, a borrower registered in more than one state fails ID-02 and shows only part of its GST turnover | Critical | Moved after the PoC on review | v1 B-28, B-40; G-03 |
| S-06 | Model labels are kept per configuration version, and a publish re-runs every case without a model client; until it is fixed, turnover findings can move after a publish | Critical | Moved after the PoC on review | v1 B-42; G-05 |
| S-07 | Policy norms do not read cross-check results | Critical | Belongs to the policy review | G-06 |
| S-11 | Stock transfers to own GSTINs and other operating income not adjusted | High | Refinement of S-08 that needs new fields (F-20, F-21) | G-11 |
| S-13 | No allowance for the audit and ITR due dates | High | PoC cases are assessed on a fixed date with their documents on file | G-09 |
| S-27 | Board-resolution and restatement rules switched off (BR-01 to BR-04, FS-01, FS-02) | Low to High, per value in 3.2.3 | Switched off on purpose to match the four PoC areas; BR-01 is the first to switch on after the PoC | G-19; page CV-07, CV-23, CV-24, CV-29, CV-31 |
| S-29 | The figures the policy norms rest on (profit after tax, depreciation, finance costs, borrowings, net worth, working-capital lines) are not cross-checked | High | Policy is outside cross-verification's PoC tests | G-07 |
| F-17, F-18 | The ITR's profit and loss and balance sheet not read; the full ITR not asked for | High | Feed only S-29 | Evaluation |
| S-10 | Tolerance shape: bands by loan size, direction, severity by size of gap | Medium | Design for production; an absolute floor waits for RBL's absolute rule | v1 B-18; G-14 |
| S-26 | GSTR-1 left out of the GSTIN and turnover checks; OB-02 one direction with the bureau left out; OB-03 presence only and long-term borrowings only | Low to Medium, per value in 3.2.3 | Changes coverage, not the PoC results of the rules that run | v1 B-02, B-04; page CV-02, CV-16, CV-17 |
| S-28 | Projected turnover not checked | Medium | Not one of the PoC tests; needs the projections type (Part A Story 1.10) | Page CV-09, §5.2.15 |
| S-30 | No fallback order when the preferred source is missing | Medium | Turnover is already compared across every pair on file | G-15 |
| S-34 | Two refreshes of one case at once can save stale findings | Medium | Rare; the next refresh repairs it | G-18 |
| S-36 | What a check does is fixed in code: the `comparison` field, the sources, the field names and the facility vocabulary | Medium | Generalisation; the PoC runs on today's evaluators | v1 B-01, B-02, B-03, B-05; G-22 |
| S-45 | Not built though the fields are read (CV-12, CV-15, CV-18, CV-20 to CV-22), or partly read (CV-11; CV-13, which also needs F-26): income tax, GST paid in cash, GSTR-1 against GSTR-3B, outstanding borrowings, instalment amounts, interest against the debt, working-capital limits and drawings, loans from directors | Low to Medium, per value in 3.2.3 | Not in the PoC tests; CV-13, CV-15 and CV-18 are Medium, outside the Critical and High scope | Page CV-11 to CV-13, CV-15, CV-18, CV-20 to CV-22 |
| F-15 | PAN not read from the audited statements; no GST registration type | Medium | ID-01 already compares five documents | v1 B-49 |
| F-20, F-21 | GSTR-1 recipient GSTIN; other operating revenue as its own line | Medium | Feed only S-11 | Evaluation |
| F-22 | Bureau facilities carry no instalment or dates | Medium | Closed loans are handled by status (S-20) | Evaluation |
| S-23 | Own-account transfers are used only to classify rows; a transfer to an own account with no statement on file is never reported, so an undeclared account is missed | Medium | Medium or Low: the PoC takes Critical and High only | Page CV-26 |
| S-31 | Each pair of sources is a separate rule and no finding names the document that stands apart, so one wrong GSTR-3B figure gives up to four findings | Medium | Medium or Low: the PoC takes Critical and High only | G-13 |
| F-16 | Sanction letters and bureau facilities carry no account number, so an account named only there never enters the account set | Medium | Medium or Low: the PoC takes Critical and High only | v1 B-49 |
| F-26 | GSTR-1 is read only to section 8: amended invoices, credit and debit notes and amended notes (9A to 9C) are not read | Medium | Feeds only CV-13 (S-45) | Page CV-13, §5.2.5 |
| S-14 | A disagreement between documents on the year is never reported | Low | Not one of the PoC tests; Part A Story 4.4 flags conflicting periods within a document | Page CV-27 |
| S-35 | An escalation is stored in two places | Low | No effect on a PoC result | G-25 |
| S-38 | Message templates not checked at publish | Low | Maintenance | G-21 |
| S-39 | Configuration read piecemeal within one run; repeated work per refresh | Low | Maintenance | G-24, G-26 |
| S-40 | Business vintage checked by year only | Low | Outside the PoC tests | G-28 |
| S-41 | The cross-verification logic document and the metrics page drift from the code | Low | Documentation | G-27 |
| F-23, F-24, F-25 | Current tax and the split of taxes paid; the board resolution's own date; date of incorporation outside the certificate and company PAN | Low | Feed CV-11, BR-04 and the vintage check, all outside the PoC tests | Evaluation |
| S-16 | Two lenders are one when their first significant word matches; there is no alias list | Low | Medium or Low: the PoC takes Critical and High only | v1 B-23, B-24; G-17; page §5.2.8 |
| S-20 | Bureau facility status (closed, written off, settled) is read but ignored, so loans closed years ago fail OB-01 | Low | Medium or Low: the PoC takes Critical and High only | v1 B-41 |
| S-21 | ID-04 takes every related party in the bureau report as a promoter | Low | Medium or Low: the PoC takes Critical and High only | v1 B-31 |
| F-27 | Days past due and asset class are read once for the borrower, not per loan | Low | Not blocking: Story B6.5 raises the overdue from each facility's overdue amount | Page CV-19, §5.2.10 |

Edge cases for after the PoC (financial-year start, declared turnover year, partial months, DIN format) remain in Section 7.

## 4. Recommended solution

### 4.1 Design principles

1. Each decision (type, period, table, line, unit) goes through a ladder of methods, cheapest first: exact keyword, fuzzy keyword, structure (position, typography, column alignment), the model with the page's own lines, and finally a person. Each answer records which rung produced it.
2. Keyword lists, headings, line wordings and units live in configuration. The code holds one scorer, one fuzzy matcher and one table reader for every type.
3. A statement is accepted when its own figures add up: mapped lines sum to the printed totals, a bank statement's balance chain holds, and GST tax matches the rates applied to the taxable value. A reading that does not tie out goes to the next rung or to a person.
4. An unknown unit, period, account or line is reported as unknown, with a reason. Nothing is set to rupees, 31 March or nil by default.
5. The model may locate and structure content, but every number it returns is checked against its line and page, as today.

### 4.2 Part A recommendations

| ID | Change | Detail | Gaps | Plan |
|---|---|---|---|---|
| RA-1 | Table-structure fallback on-premises | When the keyword header (Epic 5) fails, run a table-structure model on the page region (PaddleOCR's table recognition, on the same on-premises engine), then the vision model if that also fails. Each cell is still verified against the OCR words, and the table is accepted only when its totals tie out. | A-02, A-28 | New Stories 5.7, 5.8 |
| RA-2 | Complete type list | Add provisional and projected financial statements, CMA data, stock statements, GSTR-9, Form 26AS, the ITR acknowledgement, partnership deed and Udyam registration. Map provisional and projected types to the spread's existing columns in configuration. | A-10 | New Story 1.10 |
| RA-3 | Identifier candidates with checksum | Search PAN, GSTIN, CIN and IFSC with a configured OCR confusion map (0/O, 1/l/I, 5/S, 8/B), used for matching only. Accept a corrected GSTIN only when its check digit holds, and a corrected PAN only when it agrees with the PAN inside a GSTIN on the same document. Flag every correction for review. | A-24 | New Story 2.6 |
| RA-4 | Tolerant evidence check for model values | Compare numbers by their digits and sign, dates by their parsed value, and text by a fuzzy ratio above a configured threshold. The value kept is always the printed text. | A-22 | New Story 6.6 |
| RA-5 | Model page selection by score | Choose the pages the model reads with the keyword scorer, taking the pages that score highest for the pending fields, in place of one layout regex per type. | A-23 | New Story 6.7 |
| RA-6 | Bank and GST tables by role | Describe bank statement columns by role (transaction date, value date, narration, reference, debit, credit, signed amount with a Dr/Cr marker, balance), each with a heading list, so one reader serves every bank. Do the same for GST tables (taxable value, IGST, CGST, SGST, cess), anchored on the return's table numbers 3.1, 4 and 6.1. | A-29, A-30 | New Stories 5.10, 5.11 |
| RA-7 | Number parsing for Indian statements | Accept a trailing minus, Dr. and Cr. as prefix or suffix, Nil, blank and dash as nil, and digits split by OCR spaces when the gap is smaller than the column gap. Use the same parser in the engine, so bracketed negatives survive. | A-31, B-21 | Extends Story 5.4 |
| RA-8 | Line mapping with section context | Map each printed row to a canonical line by its wording list, its section (equity, non-current liabilities, current liabilities, non-current assets, current assets, income, expenses) and its position relative to subtotals. | A-35, B-22 | New Story 5.12 |
| RA-9 | Tie-out of the mapping | After mapping, the canonical lines of each section must add up to the printed section totals and grand totals within the rounding allowance. A difference names the unmapped or mismapped rows and becomes a review item; the spread shows the difference. | A-38 | New Story 5.13 |
| RA-10 | Derived figures corrected | Include current investments in `current_assets` and state in the definition how EBITDA treats exceptional items. | A-36 | Extends Story 1.7 |
| RA-11 | Variant generator for tests | Extend the document generator to produce variants of one statement: reworded titles and lines, reordered and renamed columns, different units and numbering. Each variant must read the same figures. | All | Testing plan |

### 4.3 Part B recommendations

**(v2)** Rewritten for the PoC gaps in 3.2.4 and 3.2.5 and the Must and Should values in 3.2.3. Where a value has no gap of its own (it is not built at all, or the gap was removed as a restatement of it), the value is listed instead. RB-6 (tolerances agreed with credit) and the legal-name part of RB-9 left with S-09 and S-19; RB-7, RB-11, RB-12 and RB-13, and the Medium and Low parts of RB-8, RB-9 and RB-14, left when the plan was narrowed to Critical and High items. Numbers are not reused. Changes that Part A delivers (bank and GST tables by role, units, number forms, line mapping, identifier candidates) are in Section 4.2 and are not repeated here.

| ID | Change | Detail | Gaps and values | Plan |
|---|---|---|---|---|
| RB-1 | Contained errors | A failing evaluator records its own error on its check and the others still run; stale findings are not kept. | S-32 | Story B1.1 |
| RB-2 | Scored against RBL's record | Findings are matched to RBL's recorded discrepancies to give C4 and C5 per check. A dismissal carries a reason category (document error, tolerance too tight, wrong match, already known), so false alarms can be counted. | S-33 | Stories B1.2, B1.3 |
| RB-3 | Inflow cleansing with a review band | Each credit category is marked business, not business or review. Unlabelled, review and "other" credits, including rows past the model's narration cap, are shown as a band beside the figure instead of counting as business; above a configured share the check is incomplete. | CV-08, CV-30 | Stories B2.1, B2.2 |
| RB-4 | Transaction classification fixes | The counterparty is found on either side of the cue word; own-account transfers are paired by amount and date across the case's accounts; bounce and return wordings are a configured list; an unmatched credit gets no label above the model threshold. | S-22 | Stories B2.3 to B2.5 |
| RB-5 | GST on the same basis as the bank | Required for CV-08 and CV-30. Add the output tax (IGST, CGST and SGST already read; cess once Part A Story 5.11 reads it) to the GST taxable value when it is compared with bank credits, and compare the bank as a band (the spec suggests 85% to 115%). The finding shows the raw and the adjusted figures. | S-08 | Stories B3.1, B3.2 |
| RB-8 | Accounts by evidence of ownership | Accounts come from statements and the declaration, matched by full number, or by last digits with IFSC or bank entity. A number in a narration alone is a counterparty. | S-17 | Story B4.3 |
| RB-9 | Current board | The current board comes from the audited statements' new `board_directors` and `director_changes` fields, not the memorandum's first directors. | F-19 | Story B4.5 |
| RB-10 | Periods, copies and revisions | Quarterly GST is compared with the bank months of each quarter, and the window is stated on the finding; statement files of one account are merged so overlapping rows count once; one copy per filing is kept, the latest by its filing section and dates; a decided finding whose evidence changes is reopened for a new decision, with the earlier decision kept in its history. | S-12, S-15, S-03, S-02 | Epic B5 |
| RB-14 | Overdues raised | An overdue, DPD, adverse asset class or suit filed in the bureau report is a finding naming the lender, with any returned instalments to that lender in the bank as evidence. | CV-19 | Story B6.5 |

## 5. Plan

The plan keeps the structure of the defined plan. Stories, scenarios and report lines marked **(added)** come from this review; stories it extends keep their number and carry an **Extended:** note. Everything else is the defined plan as written.

### 5.1 Part A: Classification and extraction generalisation plan

#### Implementation plan

Seven epics, built in order. Each epic ends with a sign-off against the testing plan. The old classifier stays available behind a configuration switch until Epic 3 passes. **(added)** The old table layouts stay available behind the same kind of switch until Epic 5 passes.

| Epic | Delivers |
|---|---|
| 1. Configuration | Keyword lists, table headings, line wordings, case-wide field list, starting thresholds. **(added)** Complete type list |
| 2. Keyword scorer | Keyword and fuzzy scoring by header, body and footer, in place of the regex signals. **(added)** Identifier candidates confirmed by check digit |
| 3. Page types | Categories, page types, gap fill, model fallback, several types per page |
| 4. Document identity | Each document's period (or account, or person) found, checked and split on |
| 5. Tables | Tables and statement lines found by keywords instead of exact headers. **(added)** Table-structure and model fallback, bank and GST tables by role, number forms, lines by section, tie-out |
| 6. Pending list and extra data | Case-wide fields filled from leftovers; extra data kept. **(added)** Tolerant evidence check, model page selection by score |
| 7. Completeness and finishing | Derived-field check, screen changes, clean-up, re-record |

#### Epic 1: Configuration

The engine is only as good as these lists, so they are drafted from real pages and reviewed type by type. Categories: Identity, Banking, Financials and Supporting.

- ☐ **Story 1.1 Map types to categories.** Every document type belongs to one of the four categories.
- ☐ **Story 1.2 Gather sample pages.** Collect pages of every type from the test documents and RBL cases.
- ☐ **Story 1.3 Suggest keywords.** A script lists phrases common on one type's pages and rare on others, by header, body and footer; today's patterns are converted to phrases as a second source.
- ☐ **Story 1.4 Review keyword lists.** For each type: title words, content words and warning words for look-alikes (such as "provisional" against "audited"), each with a weight.
- ☐ **Story 1.5 Table headings and line wordings.** The usual headings of each column of every table, and the usual wordings of every statement line.
- ☐ **Story 1.6 Where the period is printed.** For every type, where its period (or account, or person) appears and how it is written.
- ☐ **Story 1.7 Case-wide field list.** Raw fields with a hint each; derived fields with their inputs; fields both printed and calculated (such as profit after tax) marked. **Extended:** current assets include current investments, and the EBITDA definition states how exceptional items are treated.
- ☐ **Story 1.8 Starting values.** N pages, thresholds, header and footer bands, longest gap to fill, wrong letters allowed.
- ☐ **Story 1.9 Configuration check.** Every type has title words, no phrase is both keyword and warning word, every derived input exists.
- ☐ **Story 1.10 (added) Complete the type list.** Add provisional and projected financial statements, CMA data, stock statement, GSTR-9, Form 26AS, ITR acknowledgement, partnership deed and Udyam registration, each with its fields and category. Map provisional and projected types to the spread's columns in configuration instead of code.

Done when: the configuration is published as a new version and passes the check.

#### Epic 2: Keyword scorer

- ☐ **Story 2.1 Page zones.** Split each page into header, body and footer.
- ☐ **Story 2.2 Text normalising.** Fold case and punctuation and join words broken by a hyphen before matching.
- ☐ **Story 2.3 Fuzzy matching.** Near matches for longer phrases; exact matching for short words such as PAN and GST, which would otherwise match PAD or CST.
- ☐ **Story 2.4 Page scoring.** Weighted hits by zone, capped; a warning word in the title rules the type out.
- ☐ **Story 2.5 Replace the regex signals.** The classifier uses the new score; the PAN, GSTIN and CIN format checks stay.
- ☐ **Story 2.6 (added) Identifier candidates.** Search PAN, GSTIN, CIN and IFSC with a configured OCR confusion map; accept a corrected reading only when a check (GSTIN check digit, PAN inside the GSTIN) confirms it, and flag it for review.

Done when: scenarios 1 to 4 pass and the old tests still pass. **(added)** Scenario 22 passes.

#### Epic 3: Page types

- ☐ **Story 3.1 Categories.** Score categories on the first N pages, then the next N; keep every category that clears the threshold.
- ☐ **Story 3.2 Page types with fallback.** Type each page within the chosen categories; a page that does not place is tried against all types, and its category is added.
- ☐ **Story 3.3 Index and cover pages.** A page whose title matches many types is treated as an index, not as each type.
- ☐ **Story 3.4 Gap fill.** A page between two pages of the same type takes that type, up to the configured gap; no fill when the two ends disagree; never overrides a page the keywords placed.
- ☐ **Story 3.5 Continued tables.** A page that starts with an untitled table whose columns match the previous page's last table takes that page's type.
- ☐ **Story 3.6 Model fallback.** One call per unplaced page, with its tables and the full list of types; a warning word on the page overrides the model's choice; answers recorded.
- ☐ **Story 3.7 Several types per page.** A page takes every type whose title is on it; short tables that match nothing are left for Epic 6.
- ☐ **Story 3.8 Unclassified pages.** Pages still unplaced are kept with their three best guesses.
- ☐ **Story 3.9 Shared pages in the result.** A page may belong to two documents; the case engine and the Files tab are checked to accept it.

Done when: scenarios 5 to 11 pass and page typing on the RBL set is better than the baseline.

#### Epic 4: Document identity

A document typed correctly but without its year is of little use: checks across years, checklist items counted by year, and the spread all need it. The same holds for a GST return's month, a bank statement's account and period, and a KYC's person.

- ☐ **Story 4.1 Read the period from the document.** In order: title lines ("for the year ended 31 March 2026", "Assessment Year 2025-26"), header and footer, then the year columns of its tables.
- ☐ **Story 4.2 Period as a date range.** Keep a start and end date, so provisional, half-year and broken-period statements work.
- ☐ **Story 4.3 Model fallback for the period.** Ask the model from the document's own pages and check the answer on the page; never take a period from another document, the file name or the upload date.
- ☐ **Story 4.4 Conflicting periods.** When the title and the table columns disagree, flag the document for review.
- ☐ **Story 4.5 Split into documents.** Start a new document where the period, account or person changes; pages with none stay with the document before.
- ☐ **Story 4.6 Period not found.** Keep the document, mark it for a person to set; checks that need a year skip it and say why.

Done when: scenarios 12 to 15 pass.

#### Epic 5: Tables

- ☐ **Story 5.1 Header by keywords.** Find a table's header line as the line where most column headings match, fuzzily, instead of an exact pattern.
- ☐ **Story 5.2 Columns by keywords.** Anchor each column by its heading list; order year columns by the date in the heading, most recent first.
- ☐ **Story 5.3 Units.** Read "in lakhs" or "Rs. in crore" from the table caption or the page.
- ☐ **Story 5.4 Keep the row rules.** Where a row starts, lines to drop and bank statement balance repair stay; spreadsheets keep their cells; filed (XBRL) statements keep their line handling. **Extended:** number parsing accepts a trailing minus, Dr. and Cr. markers, Nil and digits split by OCR spaces; the engine uses the same parser, so bracketed negatives are kept.
- ☐ **Story 5.5 Statement lines by wording.** Find lines by their usual wordings, with numbering such as "(a)", "1." or "II." removed.
- ☐ **Story 5.6 Retire old layouts.** Delete an old layout only when the tests show the new path reads it as well.
- ☐ **Story 5.7 (added) Table-structure fallback.** When no header is found, run the on-premises table-structure model on the page region; every cell is checked against the OCR words.
- ☐ **Story 5.8 (added) Model fallback for tables.** When the structure model also fails, the model receives the page's lines and the table's column roles and returns rows with line ids; every number is verified on its line, and the table counts only when its totals tie out.
- ☐ **Story 5.10 (added) Bank statement columns by role.** Transaction date, value date, narration, reference, debit, credit, signed amount with a Dr/Cr marker, and balance, each with a heading list; one reader for every bank.
- ☐ **Story 5.11 (added) GST tables by role.** Taxable value, IGST, CGST, SGST and cess by heading list, anchored on the return's table numbers (3.1, 4, 6.1).
- ☐ **Story 5.12 (added) Lines with section context.** Each line in the wording list names its section. A printed row maps to a canonical line by its wording, its section and its place relative to subtotals; the first match no longer wins.
- ☐ **Story 5.13 (added) Tie-out of the mapping.** Mapped lines must add up to the printed section totals and grand totals within the rounding allowance; a difference names the rows and becomes a review item.

Story 5.9 from the earlier draft (page geometry) is now a future enhancement, so the numbering skips it.

Done when: scenarios 16 to 18 pass and no table read today is lost. **(added)** Scenarios 23 to 29 pass.

#### Epic 6: Pending list and extra data

- ☐ **Story 6.1 Pending list.** After each document is read, work out which case-wide fields are still empty.
- ☐ **Story 6.2 Fill from leftovers.** Ask the model for those fields from unclassified pages, short and unclaimed tables, and unclaimed rows; check each value on its page; never adjust a value to match another document.
- ☐ **Story 6.3 Fixed order.** Process files in upload order, then page order, so a rerun gives the same result.
- ☐ **Story 6.4 Extra data store.** Keep unclaimed rows as key-value pairs and unclaimed tables with a one-line description, each with its page.
- ☐ **Story 6.5 Assistant access.** The case summary and the assistant can read the extra data; nothing is shown on screen.
- ☐ **Story 6.6 (added) Tolerant evidence check.** A model value is matched to its line by digits and sign for numbers, parsed value for dates and a fuzzy ratio for text; the printed text is what is kept.
- ☐ **Story 6.7 (added) Model page selection by score.** The pages sent to the model are those the scorer rates highest for the pending fields, instead of one layout regex per type.

Done when: scenarios 19 and 20 pass. **(added)** Scenarios 30 and 31 pass.

#### Epic 7: Completeness and finishing

- ☐ **Story 7.1 Completeness check.** For each derived figure, list any missing raw input as a review item, without blocking the case.
- ☐ **Story 7.2 Files tab changes.** Show a shared page under both documents; let a person retype a page or set a missing period, recorded as corrections.
- ☐ **Story 7.3 Per-document checks.** Integrity checks and the mixed-content warning work per document instead of per file.
- ☐ **Story 7.4 Clean-up.** Move any remaining type-specific code into configuration.
- ☐ **Story 7.5 Re-record and check.** Re-record model answers and run every check.

Done when: scenario 21 passes and every check is green.

#### Testing plan

**Test sets (built alongside Epic 1)**

- **Generated documents:** built with our document generator, with the right answers known because we made them. They hold no real data, so they run in the automated checks on every change. **(added)** A variant generator produces, from one statement, reworded titles and lines, reordered and renamed columns, and different units and numbering; every variant must read the same figures.
- **RBL set:** about 20 real cases, covering every document type at least twice, every file that holds several documents, and some poor scans. They stay on the WSL machine and run locally at the end of each epic. **(added)** Include at least two banks' statement formats beyond today's, one quarterly GST filer, one Ind AS company and one proprietorship or partnership.
- **Marking up the RBL set:** today's engine drafts the answers and a person corrects them. Per page: its type(s). Per document: its period (or account, or person) and key fields. Per table: row count and three key lines (such as total assets). **(added)** Per statement: the unit.
- **Baseline:** today's engine is run on both sets first, so every epic is compared with it.

**Test levels**

| Level | What it checks | When |
|---|---|---|
| Unit tests | Scorer, fuzzy matching, zones, gap fill, the all-types fallback, period reading, header finding, pending list. **(added)** Identifier confusion map and check digit, number forms, line mapping by section, tie-out | Every change |
| Configuration check | Keyword lists, headings and the case-wide field list are complete and consistent | Every configuration change |
| Scenarios | The table below, on generated documents | Every change |
| RBL set | Real cases against their marked-up answers | End of each epic |
| Replay | The same file run twice gives the same result from recorded model answers | Every change |
| Existing tests | The current test suites and the browser tests still pass | Every change |
| Configuration-only fix | Adding a keyword fixes a missed page with no code change | Epics 2 and 3. **(added)** Also Epic 5: adding a heading or line wording fixes a missed table or line |
| **(added)** Variant set | Every generated variant reads the same figures as its original | Epics 2 and 5 |
| **(added)** Test cases for partly covered items | Section 6 of this review | Sign-off of the epic named in each case |

#### Scenarios

| # | Scenario | Expected | Epic |
|---|---|---|---|
| 1 | Reworded title ("Statement of Financial Position") | Typed as a balance sheet | 2 |
| 2 | Title only in the footer | Typed correctly | 2 |
| 3 | Scan errors: split words, 0 for O, spaced letters | Typed correctly | 2 |
| 4 | Look-alikes: provisional statements; "PAD" on a page with no PAN letter | Typed as provisional; not a PAN letter (needs Story 1.10) | 2 |
| 5 | Identity pages first, financial statements after page N | Both categories found; financial tables and fields read | 3 |
| 6 | Cover letter or index naming every document | Treated as an index, not as each type | 3 |
| 7 | Untitled middle page of a balance sheet | Takes its neighbours' type | 3 |
| 8 | Table continuing onto a page with no title | Same type as the page before | 3 |
| 9 | End of the balance sheet and start of profit and loss on one page | Both types; both tables read | 3 |
| 10 | A document of no known type | Unclassified page, kept, with its best guesses | 3 |
| 11 | A page only the model can place | Placed by the model; the same answer on replay | 3 |
| 12 | Two years of statements, twelve GST returns, or two bank accounts in one file | One document each, with its own period or account | 4 |
| 13 | Year printed only in the table's column headings | Period taken from the columns | 4 |
| 14 | No year anywhere on the document | Kept as "period not found"; year checks skip it and say why | 4 |
| 15 | Title says FY 2025-26, columns say FY 2024-25 | Flagged for review | 4 |
| 16 | Year columns headed "FY 2025-26" instead of "As at 31 March" | Current and previous year read correctly | 5 |
| 17 | Columns renamed, reordered, or an extra Notes column | Same figures read | 5 |
| 18 | Lines numbered "1.", "A" or not at all; "Equity share capital" for "Share capital" | Same lines found | 5 |
| 19 | Turnover printed only on an unclassified page | Filled from that page, with its page number | 6 |
| 20 | Goodwill line and an earnings-per-share table that match no field | Kept as extra data, the table with a description | 6 |
| 21 | No depreciation anywhere in the case | EBITDA flagged as missing an input; the case still opens | 7 |
| 22 **(added)** | GSTIN read by OCR with the letter O for a zero | Corrected candidate accepted on its check digit and flagged | 2 |
| 23 **(added)** | Statement of profit and loss in a layout no rule describes | Read by the structure or model fallback; totals tie out | 5 |
| 24 **(added)** | Bank statement with one Amount column and a Dr/Cr marker | Debits and credits read; balance chain holds | 5 |
| 25 **(added)** | GSTR-3B exported from accounting software instead of the portal | Taxable value and taxes read by column role | 5 |
| 26 **(added)** | Ind AS balance sheet with "Borrowings" under both non-current and current liabilities | Each mapped to its own line; section totals tie out | 5 |
| 27 **(added)** | Amounts printed "1,234-", "(12,345)", "Nil" and "1 23 456" | Each read as the right signed amount | 5 |
| 28 **(added)** | One row mapped to the wrong line on a balance sheet whose printed totals agree | Tie-out fails, names the row and raises a review item | 5 |
| 29 **(added)** | Company holding current investments | Current assets include them; current ratio correct | 5 |
| 30 **(added)** | Model reports "123456" for a figure printed "1,23,456" | Value accepted against its line; printed text kept | 6 |
| 31 **(added)** | Bank statement with no "Statement Summary" page | Model reads the pages that score highest for the pending fields | 6 |

#### What each epic reports

- Pages typed correctly, typed wrongly and left unclassified, per document type
- Documents with their period found, flagged or missing
- Tables found, and key lines read correctly
- Key fields read correctly, per document type
- Model calls per file
- Each figure next to the baseline and the previous epic
- **(added)** Tables found per rung (keywords, structure model, model) and tables that tie out

### 5.2 Part B: Cross-verification plan for the PoC

#### Implementation plan

**(v2)** Six epics, scoped to the PoC gaps in 3.2.4 and 3.2.5 and the Must and Should values in 3.2.3; a value is listed where it has no gap of its own. Stories B3.3 (tolerances agreed with credit) and B4.4 (legal-name forms) and scenario B14 left with S-09 and S-19; Stories B4.1, B4.2, B4.6 and B6.1 to B6.4, and scenarios B10 to B12, B16 and B21 to B24, left with the Medium and Low items. Numbers are not reused, so references hold. Fields that Part A delivers are not rebuilt here; each story names the Part A story it relies on. The field in 3.2.4 (F-19) is added by Story B4.5, with a hint for the model, a test, and an entry in the document type catalogue (`config/ingestion/document_types.json`) and the extraction rules (`config/ingestion/fields.yaml`). Epics B1 to B4 and Story B5.3 need nothing from Part A and can start at once; Stories B5.1, B5.2 and B5.4 are built after Part A Epic 4 (periods, one statement per account) and Stories 5.10 and 5.11 (bank and GST tables by role). Each epic ends with a sign-off against the testing plan.

Before any fix, today's engine is run on the RBL set as a baseline and each gap is counted by how often it occurs, per test. A Should gap that is frequent there becomes a Must, and a Must gap that never occurs moves down. A Medium or Low item in 3.2.6 that the baseline shows often is brought back into the plan.

| Epic | Delivers | Gaps and values |
|---|---|---|
| B1. Findings and scoring | Contained errors, findings scored against RBL's record, dismissal reasons | S-32, S-33 |
| B2. Bank turnover | Inflow categories with a review band, counterparties, own-account pairing, return wordings | S-22; CV-08, CV-30 |
| B3. Basis and tolerances | GST compared on the bank's basis (CV-08, CV-30), bank band | S-08 |
| B4. Entity matching | Accounts by ownership, the current board | S-17, F-19 |
| B5. Periods, copies and revisions | De-duplication, one copy per filing, decided findings reopened when a revised document changes their evidence, quarterly GST against the bank | S-15, S-03, S-02, S-12 |
| B6. Remaining checks and findings | Overdues with other lenders | CV-19 |

#### Epic B1: Findings and scoring

- ☐ **Story B1.1 Contained errors.** An evaluator error is recorded on its own check with the error; the others still run and stale findings are not kept (S-32).
- ☐ **Story B1.2 Discrepancy scoring.** Findings are matched to RBL's recorded discrepancies for each case; the scorecard gives C4 and C5 per test (S-33).
- ☐ **Story B1.3 Dismissal reasons.** A dismissal records a reason category beside its comment, and the rates are reported per check (S-33).
- ☐ **Story B1.4 Screen changes.** The cross-verification board shows, where adjusted, the raw and adjusted figures, the copy of each filing used, and a finding reopened by a revised document with what changed.

Done when: scenarios B1 and B2 pass.

#### Epic B2: Bank turnover

Works on today's transactions; RBL's own statement layouts arrive through Part A Story 5.10.

- ☐ **Story B2.1 Inflow categories.** Each credit category is business, not business or review, in configuration; promoter funding, interest, tax refunds and other credits are not business (CV-08, CV-30).
- ☐ **Story B2.2 Review band.** Unlabelled and review credits, including rows past the model's narration cap, are shown as a band beside the bank figure; above a configured share the check is incomplete, with the count and amount (CV-08, CV-30).
- ☐ **Story B2.3 Counterparties.** The lender or counterparty is found on either side of the cue word ("EMI 12/36 HDFC BANK", "ACH D- BAJAJFIN") (S-22).
- ☐ **Story B2.4 Own-account transfers.** Paired by amount and date across the case's accounts, whatever the narration says (S-22).
- ☐ **Story B2.5 Returns and default labels.** Bounce and return wordings ("I/W CHQ RTN", "ECS RTN", "NACH RTN CHGS") in a configured list; an unmatched credit gets no label above the model threshold (S-22).

Done when: scenarios B3 to B7 pass.

#### Epic B3: Basis and tolerances

- ☐ **Story B3.1 GST on the bank's basis.** Required for CV-08 and CV-30. For comparisons with bank credits, the output tax (IGST, CGST and SGST, already read from Table 3.1, and cess, which Part A Story 5.11 reads; it is not emitted today) is added to the taxable value; the finding shows the raw and the adjusted figures (S-08).
- ☐ **Story B3.2 Bank band.** GST and audited turnover against the bank are compared as a band (the spec suggests 85% to 115%) instead of 1% (S-08).

Done when: scenarios B8 and B9 pass.

#### Epic B4: Entity matching

Accounts and directors are matched by rules, not the model; a miss found on the RBL set is fixed in configuration where it can be.

- ☐ **Story B4.3 Accounts by ownership.** Accounts come from statements and the declaration, matched by full number, or by last digits with IFSC or bank entity; a number in a narration alone is a counterparty. Splitting a file by account is Part A Story 4.5 (S-17).
- ☐ **Story B4.5 Current board.** Adds `board_directors` and `director_changes` to the audited statements, and ID-08 takes the current board from them instead of the memorandum's first directors (F-19).

Done when: scenarios B13 and B15 pass.

#### Epic B5: Periods, copies and revisions

Stories B5.1, B5.2 and B5.4 are built after Part A Stories 4.1, 4.2, 4.5, 5.10 and 5.11, which deliver each document's period, one statement per account, and bank and GST tables by role. Story B5.3 needs nothing from Part A and can start at once.

- ☐ **Story B5.1 De-duplication.** Statement files of one account are merged; rows matching on date, amount, reference and balance count once (S-15).
- ☐ **Story B5.2 One copy per filing.** When an original and a revision are both on file, every check uses the latest, chosen from what Part A already reads (the ITR's filing section and filing date, the GSTR-3B's ARN date); the finding names the copy used (S-03).
- ☐ **Story B5.3 Decisions reopen on new evidence.** When a run finds that the evidence behind a decided finding has changed (a revised document, a corrected value), the finding is reopened for a new decision and shows what changed; the earlier decision and its comment stay in the decision log. A finding whose evidence is unchanged keeps its decision (S-02).
- ☐ **Story B5.4 Quarterly GST.** A quarterly GST return is compared with the bank months of its quarter, and the annual figure with the four quarters summed; the window is stated on the finding. Months missing from the file are left to the document checklist (S-12).

Done when: scenarios B17 to B20 pass.

#### Epic B6: Remaining checks and findings

- ☐ **Story B6.5 Overdues with other lenders.** An overdue, DPD, adverse asset class or suit filed on any bureau facility is a finding naming the lender; returned instalments to that lender in the bank are shown as evidence. Each facility's overdue amount raises the finding; days past due and asset class per loan wait for F-27 (3.2.6). Passes the facility status, `dpd_asset_class` and `suit_filed_wilful_default` to the checks (CV-19).

Done when: scenario B25 passes, and findings on the RBL set match or improve on the baseline.

#### Testing plan

**Test sets (built alongside Epic B1)**

- **Generated cases:** complete cases from the document generator with known differences planted (a turnover gap, a quarterly GST filer, a duplicate statement, a revised return, a revised return after a decision, a resigned first director, a bureau report with an overdue facility), run on every change.
- **RBL set:** the Part A cases, with their cross-verification marked up: per case, the expected outcome of each check, the expected entities (lenders, accounts, persons) and RBL's recorded discrepancies for scoring.
- **Baseline:** today's engine is run on both sets first, so every epic is compared with it, and the gaps are counted by how often they occur.

**Test levels**

| Level | What it checks | When |
|---|---|---|
| Unit tests | Contained errors, inflow categories and the review band, counterparties, own-account pairing, GST basis and the bank band, account resolution, the current board, de-duplication, copy choice, reopening decided findings, quarterly windows | Every change |
| Field tests | The field added in 3.2.4 (F-19) read from generated documents and the RBL set, with and without the model; null when not printed | Every change |
| Configuration check | The bank band, inflow categories and return wordings complete and consistent | Every configuration change |
| Scenarios | The table below, on generated cases | Every change |
| RBL set | Real cases against their marked-up findings and RBL's recorded discrepancies (C4, C5) | End of each epic |
| Replay | The same case run twice gives the same findings from recorded model answers | Every change |
| Existing tests | Current test suites and browser tests still pass | Every change |
| Configuration-only fix | Adding a narration wording fixes a missed match with no code change | Epic B2 |

#### Scenarios

| # | Scenario | Expected | Epic |
|---|---|---|---|
| B1 | One fact malformed | That check records its error; every other check runs; no stale findings are kept | B1 |
| B2 | A case with RBL's recorded discrepancies | Scorecard shows each discrepancy found or missed, and each flag accepted or dismissed with its reason | B1 |
| B3 | Promoter funding and an income-tax refund credited in the year | Not counted as business credits | B2 |
| B4 | 20% of credits unlabelled | Shown as a review band beside the bank figure; the check is incomplete above the configured share | B2 |
| B5 | "EMI 12/36 HDFC BANK" and "ACH D- BAJAJFIN-XXXX" monthly | Two obligations with their lenders | B2 |
| B6 | RTGS between the borrower's two accounts with a bare reference | Paired as an own transfer; not inflow | B2 |
| B7 | "I/W CHQ RTN" and "NACH RTN CHGS" | Counted as returns | B2 |
| B8 | Bank credits 18% above GST taxable value at an 18% rate | Within the band after the output tax is added; raw and adjusted shown | B3 |
| B9 | Bank credits 30% above audited and GST turnover | Outside the band | B3 |
| B13 | Supplier account number in a NEFT narration; "SBI 4521" against "State Bank of India 4521" | Supplier account is a counterparty; one account | B4 |
| B15 | A first director who has resigned; a current director outside the memorandum | The resigned director does not fail ID-08; the current director is checked | B4 |
| B17 | A 6-month and a 12-month statement of the same account | Overlapping rows counted once | B5 |
| B18 | An original and a revised GSTR-3B for the same quarter | The revised return is used by every check and named | B5 |
| B19 | An officer accepts a turnover finding; a revised GSTR-3B with another figure is then added | The finding is reopened with what changed; the earlier decision stays in the log; a finding whose evidence did not change keeps its decision | B5 |
| B20 | Quarterly GST returns and 12 bank months of the same financial year | GST and bank compared quarter by quarter and for the year; window stated | B5 |
| B25 | Bureau shows an overdue amount on one of two declared term loans with the same lender; two instalments to that lender returned in the bank | Overdue finding naming the lender and the facility with the overdue amount, with the returns as evidence | B6 |

#### What each epic reports

- Findings per check: pass, outside tolerance, incomplete, not applicable, error
- C4 and C5 per test (TC-22 to TC-25), against the baseline
- Entities resolved correctly: lenders, accounts, persons
- Bank credits by band: business, not business, review, unlabelled
- Findings reopened by a revised document
- Model calls per case
- Each figure next to the baseline and the previous epic

#### After the PoC

The gaps in 3.2.6 go to the production plan, including S-04 (GSTINs in more than one state), S-06 (model labels across a publish) and the Medium and Low items moved there when the PoC plan was narrowed to Critical and High. The v1 plan's check catalogue in configuration, generic comparison engine with further basis adjustments and tolerance bands, and the link from cross-checks to the policy norms belong there.

## 6. Test cases for partly covered items

The defined plan covers these gaps in part. The team completes them within the named stories, and each test case checks the part the story does not yet state. They run on generated documents and, where the RBL set holds a matching case, on that case too.

| TC | Gap | Plan story | Test input | Expected result | Severity |
|---|---|---|---|---|---|
| TC-01 | A-07: the title zone is the first six text lines by count; position, font size and the footer are not used (`classify.py:45`; `signals.yaml:27`) | 2.1 | Letterhead with a seven-line address block and the title on line 8, printed larger and bold | Title found in the title zone; page typed correctly | Medium |
| TC-02 | A-08: one warning word anywhere in the body rules a type out (`signals.yaml:116-120`) | 1.4, 2.4 | Audited report whose notes mention "unaudited quarterly results" and "provisional tax" | Typed as audited statements; the body mention lowers the score only | Medium |
| TC-03 | A-11: categories in configuration differ from the plan's four; GSTR-3B sits under `banking_operations` and GSTR-1 under `supporting`, and the second pass searches only within a category (`document_types.json:690, 833`; `siblings.py:59-63`) | 1.1 | One file holding a GSTR-3B and a GSTR-1 | Both returns found; both types in the same category | High |
| TC-04 | A-16: bank statements have no split rule (`signals.yaml:201-216`) | 4.5 | One file with a current account and a cash credit account; one statement with no printed period | Two statements, the balance chain restarting at the second; the missing period taken from the first and last transaction dates and marked as derived | High |
| TC-05 | A-18: the GST period is read only as a three-letter month or a range such as "Apr-Jun" (`fields.yaml:292, 375`) | 4.1, 4.2 | GSTR-3B returns headed "April", "Quarter 1 (Apr-Jun)", "Q1" and "042025" | Each return has its own date range; the sample case's quarterly returns are read | High |
| TC-06 | A-25 and B-19: the unit comes from three patterns, and an unknown or absent unit is read as rupees with no warning (`fields.yaml:139`; `engine/statements.py:74-84`) | 5.3 | Statements in "(Rs. '000)", "₹ in 000s" and "Amount in Rs. Lacs"; a unit printed only in the notes; no unit at all; "Rs. '000" in one year and rupees in the next | Each year scaled by its own unit; an unknown or missing unit becomes a review item; scaled revenue compared with ITR and GST turnover to flag a likely unit error | High |
| TC-07 | A-32: tables continue across pages only in the XBRL layouts (`fields.yaml:169, 215, 239`; `tables.py:167`) | 3.5 | Schedule III balance sheet running onto a second page with a repeated header | Rows of both pages read once; the repeated header skipped | Medium |
| TC-08 | A-34: only Schedule III wordings are mapped (`config/statements.yaml:21-58`) | 1.5, 5.5 | Ind AS balance sheet ("Other equity", "Financial liabilities: Borrowings", "Bank balances other than cash"); proprietorship accounts ("Capital account", "Sundry debtors", "Sundry creditors", "Sales", trading account "Gross profit") | Every line mapped to its canonical line | High |
| TC-09 | A-37: only two lines may be absent and read as nil, so a missing finance-cost row stops EBITDA (`config/statements.yaml:61`) | 7.1 | Debt-free company with no finance-cost row | Finance cost taken as nil only when the profit and loss statement is read in full and ties out; EBITDA, DSCR and interest cover shown | Medium |
| TC-10 | A-40: identifier formats, the model agreement weight, month names, unit words and the spread basis map remain in code (`identifiers.py:8-18`, `score.py:13`, `normalise.py:11-13`, `statements.py:74`, `spread.py:43`) | 7.4 | Add a unit word and a provisional spread basis through configuration only | Both take effect with no code change | Low |
| TC-11 | A-41: no run shows which rules, layouts or aliases matched nothing (`pipeline.py:224`) | Epic reports | A batch containing a heading wording the configuration does not hold | The run record lists, per type, the keywords, headings and line wordings that matched nothing | Medium |

## 7. Future enhancements

These items are real but unlikely to matter on PoC cases, or are better judged once RBL's documents are in hand. They are kept for review after the PoC.

| ID | Item | Code location | Suggested approach |
|---|---|---|---|
| A-01 | Skew, blur and shadow are measured but not corrected before OCR, and rotation is not detected | `stages/read.py:122-127`; `stages/route.py:25` | Detect rotation (0, 90, 180, 270) and skew from the page image and correct both before OCR; record the correction on the page |
| A-03 | Line and column geometry are fixed constants (3 pt line tolerance, 12 pt column gap) | `config/ingestion/routing.yaml:7-9`; `pageindex.py` | Scale both to each page's median word height and character width, with the configured values as bounds |
| A-04 | A page uses either its text layer or OCR, so a scanned image inside a digital page is lost | `stages/read.py:64-69` | OCR the image regions of digital pages and merge the words |
| A-17 | When a page names two key values, the instance takes the alphabetically first | `instances.py:63-66` | Prefer the title over the columns and the latest date in a heading, and record the choice |
| A-21 | A label alias must start a line, with the value on the same or next line; model-first types already avoid this | `stages/extract/fields.py:40-67` | Also look in the cell below and to the right of the label |
| B-07 | Bank conduct metrics name transaction categories in code | `bank_conduct.py:25-28, 130-145, 182, 193` | The configuration check confirms that every category a metric names exists |
| B-13 | April to March is fixed in several places, although `alignment.yaml` holds a start month | `util.py:97-117, 156-190`; `completeness.py:315`; `facts.py:647` | Read the financial-year start from configuration everywhere, for companies with a December year end |
| B-14 | Declared turnover is always placed on the latest financial year ended before the case date | `facts.py:972-983` | Keep the year or run-rate the message states; with none stated, ask a person |
| B-15 | Partial months count as fully covered | `facts.py:713-719` | Pro-rate partial months or mark them partial |
| B-32 | DIN compared without leading zeros; the individual-PAN test assumes one masking form; CIN class rules are fixed | `crosschecks.py:80-88, 509-517, 629-637` | Normalise DIN to eight digits; configure masking forms and CIN classes |
| B-44 | No model help for entity resolution, line mapping or periods in the engine, and no model explanation of a difference | `facts.py`, `crosschecks.py` | The model proposes whether two names are one entity and drafts an explanation of a failed check from both sides' pages; a person decides and the outcome never changes on the model's word |
| B-48 | Findings carry no confidence, and evidence lists are cut short | `contracts/appraisal.py:171`; `contracts/facts.py:12`; `crosschecks.py:206, 213, 754, 893-896` | Show how each side was obtained (read, model, person), its lowest confidence and match score, and every source page |

## 8. Target workflow

The editable diagrams are in `CreditIQ-Data Pipeline Target-Workflow.drawio`, beside this document. Open it in draw.io (desktop) or diagrams.net. It has three pages:

1. Target workflow: upload to credit memo in six lanes (intake and reading, page typing, document identity, fields and tables, cross-verification, review and outputs). Each lane reads left to right, and an arrow from its last step leads to the first step of the next lane.
2. Table and line ladder: the three rungs that find a table (keyword header, table-structure model, model with line ids), then columns, units, number forms, lines by wording and section, and the tie-out.
3. Cross-verification: facts, bank transactions and the entity register run in three rows into the comparison engine, then to the outcomes and the review queue.

Colours: blue is kept from today, green is the defined plan, orange is added by this review, purple hexagons are model steps (recorded, and checked on the page), grey cylinders are stores, red is a review item for a person.

A text version of page 1:

```mermaid
flowchart LR
  subgraph R["1. Intake and reading"]
    U[Upload] --> Q[Quality gate and file integrity] --> RD[Read pages: text layer, PaddleOCR or cells] --> PI[(Page index)]
  end
  subgraph T["2. Page typing"]
    Z[Page zones] --> N[Normalise and fuzzy match] --> S[Keyword scorer] --> C[Categories on first N, next N] --> PT[Type each page] --> MP{{Model per unplaced page}} --> UC[Unplaced pages with three guesses]
  end
  subgraph I["3. Document identity"]
    PR[Period as a date range] --> PM{{Model for the period}} --> SP[Split by period, account or person] --> IDC[Identifier candidates by check digit] --> CF[Conflicts and missing periods flagged]
  end
  subgraph E["4. Fields and tables"]
    MS[Model pages by score] --> F[Fields: rules, then model] --> TC[Tolerant evidence check] --> TB[Tables and lines, page 2] --> TO{Ties out?}
    TO -- yes --> PL[Pending list from leftovers] --> XD[(Extra data)]
    TO -- no --> RI[Review item]
  end
  subgraph X["5. Cross-verification"]
    FA[Facts with date range, unit, basis] --> AL[Overlap windows, coverage per account] --> ER[Entity register] --> TX[Bank transactions classified] --> CE[Comparison engine] --> OC[Pass, outside tolerance, could not check, not applicable]
  end
  subgraph O["6. Review and outputs"]
    CP[Completeness] --> RV[Review queue and Files tab] --> SPR[Spread, ratios, policy] --> CAM[Credit memo and assistant]
  end
  PI --> Z
  UC --> PR
  CF --> MS
  XD --> FA
  OC --> CP
```

## 9. Summary and priorities

### 9.1 Where each gap sits

| | In scope (Sections 3 to 5) | Test cases (Section 6) | Future (Section 7) | Closed by the defined plan (Appendix A) | Removed | Total |
|---|---|---|---|---|---|---|
| Part A | 12 (7 high, 5 medium) | 11 | 5 | 12 | 1 (A-14, placeholder thresholds) | 41 |
| Part B (v2) | 10 (2 critical, 8 high) | | 7 (Section 7), and 37 deferred until after the PoC (Section 3.2.6), 8 of them Medium and Low items moved out of the PoC plan | 7 v1 gaps closed by Part A stories: B-12, B-19, B-20, B-21, B-22, B-27, B-39 (Section 3.2) | 8 on review: S-01 (incomplete data, raised by the document checklist), S-37; S-12 narrowed to quarterly GST; on second review S-05, S-25, S-43, S-44 (planned against their CV values and stories), S-09, S-19 (out of the PoC plan) | 69 |

### 9.2 Priorities

The defined Part A plan is sound and should go ahead in its order. These additions have the most effect, in the order they pay back:

1. The GST basis adjustment and the bank band (Stories B3.1, B3.2, gap S-08), required for CV-08 and CV-30. At 1% with no GST added, almost every GST-registered borrower fails GST against bank, and the finding tells credit nothing.
2. Table fallback and tie-out (Stories 5.7, 5.8, 5.13). Without a fallback an unseen layout loses the whole statement, and without a tie-out a wrong mapping passes unnoticed.
3. Bank and GST tables by role (Stories 5.10, 5.11), with quarterly GST against the bank (Story B5.4, gap S-12). Every bank and GST check rests on them, and the sample case files GST quarterly, so none of its GST and bank checks can run today.
4. Revised documents (Stories B5.2, B5.3, gaps S-03, S-02). A revised return must replace the original in every check, and a finding already decided must reopen when the revision changes its evidence.
5. Scoring against RBL's record (Stories B1.2, B1.3, gap S-33). Without it C4 and C5 cannot be measured.
6. Account matching (Story B4.3, gap S-17). The last-four-digit account rule gives both false passes and false fails on TC-24.

Of the test cases, TC-06 (units) matters most. A missed unit puts every figure out by a factor of 1,000 or 100,000 and fails every turnover check.

### 9.3 Dependencies between the parts

| Part B needs | From Part A |
|---|---|
| Accounts by ownership (B4.3), de-duplication (B5.1) | Split by account (4.5), test case TC-04 |
| Bank turnover and de-duplication (Epic B2, B5.1) | Bank statement columns by role (5.10) |
| One copy per filing (B5.2) | Period reading (4.1), period as a date range (4.2) |
| Quarterly GST against the bank (B5.4) | Period as a date range (4.2), GST tables by role (5.11), test case TC-05 |
| GST on the bank's basis (B3.1) | GST tables by role (5.11), test case TC-05 |
| Turnover (Epic B3) | Lines by wording and section (5.5, 5.12), tie-out (5.13) |
| Amounts in rupees (every check) | Units (5.3), number forms (5.4), test case TC-06 |

## Appendix A. Gaps the defined plan already closes

These were confirmed in the code and need no addition to the plan.

| ID | Gap | Code location | Plan |
|---|---|---|---|
| A-05 | The file is typed as one type from its first 20 non-blank pages joined together | `stages/classify.py:42-46, 70-80` | Epic 3 |
| A-06 | Every signal is a regex, and a type is eligible only when every required regex matches | `classify.py:53-67`; `signals.yaml:37-216` | Epic 2 |
| A-09 | Normalising does not handle OCR confusions, spaced letters or hyphen-broken words | `classify.py:21-30` | Stories 2.2, 2.3 |
| A-12 | The model classification call sees only the first 6,000 characters of the file | `classify.py:166-186`; `llm.yaml:26` | Story 3.6 |
| A-13 | Pages of another type are flagged as mixed content but not split out | `classify.py:189-199`; `pipeline.py:235-238` | Stories 3.7, 3.9 |
| A-15 | Two years of statements are split by one "year ended" or "as at" pattern | `signals.yaml:126-131`; `instances.py:26-31` | Stories 4.1, 4.5 |
| A-19 | Every period is converted to a 31 March year end | `engine/util.py:167-189`; `engine/statements.py:224-227` | Story 4.2 |
| A-20 | The financial year of audited statements is read by patterns only, and the spread drops the document when none matches | `fields.yaml:112`; `engine/spread.py:86-89` | Stories 4.3, 4.6 |
| A-26 | Each statement table is found by exact header regexes, one block per sample layout | `fields.yaml:147-248` | Stories 5.1, 5.2 |
| A-27 | A column is anchored by one word of its heading, and the current year is assumed to come first | `tables.py:57-76`; `fields.yaml:154-155` | Story 5.2 |
| A-33 | Each canonical line is one anchored regex with a fixed numbering form | `config/statements.yaml:15-58` | Story 5.5 |
| A-39 | Rows that match no canonical line are dropped from the canonical view | `engine/statements.py:153-163` | Stories 6.4, 6.5 |
