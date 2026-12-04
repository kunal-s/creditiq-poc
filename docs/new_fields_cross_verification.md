# New fields for cross-verification

What has to be read, or supplied, so that the cross-verification checks can be built

| | |
|---|---|
| Date | 23 November 2026 |
| Code reviewed | Branch `dev` at commit `f9e3b8d`: `config/ingestion/fields.yaml`, `config/statements.yaml`, `config/txn_classification.yaml`, `engine/facts.py`, `engine/reference.py` |
| Companion | `CreditIQ-Classification-Extraction-CrossVerification-Review_v2.md` (gap IDs, stories and PoC marks used here) and the financial metrics page ("Company Financials Metrics and Ratios", CV-01 to CV-31) |
| PoC | Must and Should as in the review (3.2). Items marked After are listed for the production plan. |

## 1. Summary

Each of the 22 values the metrics page lists as not fully built was checked field by field against the extraction configuration and the facts the checks are given.

- **For the PoC (Must and Should), seven document fields are missing and two inputs must come from RBL.** Five are already gaps in the review (F-19 and F-16, two fields each, and the RBL tolerances under S-09). Four are new: the GSTR-1 credit and debit notes (without them the GSTR-1 against GSTR-3B check raises false flags), the link from RBL's recorded discrepancies to a check, per-facility days past due, and the GSTR-3B cess.
- **After the PoC, eight more groups of fields are needed**, all for values outside the four PoC tests.
- **Most other values already have their fields read.** What they lack is the rule, and for nine of them the step that passes an already-read field to the checks (Section 4). That is engine work, not extraction.

| Group | Fields | Where the change is made |
|---|---|---|
| Document fields for the PoC | 7 (NF-01 to NF-07) | `config/ingestion/fields.yaml`, with a hint for the model and a test per field |
| Inputs from RBL for the PoC | 2 (NF-08, NF-09) | RBL's reference workbook and the published tolerances |
| Document fields after the PoC | 8 (NF-10 to NF-17) | `config/ingestion/fields.yaml`, and a new document type for projections |
| Read but not passed to the checks | 9 values (Section 4) | `engine/facts.py`, with the rule that uses them |

## 2. Fields needed for the PoC

### 2.1 Document fields

Ordered by severity.

| ID | Document | Field to add | Where | Needed by | Severity | PoC | Story | Why |
|---|---|---|---|---|---|---|---|---|
| NF-01 | Audited financial statements | `board_directors`: the directors who sign the balance sheet and the directors' report, one entry per person, name and DIN as printed | New field under `audited_financial_statements` (`fields.yaml:100`) | CV-05 (ID-08); CV-07 (BR-02) after the PoC; gap F-19 | High | Should (TC-22); Must if RBL's cases show it | B4.5 | Today the board is taken from the memorandum, which names only the first directors at incorporation. A director who resigned years ago fails ID-08, and a current director outside the memorandum is never checked. |
| NF-02 | Audited financial statements | `director_changes`: the appointments and cessations the directors' report lists for the year, each with name, DIN, change and date | New field under `audited_financial_statements` | Same as NF-01; gap F-19 | High | Should (TC-22) | B4.5 | Tells a resigned director from a missing one. The memorandum's `directors` field (`fields.yaml:32`) stays, as the first directors only. |
| NF-03 | GSTR-1 | Sections 9A (amended invoices), 9B (credit and debit notes, registered and unregistered) and 9C (amended notes), one row per section from its Total line, with `doc_type` kept so a credit note is told from a debit note | Extend the `outward_supplies` table, which stops at `^9A` today (`fields.yaml:404`), or add a table `amendments_and_notes` | CV-13; gap S-43 | Medium | Should (TC-23) | B6.4 | GSTR-1 is read gross of credit notes; GSTR-3B Table 3.1 is net of them. Without these sections any borrower who issues credit notes fails the comparison, which costs C5. |
| NF-04 | Sanction letter | `account_number` column in the `facilities` table: the loan or limit account of each facility, as printed; null when not printed | `sanction_letter` table `facilities` (`fields.yaml:497`) | CV-25, CV-26; gaps F-16, S-17, S-23 | Medium | Should (TC-24, C4) | B4.3 | An account named only in a sanction letter never enters the account set, so an undeclared account there is missed. |
| NF-05 | Commercial bureau report | `account_number` column in the `credit_facilities` table, as printed (often masked to the last digits); null when not printed | `commercial_bureau_report` table `credit_facilities` (`fields.yaml:522`) | CV-25, CV-26; gaps F-16, S-17 | Medium | Should (TC-24, C4) | B4.3 | As NF-04, for accounts the bureau reports. A masked number is matched by its last digits together with the lender. |
| NF-06 | Commercial bureau report | `dpd` and `asset_class` columns in the `credit_facilities` table, per facility, as printed | `commercial_bureau_report` table `credit_facilities` | CV-19; gap S-44 | Low | Should (TC-25) | B6.5 | Days past due and asset class are read once for the borrower, as free text (`dpd_asset_class`, `fields.yaml:518`). An overdue is still flagged from the per-facility `overdue` amount; per-facility DPD lets a returned instalment in the bank be matched to the right loan. |
| NF-07 | GSTR-3B | `cess` in Table 3.1: emit the column in the first layout (`emit: false` today, `fields.yaml:331`) and add it to the second layout, which has no cess column | `gstr_3b` table `outward_supplies` | CV-08, CV-30; gap S-08 | Low | Must (TC-23), as part of S-08 | B3.1 | The bank receives cess with the invoice, so the output tax added to the taxable value should include it. The effect is small: cess applies to a few goods only. Story B3.1 says cess is "already read"; it is not. |

### 2.2 Inputs from RBL

These are not read from a borrower's documents. Without them the PoC cannot be scored or tuned.

| ID | Input | What is needed | Where | Needed by | Severity | PoC | Story | Why |
|---|---|---|---|---|---|---|---|---|
| NF-08 | RBL's recorded discrepancies | Three columns added to the "Discrepancies" sheet of the reference workbook: the check it corresponds to (CV or rule ID), the value or values RBL recorded, and the documents involved | `engine/reference.py:49` (the sheet has Discrepancy, Area, Where in the record, Notes; it is imported and not compared) | C4 and C5 on every test; gap S-33 | High | Must (C4, C5) | B1.2 | Today a recorded discrepancy is free text. A finding can only be matched to it by hand, so C4 and C5 cannot be counted per check. |
| NF-09 | Tolerances and the absolute floor | Each tolerance the PoC checks use, and RBL's absolute rule (the smallest difference worth flagging) | `config/tolerances.yaml`, published with its source | Every turnover and obligation check; gap S-09 | Low | Should (C5) | B3.3 | Thresholds RBL has not approved decide what is flagged; until the floor is set, a small gap on a small borrower is flagged. |

## 3. Fields needed after the PoC

For values outside the four PoC tests. Kept here so they are not rediscovered.

| ID | Document | Field to add | Needed by | Severity | Note |
|---|---|---|---|---|---|
| NF-10 | Projections (new type) | The projections document type and its projected revenue | CV-09; gap S-28 | Medium | The type is added by Part A Story 1.10 |
| NF-11 | Audited financial statements | `current_tax` and `deferred_tax` as separate lines (only the total `tax_expense` is mapped, `statements.yaml:57`) | CV-11; gap F-23 | Low | Deferred tax is never paid, so only current tax can be compared with the tax return and the bank |
| NF-12 | Income tax return | `advance_tax`, `tds` and `self_assessment_tax` (only `tax_paid` and `tax_payable` are read, `fields.yaml:292`) | CV-11; gap F-23 | Low | Lets tax paid be matched to the tax payments in the bank |
| NF-13 | Board resolution for borrowing | `resolution_date` with a pattern and a hint. The field is declared (`fields.yaml:88`) with `llm: false` and no pattern, so it is never read | CV-31 (BR-04); gap F-24 | Low | The meeting date is read but is, rightly, not used in its place |
| NF-14 | Audited financial statements | `loans_from_directors` for the previous year as well, and directors kept apart from other related parties (the hint asks for "directors or related parties", current year only, `fields.yaml:128`) | CV-22 | Medium | The check compares the change in the year with promoter money in and out of the bank. Today the previous year exists only when last year's statements are also on file |
| NF-15 | Income tax return | The profit and loss and balance sheet schedules (F-17), and the full return asked for rather than the acknowledgement (F-18) | Gap S-29 (figures the policy norms rest on) | High | Policy is outside cross-verification's PoC tests |
| NF-16 | GSTR-1, audited statements | GSTR-1 recipient GSTIN (F-20); other operating revenue as its own line (F-21) | Gap S-11 (stock transfers, other operating income) | Medium | Refines the GST basis adjustment |
| NF-17 | Several | PAN in the audited statements and the GST registration type (F-15); bureau instalment and dates (F-22); date of incorporation outside the certificate and the company PAN (F-25) | ID-01 coverage, OB checks, vintage check | Low to Medium | As in the review's deferred list (3.2.6) |

## 4. Fields already read that do not reach the checks

No extraction change is needed. Each field is read today but `engine/facts.py` does not pass it to the checks, so the rule for the value must also add the fact it compares.

| CV | PoC | Read but not passed on | Read in |
|---|---|---|---|
| CV-02, CV-08, CV-30 | After (GSTR-1 left out, gap S-26) | GSTR-1 GSTIN and outward value; the checks use no GSTR-1 field | `fields.yaml:389` |
| CV-13 | Should | GSTR-1 outward value, IGST, CGST, SGST, cess per period | `fields.yaml:389` |
| CV-19 | Should | Bureau `dpd_asset_class`, `suit_filed_wilful_default`, and each facility's `status` (the `overdue` amount does reach the facts) | `fields.yaml:508-531` |
| CV-15 | Should | `current_maturities_of_long_term_debt`, `loans_from_directors` | `fields.yaml:125, 128` |
| CV-11 | After | `tax_expense` (used by the policy norms and the spread only); tax return `tax_paid`, `tax_payable` | `statements.yaml:57`; `fields.yaml:292` |
| CV-12 | After | GSTR-3B Table 6.1 `paid_cash`, `interest`, `late_fee` | `gstr_3b` table `tax_payment` |
| CV-20 | After | Sanction letter `interest_rate`; `finance_costs_term_loans` | `fields.yaml:497`; `fields.yaml:127` |
| CV-21 | After | Bank statement `sanctioned_limit`, `drawing_power`; `bank_working_capital_borrowings` | `bank_statement` fields; `fields.yaml:126` |
| CV-22 | After | `loans_from_directors` | `fields.yaml:128` |

The bank categories these checks need already exist, each with a classification rule: GST payment, income tax payment, loan instalment, loan interest, own-account transfers in and out, promoter funding and drawings, cheque returned and failed-debit reversal (`config/txn_classification.yaml`).

The remaining values (CV-16, CV-17, CV-18, CV-23, CV-24, CV-26, CV-27, CV-29) have every field read and passed on; only the rule is missing or switched off.

## 5. Points to watch

- **Model-only fields.** `current_maturities_of_long_term_debt`, `bank_working_capital_borrowings`, `finance_costs_term_loans` and `loans_from_directors` have no rule-based fallback. With no model, or a model that misses them, they are empty. CV-15 (Should) uses two of them.
- **Different dates for one balance.** For outstanding borrowings (CV-15) the books are at the year end, the bureau at its report date and the declaration at its own "as on" date. All three dates are read; the rule has to allow for repayments between them.
- **Revised GST returns.** A GSTR-3B cannot be revised; corrections go into a later period's return. Two GSTR-3B copies for one period are usually the same return filed twice, which the latest ARN date settles. A revised income tax return is identified by `filing_section` 139(5), which is read.
- **Changes to the extraction configuration** follow the review's Part A rules: each new field gets a hint for the model, is checked against its page, and is covered by a test document before it is relied on.
