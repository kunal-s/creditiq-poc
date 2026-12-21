# CreditIQ cross-verification review (PoC)

Field gaps and system gaps that matter for the PoC, what needs to be done, and how critical each one is

| | |
|---|---|
| Date | 23 November 2026 |
| Scope | Cross-verification only: the checks that compare one value across the documents that carry it (`config/crosschecks.yaml`, `engine/facts.py`, `engine/crosschecks.py`, `engine/xv.py`) and the fields they read (`config/ingestion/fields.yaml`, `config/statements.yaml`) |
| Inputs | The page "Company Financials Metrics and Ratios" (application side read on 21 October 2026): its cross-verification map CV-01 to CV-31, §5.2 "Checks between the documents", §5+ and §6.7. The codebase on branch `dev` at commit `f9e3b8d`. The FRD (requirements for alignment and cross-checks; tests TC-22 to TC-25; criteria C4 and C5). The review `CreditIQ-Classification-Extraction-CrossVerification-Review.md` |
| Not in scope | Policy norms and ratios; extraction accuracy; checks outside the PoC tests |

## 1. How to read this document

### 1.1 What counts as a gap for the PoC

The PoC judges cross-verification by four tests and two criteria (FRD, cross-checks requirement):

- TC-22 identity, TC-23 turnover, TC-24 bank accounts, TC-25 existing obligations;
- **C4:** at least 85% of the discrepancies in RBL's record are found;
- **C5:** at least 85% of the flags are accepted as valid.

A gap is kept here only when cross-verification itself is at fault and it moves C4 or C5 on those tests, or it would make the trial's results unreliable. Three kinds of gap were taken out (Section 6 lists each one, with where it belongs):

- **Extraction accuracy.** When a value is misread (one wrong digit in a PAN, a lost unit, a misplaced line), cross-verification is right to flag the documents as disagreeing. The fix belongs to extraction, not to the check.
- **Outside the PoC tests.** Checks the four tests do not ask for (policy figures, projections, income tax, switched-off board-resolution and restatement rules), and inputs only those checks need.
- **Production hardening.** Workflow and maintenance items that do not change a PoC result (reopening decisions, the link to policy, concurrency, templates, documentation).

IDs are kept from the first draft of this review so that references still hold; the numbers missing from Parts 1 and 2 are in Section 6.

### 1.2 Two parts

- **Part 1, field gaps (F-xx):** a value a PoC check needs never reaches it, because the document, table, line or period is not read at all.
- **Part 2, system gaps (S-xx):** the value is available, but the check, the matching or the tolerance is wrong or missing. A field that is extracted but not used is a system gap.

**Classification-Extraction layer.** Where a field gap is already closed by a Part A story of `CreditIQ-Classification-Extraction-CrossVerification-Review.md`, the last column says "Covered in the Classification-Extraction layer" with the gap and story. Cross-verification only has to be tested once that story is done. Where that review lists the same gap in its own cross-verification part, the reference is "also B-xx".

### 1.3 Marks

| Criticality | Meaning |
|---|---|
| Critical | A wrong result can reach the officer without anyone noticing |
| High | Many false or missed findings on ordinary cases |
| Medium | Wrong on some cases, or slows the review down |

| PoC | Meaning |
|---|---|
| Must | Moves C4 or C5 on TC-22 to TC-25, or keeps the trial's results stable |
| Should | Cheap, or helps when RBL's cases show it |

Other references: CV-xx is a value in the page's cross-verification map; ID-, TO-, TX-, BA- and OB- are rule ids in `config/crosschecks.yaml`; G-xx are the findings of the cross-verification evaluation of 23 November 2026; A-xx and B-xx are gaps in the Classification-Extraction review. Code locations are at `f9e3b8d`; where a row was taken from that review ("also B-xx"), the line may be a few lines off.

## 2. Where cross-verification stands

### 2.1 Summary

- **31 values** are in the page's cross-verification map. **15 are in the PoC tests**: identity (CV-01 to CV-06), turnover and tax return (CV-08, CV-10, CV-30), bank accounts (CV-25), obligations (CV-14 to CV-18).
- **What works:** rule metadata, tolerances and transaction categories are versioned configuration; every finding keeps its evidence on both sides; a decision needs a comment; "incomplete" names the missing document.
- **What stops the PoC from scoring well:**
  - the bank side is compared tax-exclusive at 1%, so most GST-registered borrowers fail (C5);
  - a missing reading can show as a pass or "not applicable" (C4);
  - lenders and accounts are matched loosely, both ways (C4 and C5);
  - quarterly GST and partial years leave turnover checks incomplete (C4);
  - the tolerances are not agreed with RBL (C5);
  - nothing scores the findings against RBL's record, so C4 and C5 cannot be measured.

### 2.2 The values in the PoC tests and their gaps

| CV | Value | Rule today | Status in the page | Test | Field gaps | System gaps |
|---|---|---|---|---|---|---|
| CV-01 | Company PAN | ID-01 | Implemented | TC-22 | | |
| CV-02 | GSTIN | ID-02 | Implemented differently: GSTR-1 left out | TC-22 | F-08 | S-04 |
| CV-03 | Legal name | ID-03 | Implemented | TC-22 | | S-19 |
| CV-04 | CIN | ID-05, ID-07 | Implemented | TC-22 | | |
| CV-05 | Promoters and directors | ID-04, ID-08, ID-09 | Implemented | TC-22 | F-19 | S-19, S-21 |
| CV-06 | Director identifiers | ID-06 | Implemented | TC-22 | F-19 | |
| CV-08 | Annual turnover | TO-01 to TO-04, TX-03 to TX-05 | Implemented differently: seven pair rules, bank side not limited to customer receipts | TC-23 | F-02, F-06, F-07, F-08, F-12 | S-03, S-04, S-05, S-08, S-09, S-12, S-15, S-31 |
| CV-10 | Profit before tax | TX-02 | Implemented | TC-23 | F-02 | S-09 |
| CV-14 | Existing facilities and limits | OB-01 | Implemented | TC-25 | | S-16, S-20 |
| CV-15 | Outstanding borrowings | None | Not implemented | TC-25 | | S-25 |
| CV-16 | Lenders paid by instalment are declared | OB-02 | Implemented differently: one direction, first-word match | TC-25 | F-07 | S-01, S-16, S-22 |
| CV-17 | Borrowings in the books are serviced | OB-03 | Implemented differently: presence only | TC-25 | | S-01 |
| CV-18 | Instalment amounts | None | Not implemented | TC-25 | | S-25 |
| CV-25 | Accounts declared and accounts on file | BA-01, BA-02 | Implemented | TC-24 | F-07, F-10, F-16 | S-17 |
| CV-30 | Turnover month by month | TO-05 | Implemented differently: GST against all bank credits | TC-23 | F-07, F-08, F-09 | S-05, S-08, S-12, S-15 |

Across all of them: S-01 (no pass on missing evidence), S-06 (labels kept across a publish), S-32 (one failing check does not stop the rest), S-33 (scoring against RBL's record) and S-37 (no hidden code defaults).

The other 16 values (CV-07, CV-09, CV-11 to CV-13, CV-19 to CV-24, CV-26 to CV-29, CV-31) are outside the PoC tests and are not reviewed here. CV-26 (own-account transfers) is used inside bank cleansing, which S-05 and S-22 cover.

### 2.3 Notes on the page itself

Read against the code, a few statements in the page need correcting before it is used to plan work:

| Page item | What it says | What the code shows |
|---|---|---|
| §5.2.10 Overdue with other lenders | Cannot be built: overdue, DPD and asset class are not read | They are read (`config/ingestion/fields.yaml:508-531`); the page's own map (CV-19) says so. Only the rule is missing. |
| §5.2.11 Interest plausible for the debt | Needs the rate, which is not read | The sanction letter reads `interest_rate` and `tenure` (`config/ingestion/fields.yaml:497-506`). Only the rule is missing. |
| §5.2.6 Loans in the books against the bureau | "No, read first", then "both sides are read" | Both sides are read. Only the rule is missing. |
| §5.2.12, §5.2.13 | "No, read first" | FS-01 and FS-02 are written and switched off, not blocked by reading. |
| CV-08, CV-30 adjustments | Bank receipts compared with taxable value plus output tax | Described, not built (S-08). |
| Whole page | Application side read on 21 October 2026 | Nothing in the repository generates the page, so it drifts as the code changes. |

---

# Part 1: Field gaps

## 3. Fields a PoC check needs and does not get

### 3.1 Covered in the Classification-Extraction layer

| ID | Field gap | Needed by | Code location | What happens today | Criticality | PoC | Classification-Extraction layer |
|---|---|---|---|---|---|---|---|
| F-02 | Revenue from operations and ITR turnover are single wordings | CV-08, CV-10 | `config/statements.yaml:15, 91` | "Income from operations", "Sales" or the ITR wording "Sales/Gross receipts of business" are not found, so turnover checks read "not applicable" | High | Must (TC-23) | Covered in the Classification-Extraction layer: B-22, Stories 5.5 and 5.12 |
| F-06 | A statement in a layout no rule describes is lost whole | CV-08, CV-10 | `stages/extract/run.py:99-111` | No figures, so the turnover checks are incomplete | High | Must (TC-23) | Covered in the Classification-Extraction layer: A-02 and A-28, Stories 5.7 and 5.8 |
| F-07 | Bank statements need one column layout; other date formats are not parsed | CV-08, CV-16, CV-18, CV-25, CV-30 | `config/ingestion/fields.yaml:418-433`; `engine/util.py:33-51` | RBL's own statement formats give no rows, or rows in no month | High | Must (TC-23, TC-24, TC-25) | Covered in the Classification-Extraction layer: A-29 and B-12, Story 5.10 |
| F-08 | GST tables are found by the portal printout's headings only | CV-02, CV-08, CV-30 | `config/ingestion/fields.yaml:297-365, 379-395` | A GSTR-3B from accounting software gives no GST turnover | High | Must (TC-23) | Covered in the Classification-Extraction layer: A-30, Story 5.11 |
| F-09 | GST periods are read only as a short month name or a range such as "Apr-Jun" | CV-08, CV-30 | `config/ingestion/fields.yaml:292, 375` | Quarterly or numerically dated returns get no period | High | Must (TC-23) | Covered in the Classification-Extraction layer: A-18, test case TC-05, Stories 4.1 and 4.2 |
| F-10 | Bank statements have no split rule: two accounts in one file stay one document | CV-25, CV-30 | `config/ingestion/signals.yaml:201-216` | Accounts are merged, so BA-01 and BA-02 are wrong | High | Must (TC-24) | Covered in the Classification-Extraction layer: A-16, test case TC-04, Story 4.5 |
| F-12 | The financial year of audited statements is read by patterns only | CV-08, CV-10 | `config/ingestion/fields.yaml:112`; `engine/spread.py:86-89` | A statement with no matching year drops out of every year-based check | High | Must (TC-23) | Covered in the Classification-Extraction layer: A-20, Stories 4.3 and 4.6 |

### 3.2 Partly covered

| ID | Field gap | Needed by | Code location | What happens today | Criticality | PoC | What needs to be done | Classification-Extraction layer |
|---|---|---|---|---|---|---|---|---|
| F-16 | Sanction letters and bureau facilities carry no account number | CV-25 | `config/ingestion/fields.yaml:497-506, 522-531` | Accounts named only in a sanction letter or the bureau report are never in the account set, so an undeclared account there is missed | Medium | Should (TC-24, C4) | Read the account number of each facility in the sanction letter and the bureau report | Not covered in the Classification-Extraction layer. Noted in that review's cross-verification part (B-49, Story B3.6) |

### 3.3 Not covered: work needed

| ID | Field gap | Needed by | Code location | What happens today | Criticality | PoC | What needs to be done |
|---|---|---|---|---|---|---|---|
| F-19 | The memorandum gives the first directors only (named at incorporation), not the current board. The value is read correctly; it is the wrong field for the check | CV-05, CV-06 (ID-04, ID-06, ID-08) | `config/ingestion/fields.yaml:32` | A director who resigned years ago fails "not accounted for"; a current director outside the memorandum is never checked | High | Should (TC-22); Must if RBL's cases show it | Take the current board from a dated source (the directors' report in the audited statements, or MCA records) and compare the KYC set with it |

---

# Part 2: System gaps

## 4. Gaps in the checks

### 4.1 Results that can be wrong without anyone noticing

| ID | Gap | Code location | What happens today | Criticality | PoC | What needs to be done | Refs |
|---|---|---|---|---|---|---|---|
| S-01 | A check with missing evidence can pass or read "not applicable": OB-02 passes when no instalment could be inferred, and a figure that was not read gives "not applicable" | `engine/crosschecks.py:1122-1124`, and the "not applicable" branches of the evaluators | Two months of statements give "no regular instalments" as a pass; a missed revenue line reads as "does not apply" | Critical | Must (all four tests, C4) | Add "could not check" with a reason (field not read, period not found, too few months, model unavailable); a check never passes on missing evidence | B-35, B-45 (Story B7.1) |
| S-03 | When two copies of one filing are on file, the first GST return for a period is kept and both copies stay active | `engine/facts.py:905-916`; `engine/pipeline.py:283-293` | A revised GSTR-3B or ITR is ignored, so the check compares the superseded figure | Critical | Should; Must if RBL's cases include revisions | One copy per filing, the latest by what is already read (ITR filing section 139(5) and filing date, GSTR-3B ARN date); the finding names the copy used | G-02; also B-40, B-46 |
| S-04 | One GST return is used per period, whatever its GSTIN; ID-02 expects one GSTIN | `engine/facts.py:910-915`; `engine/crosschecks.py:274` | A company registered in two states fails ID-02 as serious and blocking, and shows half its GST turnover | Critical | Must (TC-22, TC-23, C5) | GSTINs carrying the borrower's PAN belong to the borrower; GST turnover is summed across them per period; a GSTIN with another PAN stays a finding | G-03; also B-28, B-40 |
| S-05 | Bank turnover is all credits less four categories, not customer receipts: unlabelled rows, promoter funding, interest, tax refunds and other credits count as business. The model reads at most 400 narrations, so on large statements the rest stay unlabelled and still count | `engine/facts.py:805-842`; `config/alignment.yaml:12-16`; `engine/bank_txns.py:136, 173-175` | Bank turnover is overstated against GST and audited turnover; a credit nobody classified decides a check | Critical | Must (TC-23) | Mark each credit category business, not business or review; show unlabelled and review credits as a band beside the figure; make the check incomplete above a configured share | G-04; also B-37, B-43; page CV-08, CV-30 |
| S-06 | Publishing any configuration drops the model's transaction labels | `engine/txn_labels.py:35-39`; `engine/pipeline.py:571-583` | Agreeing the tolerances with RBL (S-09) means publishing during the PoC; each publish moves the turnover findings on every case | Critical | Must (stable results) | Keep labels by narration and prompt version, not by configuration version | G-05; also B-42 |

### 4.2 Comparison basis and tolerances

| ID | Gap | Code location | What happens today | Criticality | PoC | What needs to be done | Refs |
|---|---|---|---|---|---|---|---|
| S-08 | Bank credits (tax-inclusive) are compared with GST taxable value (tax-exclusive) at 1% | `engine/crosschecks.py:793-795`; `config/statements.yaml:85` | At 18% GST, bank credits are about 18% above GST, so almost every GST-registered borrower fails TO-02, TO-03 and TX-05 | High | Must (TC-23, C5) | Add the output tax (already read) to the taxable value for bank comparisons; use the spec's band for the bank (85% to 115%) | Page §5.2.2 (Mismatched), CV-08, CV-30; also B-16, B-17 |
| S-09 | Tolerances are provisional and not agreed with RBL; the spec wants audited against GST at 1% and the bank as a band, the application uses 1% everywhere; there is no absolute floor, so a small gap on a small borrower is flagged | `config/tolerances.yaml:4-15` | Thresholds RBL never approved decide what is flagged | High | Must (C5) | Agree each tolerance used by the PoC checks with RBL credit, with an absolute floor where credit wants one, and publish it with its source | G-08, G-14; page §6.7 |
| S-37 | Code defaults differ from the published tolerances (name 0.85 against 0.90, turnover 10% against 1%) | `engine/crosschecks.py:116, 121` and other tolerance look-ups | A renamed or missing key in a publish silently changes a check from 1% to 10% | Medium | Should | Remove code defaults; a missing key fails the configuration check | G-23; also B-06 |

### 4.3 Periods and coverage

| ID | Gap | Code location | What happens today | Criticality | PoC | What needs to be done | Refs |
|---|---|---|---|---|---|---|---|
| S-12 | Turnover checks need complete April-to-March years; quarterly GST gives no monthly figure; a bank month counts only when every account covers it | `engine/crosschecks.py:785-819`; `engine/facts.py:883-895, 912-917, 960-970` | The sample case (quarterly GST) cannot run its GST and bank checks; one account opened mid-year removes bank turnover for the year | High | Must (TC-23, C4) | Compare over the months both sources cover, quarter by quarter for quarterly GST; sum each account over the part of the window it covers; state the window on the finding | G-16; also B-08, B-09, B-10 |
| S-15 | Statement files of one account are not de-duplicated | `engine/facts.py:711-750` | A 6-month and a 12-month statement of one account count six months twice | High | Must (TC-23) | Merge files of one account; rows matching on date, amount, reference and balance count once | Also B-40 |

### 4.4 Matching people, lenders and accounts

| ID | Gap | Code location | What happens today | Criticality | PoC | What needs to be done | Refs |
|---|---|---|---|---|---|---|---|
| S-16 | Two lenders are one when their first significant word matches; there is no alias list | `engine/facts.py:245-252`; `engine/crosschecks.py:1103-1110` | Bajaj Finance and Bajaj Housing Finance merge, so an undeclared loan passes OB-01 and OB-02; "SBI" fails against "State Bank of India" | High | Must (TC-25, C4 and C5) | A configured alias list and legal-entity distinctions; remove the first-word rule | G-17; also B-23, B-24; page §5.2.8 |
| S-17 | Accounts match on the last four digits and the bank name; IFSC and full numbers are read but unused; any number after "a/c" in a narration becomes a borrower account | `engine/facts.py:752-800` | "SBI 4521" and "State Bank of India 4521" are two accounts; a supplier's account in a NEFT narration is reported as undeclared | High | Must (TC-24, C5) | Match by full number, or last digits with IFSC or bank entity; a number in a narration alone is a counterparty | Also B-25, B-26; page CV-25 |
| S-19 | Some legal-name forms are not normalised ("PRIV", "P. Ltd", "LLP" against "Limited Liability Partnership"), and one name threshold serves companies, people, lenders and banks | `engine/crosschecks.py:116, 248-253, 409-417`; `engine/names.py:11-45` | The same company, read correctly, fails ID-03; tightening the threshold for directors breaks bank matching | Medium | Should (TC-22, C5) | Normalise legal suffixes; a separate threshold for each kind of name | Also B-29, B-30 |
| S-20 | Bureau facility status (closed, written off, settled) is read but ignored | `engine/facts.py:527-541` | Loans closed years ago fail OB-01 as undeclared | High | Must (TC-25, C5) | Closed facilities leave the live comparison; written-off and settled ones raise their own finding | Also B-41 |
| S-21 | Every related party in the bureau report is taken as a promoter | `engine/crosschecks.py:420-490` | Group companies and guarantors fail ID-04 as "not named in the KYC" | High | Must (TC-22, C5) | Keep each related party's relationship; compare only directors and promoters with the KYC set | Also B-31 |

### 4.5 Bank transactions

| ID | Gap | Code location | What happens today | Criticality | PoC | What needs to be done | Refs |
|---|---|---|---|---|---|---|---|
| S-22 | Transaction labels are unreliable: any unmatched NEFT, RTGS, IMPS, UPI or cheque credit becomes a customer receipt at confidence 0.7; the lender must come before "EMI" or "LOAN"; bounce abbreviations are missed; name cues use a 4-letter prefix | `txn_intel/classify.py:38-42, 158-175`; `config/txn_classification.yaml:144-150, 181-194, 224-259, 328-341` | Own-account transfers count as sales; "EMI 12/36 HDFC BANK" gives no lender, so no obligation and no OB-02 finding; "I/W CHQ RTN" is not a return | High | Must (TC-23, TC-25) | Lender found on either side of the cue word; own-account transfers paired by amount and date; bounce wordings in a configured list; no default label above the model threshold | Also B-33, B-34, B-36, B-38 |

### 4.6 Checks and findings

| ID | Gap | Code location | What happens today | Criticality | PoC | What needs to be done | Refs |
|---|---|---|---|---|---|---|---|
| S-25 | Outstanding borrowings (CV-15) and instalment amounts (CV-18) are not checked, though their fields are read | `config/crosschecks.yaml` (no rules) | A loan whose balance or EMI differs between the declaration, sanction letter, bureau and bank is not raised | Medium | Should (TC-25, if RBL's record includes these) | Build both rules; the EMI tolerance (5%) is already published | Page §5.2.6, §5.2.9 |
| S-31 | Each pair of sources is a separate rule; no finding names the document that stands apart | `config/crosschecks.yaml:233-375` | One wrong GSTR-3B figure gives up to four findings (TO-01, TO-02, TO-05, TX-04), which inflates the flag count C5 is measured on | Medium | Should (C5) | Compare three or more sources together and fold the pairs into one finding that names the odd document | G-13; also Story B4.4 of that review |
| S-32 | One failing evaluator stops every check on the case | `engine/crosschecks.py:1324-1330` | The whole run rolls back and the board keeps the previous findings, with nothing to say they are stale | High | Must (stable results) | Each evaluator records its own error as "could not check"; the others still run | G-10; also B-47 |
| S-33 | Findings are not compared with RBL's recorded discrepancies, and a dismissal is free text only | `engine/xv.py:246-252`; `engine/reference.py:53` | C4 and C5 cannot be scored, and false alarms cannot be counted per check | High | Must (C4, C5) | Score findings against RBL's record; add a reason category to dismissals (document error, tolerance too tight, wrong match, already known) | G-12; also B-49 |

---

# What to do next

## 5. Order of work

| Step | What | Gaps | Depends on | Why |
|---|---|---|---|---|
| 1 | Measure, and stop false passes and moving findings | S-33, S-01, S-05, S-06, S-32 | Nothing | Without these the PoC cannot be scored, a case that was not read looks clean, and findings move when configuration is published |
| 2 | Fix the comparison basis and agree tolerances | S-08, S-09, S-37 | RBL credit's tolerances | The largest source of false findings (C5) |
| 3 | Fix the matching that gives false fails and false passes | S-04, S-16, S-17, S-20, S-21, S-22 | Nothing | TC-22, TC-24 and TC-25 depend on it |
| 4 | Take in the Classification-Extraction layer's work and align periods | F-02, F-06 to F-10, F-12, then S-12, S-15 | Part A Epics 4 and 5 of that review | Without bank and GST layouts and periods, turnover checks are incomplete (C4) |
| 5 | Where RBL's cases show them | S-03, S-19, S-25, S-31, F-16, F-19 | Steps 1 to 3 | Revised filings, name forms, loan balances and EMIs, one finding per wrong document, more account sources, current directors |

Before fixing, run today's engine on RBL's cases as a baseline and count which gaps actually occur, by test. Move a gap up or down this order by how often it appears there; a Step 5 gap that is frequent in RBL's cases becomes a Must.

## 6. Removed from this review, and why

These were in the first draft. They are real, but they are not cross-verification gaps for the PoC. Where they belong is given so nothing is lost.

### 6.1 Extraction accuracy: the check is right to flag

| ID | Gap | Why removed | Where it belongs |
|---|---|---|---|
| F-01 | Units of the statements read from three patterns | A lost unit is a misreading; the documents then disagree and the check is right to flag them | Classification-Extraction layer: A-25, B-19, TC-06, Story 5.3 |
| F-03 | Bracketed negatives, trailing minus, "Nil", split digits | Number misreading | Classification-Extraction layer: A-31, B-21, Story 5.4 |
| F-04 | Borrowings under non-current and current liabilities not told apart | Line misreading | Classification-Extraction layer: A-35, Story 5.12 |
| F-05 | Mapped lines not tied to printed totals | Line misreading | Classification-Extraction layer: A-38, Story 5.13 |
| F-11 | One OCR confusion in an identifier | A misread PAN or GSTIN should be flagged as a second identity; that is the check working | Classification-Extraction layer: A-24, Story 2.6 |
| F-14 | Amounts in the declaration, sanction letters and bureau report parsed by stripping commas only | Amount misreading | Classification-Extraction layer: Story 5.4, extended; also B-20 |
| S-18 | Identifiers compared as exact strings; check digits unused | Same as F-11: a value that differs should be flagged, whether it is a misread or a real second identity | Classification-Extraction layer: Story 2.6 |

### 6.2 Outside the PoC tests

| ID | Gap | Why removed |
|---|---|---|
| F-13 | No type for projections, provisional statements, GSTR-9, Form 26AS, stock statement | Feeds only checks outside TC-22 to TC-25 (Classification-Extraction layer: A-10, Story 1.10) |
| F-15 | PAN not read from audited statements; no GST registration type | ID-01 already compares five documents; more sources do not change a PoC result |
| F-17, F-18 | ITR profit and loss and balance sheet not read; full ITR not asked for | Feed only checks of policy figures |
| F-20, F-21 | GSTR-1 recipient GSTIN; other operating revenue | Feed only the stock-transfer and other-income adjustments (S-11) |
| F-22 | Bureau facilities carry no instalment or dates | Closed loans are handled by status (S-20); EMI against bureau is not a PoC check |
| F-23, F-24, F-25 | Tax splits, resolution date, date of incorporation | Feed CV-11, BR-04 and the vintage check, all outside the PoC tests |
| S-11 | Stock transfers and other operating income not adjusted | A refinement of S-08 that needs new fields; take it up if RBL's cases show it |
| S-13 | No allowance for audit and ITR due dates | PoC cases are assessed on a fixed date with their documents on file |
| S-14 | Year disagreement between documents never reported (CV-27) | Not one of the PoC tests |
| S-23 | Unmatched own-account transfer never reported (CV-26) | Not one of the PoC tests; pairing itself is in S-22 |
| S-26 | GSTR-1 left out; OB-02 one direction; OB-03 presence only | Changes coverage, not the PoC results of the rules that run |
| S-27 | Board-resolution and restatement rules switched off | Switched off on purpose to match the four PoC areas |
| S-28 | Projected turnover not checked | Not one of the PoC tests |
| S-29 | Policy figures not cross-checked | Policy is outside cross-verification's PoC tests |
| S-30 | No fallback order when the preferred source is missing | Turnover is already compared across every pair on file, so a missing audited statement does not stop the GST, bank and ITR comparisons |

### 6.3 Production hardening

| ID | Gap | Why removed |
|---|---|---|
| S-02 | A decided finding is not reopened when its evidence changes | Each PoC case is reviewed once; needed before production |
| S-07 | Policy norms do not read cross-check results | Belongs to the policy review |
| S-10 | Tolerance shape: loan-size bands, direction, severity by size of gap | The absolute floor is kept in S-09; the rest is design for production |
| S-24 | The model's 400-narration cap | Merged into S-05 |
| S-34 | Two refreshes of one case at once | Rare; the next refresh repairs it |
| S-35 | An escalation stored in two places | No effect on a PoC result |
| S-36 | What a check does is fixed in code | Generalisation; the PoC runs on today's evaluators |
| S-38, S-39 | Templates not checked at publish; configuration read piecemeal | Maintenance |
| S-40 | Vintage checked by year only | Outside the PoC tests |
| S-41 | Logic document and page drift from the code | Documentation |
| S-42 | Financial-year start, declared turnover year, partial months, DIN format | Edge cases kept for after the PoC (B-13, B-14, B-15, B-32) |

## 7. Decisions needed from RBL credit

| Decision | Gaps |
|---|---|
| The tolerances for the PoC checks, the bank band (the spec suggests 85% to 115%), and any absolute floor | S-08, S-09 |
| Whether bank turnover is compared tax-inclusive | S-08 |
| Which copy of a filing counts when an original and a revision are both on file | S-03 |
| Which source gives the current board of directors | F-19 |
| How discrepancies in RBL's record are matched to the system's findings for scoring | S-33 |

## 8. Counts

| | Critical | High | Medium | Total |
|---|---|---|---|---|
| Field gaps covered in the Classification-Extraction layer | | 7 | | 7 |
| Field gaps partly covered | | | 1 | 1 |
| Field gaps not covered | | 1 | | 1 |
| System gaps | 5 | 11 | 4 | 20 |
| **Kept** | **5** | **19** | **5** | **29** |

| | Must | Should |
|---|---|---|
| Field gaps | 7 | 2 |
| System gaps | 15 | 5 |

Removed from the first draft: 38 (16 field gaps, 22 system gaps), listed in Section 6.
