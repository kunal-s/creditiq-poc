# Cross verification: field-wise architecture and mapping

Status: built as the verification-field engine (`config/verification_fields.yaml`, `engine/xv_*.py`); the configuration is described in `docs/cross-verification-schema.md`. The rules of `config/crosschecks.yaml` no longer run for business banking (`legacy_rules: false`). Written 24 Nov 2026 against those 30 rules; sections 6 to 9 record the gaps as they stood then.

## 1. The problem with today's model

A rule in `config/crosschecks.yaml` compares **two sources**. The same business value is therefore split across several rules. Annual turnover alone is spread over seven rules (TO-01 to TO-03, TO-05, TX-03 to TX-05), each holding one document against one other. This causes three problems:

- The reviewer sees turnover several times over, never as one statement of "what each document says the turnover was".
- One missing or partial source makes a whole pair "incomplete", even when the other sources could still be compared.
- A source whose value was not extracted looks the same as one that does not apply. The ITR turnover is the case in point (§6).

The identity rules (ID-01, 02, 03, 05) already work the way we want. They gather every source's value, group the ones that agree and flag the ones that differ. The proposal applies that model everywhere.

## 2. Core idea: one verification field, many sources

> **A cross verification is a verification field: one business value, stated by N documents, compared once.**
> Three documents stating turnover is one verification (turnover), not three pairs.

```mermaid
flowchart LR
  subgraph E[1. Extraction: per document, context-free]
    D1[AFS: P&L revenue_from_operations]
    D2[GSTR-3B: table 3.1 a, b, c]
    D3[Bank statement: transactions]
    D4[ITR: turnover line]
  end
  subgraph R[2. Document readiness, then the gate]
    R1[Documents and periods on file, defects, age]
    R2[NEW: fields the bindings need are extracted]
    R3{Gate: score, blocking items, exceptions}
  end
  subgraph B[3. Source binding and derivation]
    B1[Normalise units and format]
    B2[Derive: sum months to FY, cleanse credits, PAN from GSTIN]
    B3[Align to the field's scope: FY, month, person, account, facility]
  end
  subgraph V[4. Verification field evaluator]
    V1[Collect one value per source + source status]
    V2[Group values that agree within tolerance]
    V3[Outcome: consistent / discrepant / incomplete / not applicable]
  end
  subgraph P[5. Presentation and actions]
    P1[One card per field x scope: sources as columns]
    P2[Review item, query, PD question]
  end
  D1 & D2 & D3 & D4 --> R1 --> R2 --> R3 -->|case created| B1 --> B2 --> B3 --> V1 --> V2 --> V3 --> P1 --> P2
```

Layer 1 is today's extraction. Layer 2 is today's document readiness (2.1), with one addition. Layer 3 is today's `engine/facts.py`, which already gathers all turnover figures per year into a `TurnoverYear`. **The main change is in layers 4 and 5 and in the configuration**: one evaluator per kind of value instead of one per pair, and one card per field instead of one per pair.

### 2.1 Document readiness comes first

Cross verification does not check whether documents are present. **Document readiness** does that first (`engine/completeness.py`, configured by `config/checklist_taxonomy.yaml`), and the case cannot be created until it passes (`engine/progress.py`). The cross-verification tab opens only once the case is created.

| Stage | Question it answers | Examples |
|---|---|---|
| **Document readiness** | Do we have the documents, for the right periods, in usable condition? | 3 years of audited statements; GSTR-3B for 12 months; KYC for every director; no missing pages |
| **Cross verification** | Do the documents agree with each other? | Same PAN everywhere; turnover consistent across audited, GST, bank and ITR |

**The gate** needs a checklist score of at least `review_gate_threshold` (85%), no blocking checklist item open, and no file left as an exception.

**What readiness checks today**, measured from the case's `as_of` date:

| Checklist item | Coverage required |
|---|---|
| Audited statements | Latest completed year and the two before it (`financial_year`, offsets 1 to 3) |
| ITR | Last 3 assessment years |
| GSTR-3B | The 12 complete months before the `as_of` month; a quarterly return covers its three months |
| Bank statements | The 12 complete months before the `as_of` month, for every declared account |
| KYC | Every person in the party list |

It also checks document defects (pages missing, unsigned, unstamped) and document age (`config/document_ages.yaml`).

> **Note: GSTR-3B and bank statements must be asked for by financial year.**
>
> **Today (checked 25 Nov 2026):** readiness asks for the **last 12 complete months** before the `as_of` month, for both:
> - `gst_returns`: `coverage: {kind: monthly_periods, months: 12}`
> - `bank_statements`: `coverage: {kind: account_months, months: 12}`, for every declared account
>
> These are in `config/checklist_taxonomy.yaml`, and the same in the published configuration now in force. `audited_year` is `false` on both. The window is computed by `months_before(as_of, 12)` in `Sufficiency.months_required` (`engine/completeness.py`).
>
> **Needed:** **the last 2 completed financial years plus the current year to date.** For `as_of` 24 Nov 2026 that is Apr 2024 to Oct 2026, 31 months, for GSTR-3B and for every account's bank statements. Without it, VF-05 cannot compare GST and bank for the completed years (point 3 below).
>
> The checklist item names and requests ("GSTR-3B, twelve months"; "Bank statements, twelve months, all operative accounts") change with it.

**Three consequences for cross verification:**

1. **Readiness checks documents, not fields.** A GSTR-3B counts as received even if its outward-supplies table was not extracted. An ITR counts even though its turnover is never found. **Proposed addition:** the source bindings (3.2) already list the fields cross verification needs, so readiness can also check that each one was extracted, or entered or confirmed by a person, for every document on file. A missing value then appears as a readiness item ("ITR AY 2025-26: turnover not found") before the case is created, not as a silent "not applicable" afterwards. Whether this item blocks the gate is open question 3.
2. **Both stages use the same periods.** Readiness already defines the latest completed year as the last financial year ended before `as_of` (`fy_end(as_of, 1)`). Cross verification uses the same definitions, so it compares exactly the periods readiness asked for.
3. **Readiness must ask for GST and bank by financial year** (gap 6). The turnover check works at two levels: the last two completed financial years, and the current year to date (VF-05). Readiness has to ask for the GSTR-3B returns and bank statements both levels need. Today it asks for a rolling window instead: the 12 complete months before `as_of`. For `as_of` 24 Nov 2026:

   | | GSTR-3B and bank statements asked for | FY 2024-25 | FY 2025-26 | Apr–Oct 2026 |
   |---|---|---|---|---|
   | **Today** (rolling 12 months) | Nov 2025 – Oct 2026 | none | 5 of 12 months | ✅ |
   | With `audited_year: true` (exists today) | Apr 2025 – Oct 2026 (19 months) | none | ✅ | ✅ |
   | **Needed** | Apr 2024 – Oct 2026 (31 months) | ✅ | ✅ | ✅ |

   Today, therefore, GST and bank are `part_period` for every completed year, and completed-year turnover is held only between the audited statements and the ITR. The existing `audited_year` switch adds only the latest completed year. A new coverage setting is needed to ask for every month of the last N completed years plus the current year to date (for example `financial_years: 2, year_to_date: true`), with N the same number VF-05 uses. Asking borrowers for 31 months of bank statements for every account is heavier than today's 12; open question 4 asks RBL whether that is acceptable, or whether a lighter split is preferred (for example GST for both years, bank for the latest year only).

## 3. Building blocks

### 3.1 Verification field (VF)

The unit of cross verification. It is configured, and published like every other configuration.

| Attribute | Meaning | Example |
|---|---|---|
| `id`, `title`, `area` | What is verified and where it is shown | `VF-05`, Annual turnover, turnover |
| `kind` | identifier, name, amount, date, set | amount |
| `scope` | The grain at which sources must agree | entity, financial year, month, person, account, facility |
| `compare` | Method and tolerance key | `numeric_range`, `turnover_variance` |
| `sources` | Source bindings (3.2), two or more | AFS, GSTR-3B, bank, ITR |
| `severity`, `blocking` | As today | moderate, false |
| `query`, `pd_question` | Written for N sources: `{values}`, `{differing}`, `{reference}` | As the identity rules already do |

### 3.2 Source binding

How one document type supplies the field: `doc_type.field_path`, plus how it is derived and placed in scope.

| Attribute | Meaning |
|---|---|
| `doc` | Document type id (`config/document_types.yaml`) |
| `field` | Extracted field or table path (`config/ingestion/fields.yaml`), or a statement line (`config/statements.yaml`) |
| `derive` | Named transform: `sum_months_to_fy`, `cleansed_credits`, `pan_from_gstin`, `last4`, and so on |
| `scope_from` | How the value is placed in scope: the document's `financial_year`, the ITR's assessment year minus one, the GST `tax_period`, the person's DIN or PAN |
| `complete_when` | When a period value counts as whole (GST: 12 months) |

Validation at publish: every binding must name a document type and a field that exist in the extraction configuration. Without that, a binding can point at nothing, as TX-03 to TX-05 effectively do today.

### 3.3 Source status: every source reports, so nothing fails silently

Every source of a field gets one status. The statuses are grouped by **who acts next**, which is what the reviewer needs to know: the analyst's work list is everything in "Needs the analyst", and the query list is everything in "Needs the borrower".

| Group | Status (key) | Label on screen | Meaning | Who acts | Effect on the field |
|---|---|---|---|---|---|
| **Used** | `used` | Used | Value present, for the whole period, and in the comparison | — | Counts towards the outcome |
| **Needs the analyst** | `to_confirm` | To confirm | Read, but below the confidence threshold (F-17.2) | Analyst confirms or corrects | Field is **incomplete** until confirmed |
| | `not_found` | Value not found | Document on file, but the value was not read | Analyst enters it, or extraction is fixed | Field is **incomplete**; raises an extraction review item. This answers the call's question about a rule that does not fire. With the readiness field check (2.1), it is caught before the case is created. |
| **Needs the borrower** | `missing_document` | Document missing | Checklist expects it, none received | Query to the borrower | Field is **incomplete**; names the document. After the readiness gate this happens only for non-blocking or waived checklist items. |
| | `part_period` | Part period: 7 of 12 months | Some months of the period are missing | Query for the missing months | Shown, left out of the comparison; the missing months are named |
| **No action** | `not_yet_due` | Not yet due | Not due by `as_of` (the ITR or audit for the latest year) | — | Shown, no effect |
| | `replaced` | Replaced by a later copy | A revised return or a later copy for the same period is active (S-03, section 9) | — | Shown with the copy that replaced it; left out of the comparison |
| | `set_aside` | Set aside | The analyst excluded this source, with a reason (for example an illegible copy) | — (decision recorded) | Left out of the comparison; the reason is shown and logged |
| | `not_required` | Not required | Not on this case's checklist, or not applicable to the period (audited statements for the current year) | — | Hidden |

### 3.4 Outcome of a field

The outcome follows from the source statuses (3.3):

| Outcome | Condition |
|---|---|
| **consistent** | At least 2 sources are `used`, and all their values agree |
| **discrepant** | At least 2 sources are `used`, and some values do not agree. Raises a review item. |
| **incomplete** | Fewer than 2 are `used`, and at least one source is in a **Needs** group (analyst or borrower) |
| **not applicable** | Fewer than 2 are `used`, and every other source is in **No action** |
| **error** | The field could not be evaluated (S-32, section 9). The cause is logged; the other fields still run. |

A discrepancy among the sources that were compared is still reported when other sources are missing. A missing source no longer hides a mismatch between the ones present.

A field can also declare a period as **side by side** (VF-05's current year to date). Such a period gets no outcome: the values are shown for the analyst to judge, and nothing raises a review item, query or PD question. Source statuses (3.3) still show, so a missing return or statement is still named.

**Example: annual turnover, FY 2024-25 (1% tolerance; all figures excluding GST)**

| Situation | Audited | GSTR-3B | Bank | ITR | Outcome |
|---|---|---|---|---|---|
| All present, close | 86.4 Cr | 86.1 Cr | 86.0 Cr | 86.4 Cr | **Consistent**: spread 0.5% |
| One far off | 86.4 Cr | 86.1 Cr | 79.2 Cr | 86.4 Cr | **Discrepant**: spread 8.3%; bank marked as differing |
| ITR value not read | 86.4 Cr | 86.1 Cr | 86.0 Cr | *value not found* | **Consistent** on the three, *plus* an extraction review item for the ITR |
| ITR not read, bank far off | 86.4 Cr | 86.1 Cr | 79.2 Cr | *value not found* | **Discrepant**: the missing ITR does not hide the mismatch |
| Only audited present; GST months missing | 86.4 Cr | *part period* (7 of 12) | *document missing* | *value not found* | **Incomplete**: names the bank statements and the ITR value |
| Only audited present; nothing else expected | 86.4 Cr | — | — | — | **Not applicable** |

### 3.5 Agreement without an anchor

This follows the call: show the values side by side, with no base document and no percentage for each pair.

- **Identifiers** (PAN, GSTIN, CIN, DIN): exact after normalisation.
- **Names**: `name_match` similarity, or matching by name parts (as ID-09 does).
- **Amounts**: the spread `(max − min) / max ≤ tolerance`. This is the same as "every pair within tolerance", which is how `crosschecks.yaml` already defines `tolerance`, so no anchor is needed. The card shows each value and the spread.
- **Which source differs**: values are grouped by the same test. If one group is strictly the largest, the others are marked as differing. Otherwise every group is marked. This is what `_identity` already does with its majority rule ([crosschecks.py:268](../engine/crosschecks.py)). It is used for highlighting only, never as a base.

### 3.6 Three classes of rule

Not every current rule compares one value across documents. Splitting them keeps the verification-field model clean.

| Class | What it is | Evaluated as |
|---|---|---|
| **A. Field verification** | One value stated by N sources | 3.4 directly |
| **B. Set reconciliation** | A set of things (people, accounts, facilities): first match members across sources, then verify each member's attributes as fields | Membership per member, plus class A for each attribute |
| **C. Relationship rule** | A relationship that is not equality: a bound, a date order, a check inside one document | Kept as rules. Shown in their area but not counted as cross verification. |

Whether a document is present, and for which periods, is not a class of rule here. It belongs to document readiness (2.1), which runs before cross verification.

**Examples**

- **A. Field verification.** *Do all the documents say the same thing?*
  Entity PAN: the company PAN card, the ITR and the bureau report give `AABCK1234F`, but the GSTIN in the GSTR-3B carries `AABCK1243F`. The result is **discrepant**, with the GSTR-3B marked as differing.
- **B. Set reconciliation.** *Do the documents list the same items, and do the items' details agree?*
  - Step 1, match: the memorandum's "Raghavendra Rao (DIN 01234567)" and the KYC for "R. Rao (DIN 01234567)" are matched as one person by DIN.
  - Step 2, check: the memorandum also names "Anita Reddy", for whom no KYC was received, so a member is missing. The matched person's PAN is checked as a small class A field.
  - Matching is the hard part. The "5 of 10" KYC duplicate seen on the call was a matching failure.
- **C. Relationship rule.** *Is a relationship true?*
  BR-01: the board resolution authorises borrowing up to ₹20 Cr and the request is ₹25 Cr. The question is whether one figure is at least the other, not whether two documents agree, so it stays a rule of its own.

## 4. Mapping: verification fields to document fields

The legend for the **Today** column:
- ✅ bound and working
- ⚠️ bound but broken in practice
- ➕ extracted but not bound (a candidate source)
- ❌ not extracted

### Class A: field verifications

#### VF-01 Entity PAN (scope: entity, exact) · replaces ID-01

| Document type | Field | Derivation | Today |
|---|---|---|---|
| company_pan | `pan` | — | ✅ |
| income_tax_return | `pan` | — | ✅ |
| gstr_3b | `gstin` | characters 3 to 12 | ✅ |
| commercial_bureau_report | `pan`; `gstin` | direct; characters 3 to 12 | ✅ |
| existing_facilities_declaration | `pan`; `gstin` | direct; characters 3 to 12 | ✅ |
| certificate_of_incorporation | `pan` | — | ➕ extracted, left out of the rule's source list |

#### VF-02 GSTIN (entity, exact) · replaces ID-02

| Document type | Field | Today |
|---|---|---|
| gstr_3b | `gstin` | ✅ |
| commercial_bureau_report | `gstin` | ✅ |
| existing_facilities_declaration | `gstin` | ✅ |

#### VF-03 CIN (entity, exact) · replaces ID-05

| Document type | Field | Today |
|---|---|---|
| certificate_of_incorporation | `cin` | ✅ |
| memorandum_articles_of_association | `cin` | ✅ |
| commercial_bureau_report | `cin` | ✅ |
| existing_facilities_declaration | `cin` | ✅ |
| board_resolution_borrowing | `cin` | ➕ |

#### VF-04 Legal name (entity, name match 0.90; a bank's shortened name counts as a prefix) · replaces ID-03

| Document type | Field | Today |
|---|---|---|
| certificate_of_incorporation | `company_name` | ✅ |
| memorandum_articles_of_association | `company_name` | ✅ |
| board_resolution_borrowing | `company_name` | ✅ |
| company_pan | `company_name` | ✅ |
| income_tax_return | `taxpayer_name` | ✅ |
| gstr_3b | `legal_name` | ✅ |
| audited_financial_statements | `company_name` | ✅ |
| bank_statement | `account_holder_name` | ✅ |
| commercial_bureau_report | `company_name` | ✅ |
| existing_facilities_declaration | `company_name` | ✅ |
| sanction_letter | `borrower_name` | ✅ |

#### VF-05 Turnover (scope: completed financial year, spread ≤ `turnover_variance`; plus the current year to date, shown side by side) · replaces TO-01, TO-02, TO-03, TO-05, TX-03, TX-04, TX-05

**Basis.** Every source is compared on turnover **excluding GST**. Audited revenue, ITR turnover and the GSTR-3B taxable value already exclude it. Bank credits do not, because customers pay the invoice value with the tax included, so the tax is taken out (see the bank row).

| Document type | Field | Derivation | Today |
|---|---|---|---|
| audited_financial_statements | `profit_and_loss[revenue_from_operations].current_period` | Year from `financial_year` | ✅ |
| gstr_3b | `outward_supplies[(a),(b),(c)].taxable_value` | Summed over the returns in the period (monthly or quarterly) | ✅ |
| bank_statement | `transactions[].credit` | Cleansed credits (less own-account transfers, loan disbursals and reversals, `alignment.yaml`), **less the output tax** the GSTR-3B reports for the same months (`outward_supplies[(a),(b),(c)]`: `igst + cgst + sgst + cess`). A month counts only when every account's statement covers it. | ⚠️ Compared today with the tax included, against figures that exclude it (gap 4) |
| income_tax_return | `income_computation[^revenue from operations\|gross receipts\|turnover…].amount` | FY = assessment year minus one | ⚠️ The Part B-TI computation in a real ITR-6 has no turnover line; it is in Part A-P&L, which is not read. Works only on our own sample pack. |

**Periods.** VF-05 covers two kinds of period, named from the case's `as_of` date (CLAUDE.md rule 5). Example `as_of`: 24 Nov 2026.

| Period | Definition | Example | Sources | Result |
|---|---|---|---|---|
| **Completed years** | The latest financial year ended on or before `as_of`, and the years before it (how many is configured) | FY 2025-26, FY 2024-25 | Audited, GSTR-3B, bank, ITR | Outcome per 3.4, tested on the year's total against the tolerance |
| **Current year to date** | 1 April to the last month (or quarter, for quarterly returns) that both GST and bank cover | Apr–Oct 2026 | GSTR-3B, bank | **Shown side by side.** No pass or fail, no review item, query or PD question. |

**Completed years.**
- GST and bank count only when they cover all 12 months; otherwise they are `part_period`. With today's readiness windows (the 12 months before `as_of`), they are usually part period for completed years, unless readiness asks for the whole latest completed year (2.1, point 3).
- The audited statements and ITR are `not_yet_due` until their due dates. `itr_due_days` exists today; `afs_due_days` would be a new tolerance, about 183 days for the AGM deadline. With `as_of` in May, the latest completed year is therefore compared on GST and bank alone.
- The pass or fail is decided on the year's total. Quarter rows (and month rows for monthly returns) appear underneath as detail.

**Current year to date: side by side, no tolerance.** For a running year only GST and bank exist, and month-level figures differ for an honest borrower through invoice-to-payment timing. So the card presents the figures for the analyst to judge, without a tolerance test.

1. **Detect the filing frequency per return**, from its printed `tax_period`: "Sep" is monthly; "Jul-Sep" is quarterly. Frequency is decided per return, not per borrower, because quarterly filing (QRMP) can be opted into or out of from quarter to quarter.
2. **Build the rows.** Each monthly return gives a month row. Each quarterly return gives a quarter row, which is never split into months.
3. **Fill each row** with the GST outward supplies and the bank credits (cleansed, excluding GST) for the same months. A row is shown with both values only when the GST return is on file and every account's statements cover all its months. Otherwise the missing side says why ("GSTR-3B for Oct 2026 not on file", "bank statements end Aug 2026").
4. **Show the difference** in rupees and as a percentage on each row and on the year-to-date total, **for information only.** Nothing is marked as failing.
5. **The period ends** at the last row where both values are present. Months that have not ended by `as_of` are left out, not counted as missing.

Audited statements and ITR do not exist for a running year; they are `not_required` for this period.

| Source | Native grain | Quarter? | Month? |
|---|---|---|---|
| GSTR-3B, monthly filer (mandatory above ₹5 Cr turnover in the previous year) | Month | ✅ sum of 3 | ✅ |
| GSTR-3B, quarterly filer (QRMP, optional up to ₹5 Cr) | Quarter | ✅ | ❌ one figure per quarter |
| Bank statement | Transaction | ✅ | ✅ |
| Audited statements, ITR | Year | ❌ | ❌ |

Today seven rules compare these four sources two at a time. VF-05 compares all four in one card per completed year, plus one side-by-side card for the year to date. **TO-04 (declared turnover against evidenced turnover) is retired for the PoC.**

#### VF-06: merged into VF-05

VF-06 (turnover over the months GST and bank both cover, previously TO-05) becomes VF-05's **current year to date** view, without a tolerance test. This removes the "GSTR-3B against bank twice" duplication seen on the call. It also fixes a gap: today's TO-05 ignores quarterly GST returns (a return for "Apr-Jun" does not resolve to a single month in `_gst_by_month`), so a quarterly filer gets no current-year view.

#### VF-07 Profit before tax (scope: financial year, spread ≤ `profit_variance` 10%) · replaces TX-02

| Document type | Field | Today |
|---|---|---|
| audited_financial_statements | `profit_and_loss[profit_before_tax].current_period` | ✅ |
| income_tax_return | `income_computation[profit as per P&L].amount` | ✅ |

#### VF-08 Prior-year figures (scope: FY N−1 × statement line, spread ≤ 1%) · replaces FS-01 (switched off)

Both sources state **the same year, FY N−1**. Every audited statement prints two columns: the year it reports and, as comparatives, the year before. So FY N−1's figures appear twice: in FY N−1's own statements, and in the comparatives column of FY N's statements. They should be identical. A difference means FY N−1 was restated after it was audited, through a correction of an error, a reclassification or a change of accounting standard.

| Document type | Field | Value it gives | Today |
|---|---|---|---|
| audited_financial_statements for FY N−1 | `profit_and_loss` / `balance_sheet` lines, `current_period` | FY N−1 as originally audited | ✅ |
| audited_financial_statements for FY N | the same lines, `previous_period` | FY N−1 as shown a year later | ✅ |

Lines compared: revenue from operations, profit after tax, net worth and total borrowings.

### Class B: set reconciliations

#### VF-09 People: directors, promoters and signatories (scope: person) · replaces ID-04, ID-06, ID-08, ID-09 and BR-02 (switched off)

Members are matched by DIN, then PAN, then name (similarity or name parts). Each matched person is then verified on:

| Attribute | director_kyc | memorandum (`directors[]`) | bureau (`related_parties[]`) | board resolution |
|---|---|---|---|---|
| Is a member | `person_name` ✅ | `name` ✅ | `name` ✅ | `authorized_persons` (BR-02, off) |
| DIN | `din` ✅ | `din` ✅ | ❌ | `authorized_person_dins` ➕ |
| PAN | `pan` ✅ | ❌ | `pan` ➕ (extracted; ID-06 does not use it) | ❌ |
| Full name in parts | `person_name` ✅ | `name` ✅ | `name` ✅ | ➕ |

Today the four rules each match people separately, in their own way. The party list behind document readiness (`engine/parties.py`) uses a third method: name similarity only, with no matching by name parts. That is where the "5 of 10" duplicate on the call came from. **The architecture needs one person-matching step, shared by readiness and cross verification.**

#### VF-10 Bank accounts (scope: account, matched on bank + last 4 digits) · replaces BA-01 and BA-02

| Document type | Field | Today |
|---|---|---|
| bank_statement | `bank_name`, `account_number` | ✅ |
| existing_facilities_declaration | `bank_accounts[].bank`, `.account_number` | ✅ |
| bank_statement transactions | Account numbers in transfer narrations | ✅ (derived) |

Membership per account: declared and evidenced. BA-01 and BA-02 are the two directions of the same reconciliation.

#### VF-11 Existing obligations (scope: lender × facility) · replaces OB-01 and OB-02

Reconciles each existing facility (lender, facility, sanctioned amount, outstanding and instalment) across the documents. It is the main check in the **Existing obligations** area (TC-25). OB-03 (borrowings in the books are serviced in the bank) sits in the same area as a relationship rule (class C).

| Attribute | declaration `facilities[]` | sanction_letter | bureau `credit_facilities[]` | bank_statement |
|---|---|---|---|---|
| Lender (member) | `lender` ✅ | `lender_name` ✅ | `lender` ✅ | Recurring `loan_emi` debits: counterparty, ≥ 3 months, within 5% ✅ (OB-02) |
| Sanctioned amount (±5%) | `sanctioned_amount` ✅ | `facilities[].sanctioned_amount` ✅ | `sanctioned_amount` ✅ | `sanctioned_limit` ➕ (CC/OD accounts) |
| Outstanding | `outstanding` ✅ | ❌ | `outstanding` ✅ | ❌ |
| Instalment (**side by side, no tolerance**) | `emi` ✅ | `facilities[].emi` ✅, with `tenure` and `interest_rate` for context ✅ | ❌ | Typical monthly debit to that lender ✅ |

**Instalments are shown, not tested.** For each facility the card shows the EMI on the declaration, the EMI on the sanction letter (with its tenure and rate), and the typical monthly debit to that lender in the bank statements. There is no tolerance check and no pass or fail on the instalment; the analyst reads the figures. The 5% in the bank column is not a comparison: it is how recurring debits are recognised as instalments (`emi_amount_match`: a lender's debits in at least 3 months, within 5% of their typical amount).

### Class C: relationship rules (kept as rules, not verification fields)

Each rule reads the inputs below and tests one relationship between them. Inputs marked *case record* or *configuration* are not documents.

| Rule | Status | Inputs (document type · field) | Check | Fails when | Why it is not a field verification |
|---|---|---|---|---|---|
| ID-07 | on | certificate_of_incorporation · `cin` (else the memorandum's, bureau's or declaration's); certificate_of_incorporation · `date_of_incorporation`; *case record* · constitution | Decode the CIN: characters 9–12 are the year, 13–15 the class (PTC, PLC, OPC…), the first character the listing (L or U) | The year differs from the date of incorporation; the class does not match the constitution (private limited needs PTC); a private limited company's CIN starts with L | Decodes one identifier and checks its parts (see the note below) |
| OB-03 | on | audited_financial_statements · `balance_sheet[long_term_borrowings].current_period` (latest year); bank_statement · `transactions[]` debits filed as loan instalments (the same lender in at least 3 months, amounts within `emi_amount_match` 5%) | Borrowings in the books are serviced in the bank | Borrowings above zero but no instalments found; or instalments found but no borrowings in the books | Two different things, a balance and a pattern of payments, that should both be present or both absent |
| BR-01 | off | board_resolution_borrowing · `borrowing_limit` (the highest, if several); *case record* · amount requested | limit ≥ amount requested | The limit is below the amount requested | A bound (at least), not equality |
| BR-03 | off | board_resolution_borrowing · `lender_name`; *configuration* · this bank's names (`alignment.yaml` `own_bank_names`) | The lender named is this bank, by name match | The resolution names another lender | Compared with a fixed value, not another document |
| BR-04 | off | board_resolution_borrowing · `resolution_date`; certificate_of_incorporation · `date_of_incorporation`; *case record* · `as_of` | date of incorporation ≤ resolution date ≤ `as_of` | The resolution is dated before incorporation, or after the appraisal date | Date order |
| FS-02 | off | audited_financial_statements · `balance_sheet[cash_and_bank_balances].current_period` (latest year end); bank_statement · each account's balance on that year end (the last running balance on or before it, else the opening balance) | sum of the accounts' balances ≤ audited cash and bank balance × (1 + `balance_variance` 1%) | The statements show more money at year end than the books | A bound (at most): the books also include cash and accounts not submitted, so the bank total can be lower but not higher |

**Note on OB-03.** OB-03 checks presence only: it never compares amounts. With long-term borrowings of ₹1 Cr in the books, any recurring instalment passes it. Amounts cannot be compared from the balance sheet, for three reasons:
- **No tenure or rate:** it gives no tenure or rate, so no EMI can be derived from it.
- **Not all the debt:** "long-term borrowings" excludes the next 12 months' repayments (current maturities, shown under current liabilities).
- **Loans with no EMI:** it includes loans with no EMI, such as unsecured loans from directors, and loans repaid in one go at the end.

So OB-03 stays a presence check, and the instalment amounts are shown side by side in VF-11, facility by facility. One change is proposed: leave loans from directors (`audited_financial_statements · loans_from_directors`) out of the borrowings OB-03 expects to see serviced. That field is configured but empty in every stored statement today, so extraction needs to read the borrowings note first.

**Note on ID-07 (proposal).** ID-07 compares no two documents, so it belongs outside cross verification:
- **Year check:** already done during extraction by the validator `cin_year_matches_incorporation` in `config/ingestion/validators.yaml`. It can be dropped here.
- **Class and listing check:** compares a document with the case record. It fits an extraction validator of the same kind as `pan_is_company`, which checks the company PAN's 4th character is "C".
- **Optional new field:** the one genuine comparison across documents is the date of incorporation, printed on both the certificate and the Company PAN (`company_pan · date_of_incorporation`, extracted but unused). It could become a small class A field.

**TX-01 (each audited year has its ITR) moves to document readiness.** It checks whether a document is present for a period, which readiness's ITR coverage (last 3 assessment years) already does. One thing to carry across: TX-01 treats a return as not yet due until `itr_due_days` after the year end, and readiness's ITR coverage should do the same.

### Summary

| | Today | Proposed |
|---|---|---|
| Rules or fields | 30 rules (24 on) | 10 verification fields (9 on; VF-08 off; VF-09 with BR-02 off) + 6 relationship rules (2 on); TX-01 moved to readiness; TO-04 retired |
| Missing documents and periods | Partly in readiness, partly in cross-checks (TX-01) | Readiness only, before the case is created |
| Turnover cards | Up to 6 pairs per year, plus TO-05 | 1 card per completed year + 1 for the year to date, with quarters (and months for monthly filers) as detail |
| Current year turnover | GST against bank by month, tested at 1%; quarterly filers skipped | GST and bank side by side per return (month or quarter), for every filer; no pass or fail |
| Turnover sources compared together | 2 | 4 |
| A source on file but not extracted | Silent "not applicable" | `not_found`, with a review item |

## 5. Configuration shape

The schema, the full configuration for every verification field and the period rules are in **[cross-verification-schema.md](cross-verification-schema.md)**. That document supersedes the shape shown here earlier. In short, each field is collected, combined, windowed and compared, and each source states its own grain and operation:

```yaml
- id: VF-05
  title: Turnover
  windows:
    completed_years: {count: 2, compare: {method: amount, tolerance: turnover_variance}}
    year_to_date:    {to: last_full_month, snap: coarsest_grain, compare: {method: none}}
  sources:
    - {from: audited_financial_statements.line:revenue_from_operations, grain: year, combine: as_is}
    - {from: gstr_3b.outward_supplies.taxable_value, rows: gst_outward, grain: return_period, combine: sum}
    - {derive: cleansed_credits, grain: month, combine: sum, coverage: every_account}
```

Where the schema and the field sections in 4 differ, the schema reflects the later decisions: bank credits are used as printed (no GST removal), and instalments are shown side by side without a tolerance.

Existing findings and review items are keyed by rule id, so moving to field ids has to carry them across.

## 6. Gaps this mapping surfaces

1. **ITR turnover is read from the wrong part of the return.** VF-05's ITR binding needs Part A-P&L (or Part A-OI) in `model_pages` and a field for it. Today the binding works only on documents produced by `scripts/make_sample_pack.py`.
2. **Extracted but unbound:** the certificate's PAN, the board resolution's CIN, the bureau's PAN for related parties, and the bank statement's sanctioned limit. Each is a decision: bind it, or stop extracting it.
3. **Three ways of matching people** (`parties.py`, `_people` in crosschecks, ID-09's name parts). There should be one.
4. **Bank credits include GST; the other turnover figures do not.** The GSTR-3B figure is the taxable value (`gst_outward … column: taxable_value` in `config/statements.yaml`), and audited and ITR turnover also exclude GST. Bank credits are what customers paid, tax included. For a borrower charging 18%, bank credits run about 18% above the other sources, so a 1% tolerance fails almost every real case. The test pack passes only because its figures were generated to match. Fix: take the output tax reported in the GSTR-3B for the same months off the bank credits (VF-05, bank row). Zero-rated and exempt supplies carry no tax, so they need no special handling.
5. **The turnover tolerance must come from RBL.** Even on the same basis, bank credits differ from billed turnover through collection timing, advances and receivables carried over. The provisional 1% is too tight for GST against bank; RBL should set it (test plan open point 3). It applies to completed years only: the current year to date is shown side by side without a tolerance.
6. **Readiness asks for GST and bank over a rolling 12 months, not by financial year.** `gst_returns` and `bank_statements` in `config/checklist_taxonomy.yaml` ask for the 12 complete months before `as_of`. VF-05 needs the last two completed financial years plus the current year to date (31 months for `as_of` 24 Nov 2026). Until readiness asks for those periods, GST and bank can be compared only for the current year to date (2.1, point 3).
7. **Readiness does not check fields.** A document whose needed values were not extracted still satisfies its checklist item, and the case can be created. The proposed field check (2.1, point 1) closes this.

## 7. Impact if adopted

| Area | Change |
|---|---|
| `config/crosschecks.yaml` → `verification_fields` + `relationship_rules` | New schema, validated at publish against `fields.yaml` and `statements.yaml` |
| Document readiness (`engine/completeness.py`, `config/checklist_taxonomy.yaml`) | A required-field check generated from the source bindings; TX-01's due-date handling for the ITR; a coverage setting by financial year for GSTR-3B and bank statements (the last two completed years plus the current year to date), replacing the rolling 12 months |
| `engine/facts.py` | Largely unchanged. Facts become keyed by source binding, not by pair. |
| `engine/crosschecks.py` | One evaluator per kind (identifier, name, amount, set) in place of per-pair functions |
| `engine/xv_cards`, `xv.py`, board UI | One card per field × scope; N columns; spread rather than a gap per leg |
| Review items, CAM, PD note, queries | Keyed by field id; templates use `{values}`, `{differing}` and `{reference}` |
| Tests | `tests/test_crosschecks*.py` and `e2e/cross-verification*.spec.ts` rewritten around fields |
| Unchanged | Extraction stays per document and context-free (CLAUDE.md rule 7). Tolerances stay configured. Ages use `as_of`. |

## 8. Open questions for the design sync

1. How many completed years should VF-05 cover (two proposed), and does profit (VF-07) need the same?
2. What turnover tolerance does RBL use for completed years?
3. Should a needed field that was not extracted block case creation at the readiness gate, or only lower the checklist score?
4. Can borrowers be asked for GSTR-3B and bank statements covering the last two completed years plus the current year to date (up to 31 months, every account)? If not, which split: for example GST for both years and bank for the latest year only?
5. Should the relationship rules (class C) appear on the cross-verification board or in a separate section?

## 9. System-level gaps to close

Sections 4 to 6 identify the fields and map them to verification fields. This section turns to the **system**: the gaps where a value is read, but the engine handles it wrongly. The source is the v2 review (`docs/CreditIQ-Classification-Extraction-CrossVerification-Review_v2.md`, 3.2.5 and 3.2.6).

**Left out because this document already closes them:**

| Gap | Closed by |
|---|---|
| S-08 GST basis | VF-05 basis; gap 4 |
| S-12 quarterly GST | VF-05, one row per return |
| S-13 audit and ITR due dates | `not_yet_due` status (3.3) |
| S-26 OB-03 presence only; GSTR-1 | OB-03 note; GSTR-1 out of scope |
| S-30 no fallback source | Source status (3.3) |
| S-31 one figure, many pair findings | Verification fields (2) |
| S-36 checks fixed in code | Configuration shape (5) |

### 9.1 In the PoC scope (Critical and High)

| ID | Severity | Gap | Affects | Proposed fix in this architecture |
|---|---|---|---|---|
| **S-02** | Critical | A finding an officer has decided is not reopened when its evidence changes (`crosschecks.py` `run` leaves a decided review item as it is). | Every field | Store an **evidence fingerprint** with each decision: the field × scope, the documents and field values it rested on, and the configuration version. On each run, if the fingerprint of a decided finding has changed, reopen it as "evidence changed since the decision", and keep the earlier decision in its history. |
| **S-03** | Critical | Two copies of one filing: the first GST return for a period is kept, and both copies stay active (`facts.py` `_gst_returns`). | VF-01 to VF-05, VF-07 | A **copy rule in the source binding**: for one document type and period, one copy is active, and the others get the source status `replaced` (3.3). GSTR-3B: the latest filing date or ARN for the period. ITR: a revised return (section 139(5)) supersedes the original (139(1)), else the later filing date. Uses fields already read (`filing_date`, `arn`, `filing_section`). |
| **S-15** | High | Statement files of the same account are not de-duplicated (`facts.py` `_transactions`). A 6-month and a 12-month statement count six months twice. | VF-05 bank; VF-10; VF-11 instalments | **Merge statements per account** before any figure is derived: one account (by full number where printed), its transactions taken once (same date, amount, reference and running balance), and coverage computed on the merged set. |
| **S-22** | High | Bank transaction labels are unreliable: an unmatched NEFT, RTGS, IMPS, UPI or cheque credit becomes a customer receipt at confidence 0.7; own-account transfers are found only by last 4 digits or the borrower's name; the EMI lender must come before "EMI", "LOAN" or "INSTAL"; bounce abbreviations are missed (`txn_intel/classify.py`, `txn_classification.yaml`). | VF-05 bank (cleansed credits); VF-11 instalments; OB-03 | Fix the labelling **before** the facts layer derives anything: own-account transfers recognised by every account on file (full number and IFSC, not only the last 4 digits); the lender found anywhere in the narration; bounce abbreviations ("I/W CHQ RTN") added; the default "customer receipt" set below the model threshold, so an unclear credit goes to the model or a person. Credits still unsettled count as `to_confirm` for the bank source (3.3). |
| **S-17** | High | Bank accounts are keyed by the printed bank name and the last 4 digits; IFSC and full numbers are read but unused; any number after "a/c" in a narration becomes a borrower account (`facts.py` `_accounts`). | VF-10 | **One account-matching step**, the account counterpart of the person matching in VF-09: key on the full account number where printed, else bank (from the IFSC or a bank-name alias list) and last 4 digits. A number in a narration becomes an account only when the narration shows a transfer to the borrower's own account (shared with S-22). |
| **S-32** | High | An error in any one check aborts the whole run and leaves stale findings (`crosschecks.py` `evaluate`). | Every field | **Isolate each field.** An error in one field's evaluation gives that field the outcome `error` ("could not be evaluated", 3.4), logged with its cause. The other fields still run, and the board shows which field failed to run. |
| **S-33** | High | Findings are not compared with RBL's recorded discrepancies, and a dismissal is free text only (`xv.py`, `reference.py`). C4 and C5 cannot be scored. | Scoring the PoC | Map each discrepancy in RBL's record to a **field × scope** (for example VF-05, FY 2024-25). The field-wise model makes this one-to-one, where pair rules made it one-to-many. Dismissals take a coded reason (extraction error, matching error, within RBL's tolerance, genuine but acceptable), so false alarms can be counted per field. |

### 9.2 Deferred in the review, but they touch fields mapped here

| ID | Severity | Gap | Field | Proposed fix |
|---|---|---|---|---|
| S-20 | Low | Bureau facility status (closed, written off, settled) is read but ignored, so loans closed years ago fail OB-01. | VF-11 | Leave out of the reconciliation the bureau facilities whose `credit_facilities[].status` shows them closed; show them separately for information. |
| S-21 | Low | ID-04 takes every related party in the bureau report as a promoter. | VF-09 | Count a bureau related party as a member only when its `relationship` names a director, partner, proprietor or promoter. |
| F-19 (field-level) | High | The memorandum lists the first directors, not the current board. | VF-09 | Add the directors who sign the audited statements (`board_directors`) as the current-board source, and keep the memorandum as the first directors. |

### 9.3 Found while mapping: several bank accounts (not in the review)

A borrower often banks with several lenders, for example SBI, PNB and HDFC. Today each statement becomes an account (bank name + last 4 digits), readiness asks for 12 months of every account, cleansed credits are summed across accounts, and transfers between the borrower's own accounts are left out of turnover. Two gaps remain.

| ID | Severity | Gap | Code | Affects | Proposed fix |
|---|---|---|---|---|---|
| **N-01** | High | **One short or closed account limits every account.** A month counts towards bank turnover only when every account's statements cover it (`set.intersection` of each account's months, `facts.py` `_turnover` and `_months`). If PNB's statement covers 6 months, bank turnover uses those 6 months for SBI and HDFC too. An account closed mid-year has the same effect: every month after its closure drops out for all accounts. | `facts.py` (`_turnover`, `_months`) | VF-05 bank, completed years and year to date | A month counts when **every account open in that month** is covered. An account's open period comes from its statement (account opening or closing date where printed, else its first and last transaction, with a closing balance of nil for a closed account). An account closed or not yet opened in a month does not block the others. The card names any account whose months are missing. |
| **N-02** | High | **Own-account transfers are missed when a credit is already labelled.** Pairing (an equal amount out of one account and into another within a few days) looks only at transactions still labelled `other_debit` or `other_credit`. An NEFT or RTGS credit is first labelled `customer_receipt` (S-22), so it is never paired, and an SBI-to-HDFC transfer whose narration shows no account number counts as sales. A transfer in from an account not on file has no matching debit and cannot be paired at all. | `txn_intel/classify.py` (`_pair`, `_lookup_hit`) | VF-05 bank (turnover overstated); VF-10 | Run pairing **before** the default customer-receipt label, across every account on file, and let a pair override a low-confidence label. A credit whose narration names the borrower (or a known own account) but has no matching debit is `own_transfer_in` to an account not on file: left out of turnover and reported to VF-10 as a possible undeclared account. |

These sit alongside S-15 (overlapping statements of one account) and S-17 (one account under two bank-name spellings), which also matter most when there are several banks.
