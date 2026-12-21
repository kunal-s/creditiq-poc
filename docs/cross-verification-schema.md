# Cross verification: configuration schema

Status: revised after review, 29 Nov 2026. Nothing in the code has changed yet.
Companion to `docs/cross-verification-architecture.md`, which defines verification fields, source statuses and outcomes. This document fixes how a verification field is written in configuration.

## 1. Principle

A verification field is **one fact about the borrower and the documents that state it**. Every field is worked out in the same four steps, and each step has its own keys with a closed list of values:

| Step | Question | Keys |
|---|---|---|
| 1. Collect | Which document and field gives the value? | `from`, `derive`, `only`, `optional`, `role` |
| 2. Combine | How do a source's values become one value per period? | `grain`, `combine`, `coverage` |
| 3. Window | Which periods are compared? | `windows` |
| 4. Compare | How is agreement decided? | `compare` |

Two rules keep it predictable:

- **Each source says its own grain and operation.** An audited statement is already a year; GSTR-3B returns must be added up to one. The operation belongs to the source, not to the field.
- **Compare belongs to the window.** The same field can be judged in completed years and only shown in the year to date.

## 2. Keys

### 2.1 Collect

| Key | Meaning | Values |
|---|---|---|
| `from` | Where the value is printed | `document_type.field`, `document_type.table.column`, `document_type.line:<statement line>` (a line from `config/statements.yaml`) |
| `derive` | A value worked out by code from extracted data | A named resolver: `pan_from_gstin`, `cleansed_credits`, `recurring_instalments`, `own_accounts_in_narration` |
| `rows` | Which table rows count | A named row set: `gst_outward` (GSTR-3B 3.1 rows (a) to (c)) |
| `only` | Which list members count | A named filter: `directors_and_promoters` |
| `optional` | Absence is not reported | `true` for document types outside the checklist, or fields not always printed |
| `role` | Whether the source is judged | `judged` (default), `reference` (shown beside the others, never judged) |
| `enabled` | Switched off without deleting it | `false` |

### 2.2 Combine

| Key | Meaning | Values |
|---|---|---|
| `grain` | What one value covers | `document` (no period), `year`, `month`, `return_period` (a month or a quarter, read from each return's own `tax_period`) |
| `combine` | How values become one per window | `each`: every copy is its own value (identifiers, names)<br>`as_is`: one value must cover the whole window, else the source sits out as not applicable<br>`sum`: adds every whole period inside the window; `part_period` if one is missing<br>`latest`: the value at the window's end (balances) |
| `coverage` | When a month counts as covered | `every_account`: only when every bank account's statement covers it |

`sum` adds **periods, not copies**. Before adding, one value is kept per source per period (per account for bank): a revised statement replaces the original, a return uploaded twice counts once, overlapping bank statements count each month once.

### 2.3 Window

| Window | Keys | Meaning |
|---|---|---|
| `completed_years` | `count` | The last `count` completed financial years before the case's `as_of` date, each compared on its own. `count: 2` is last year and the year before. Each year is an independent window: if a source is missing or not yet due for one year, that year's source shows `missing_document` or `not_yet_due` while the other year's comparison still runs. |
| `year_to_date` | `to`, `snap` | From 1 April of the year `as_of` falls in, to `last_full_month` (the month before `as_of`'s month). `snap: coarsest_grain` ends the window at the last full quarter for every source when any source turns out to be quarterly — determined from the `tax_period` values of the uploaded returns for the case, not from the source's configured `grain`. A case whose GSTR-3B returns all carry monthly periods is treated as a monthly filer even though the source can be quarterly. |

Windows are always counted from the case's `as_of` date, never from the clock (hard rule 5).

### 2.4 Compare

| Key | Values |
|---|---|
| `method` | `exact` (identical), `name` (similar names; a bank's shortened name counts as a prefix), `name_parts` (names matched part by part), `amount` (within a tolerance), `none` (shown side by side, never judged) |
| `tolerance` | A name from `config/tolerances.yaml` (2.5) |

### 2.5 Tolerances: percentage, amount or both

Today a tolerance has one `value` and a `unit` (`%`, `ratio`, `days`), and the engine treats every amount tolerance as a percentage. A percentage alone fails at both ends: on small figures a few thousand rupees is a large percentage, and on large figures 1% can be crores. Each amount tolerance should therefore carry a percentage, an amount, or both:

```yaml
tolerances:
  - {key: turnover_variance,     label: Turnover variance between sources,
     percent: 1, amount: 100000, pass_when: either, source: provisional}
  - {key: profit_variance,       label: Book profit against the income tax return,
     percent: 10, amount: 200000, pass_when: either, source: provisional}
  - {key: facility_amount_match, label: Sanctioned amount between sources,
     percent: 5,                 source: provisional}            # percentage only
  - {key: name_match,            label: Minimum name similarity,
     ratio: 0.90,                source: provisional}             # not an amount
```

| Key | Meaning |
|---|---|
| `percent` | Largest gap as a percentage of the larger value |
| `amount` | Largest gap in rupees, after every source is converted from lakh or crore |
| `pass_when: either` | Agrees within the percentage **or** the amount: the amount is a floor for small figures |
| `pass_when: both` | Agrees only within **both**: the amount is a cap on large figures |
| One of the two given | That one alone applies, as every tolerance does today |

The gap is the largest value minus the smallest among the judged sources; the percentage is the gap over the largest. The finding states both, for example "Difference ₹3.2 lakh (0.7%), within 1% or ₹1 lakh". The figures above are placeholders: all tolerances stay `provisional` until the bank supplies its working tolerances.

### 2.6 Sets

A field with `kind: set` is a list: directors, bank accounts, lenders. It is checked in two steps:

1. **Members.** `match_on` says how one member is recognised across documents, in order (for directors: DIN, then PAN, then name). The first key that is present in both documents identifies the person; the remaining keys and all attributes are then checked independently and may generate their own findings. A DIN match does not suppress a PAN discrepancy — both the identity and the attribute discrepancy are reported. `lists` says where each list comes from; `side: declared | evidenced` marks the two sides of a list where one should account for the other. `report` says which gaps are findings.

   **Matching algorithm when falling back to name.** DIN and PAN are unique identifiers, so a DIN or PAN match is unambiguous. When the fallback is name and a list has more than one member, the algorithm finds the globally best pairing across all members — not a greedy one-by-one assignment. Each member is assigned to at most one counterpart; the assignment maximises total similarity across all pairs; and a pairing is accepted only if its similarity meets the `name_match` threshold. A member with no counterpart above the threshold is reported as unmatched. This ensures that two directors whose names are dissimilar (for example "Alok Raj" and "Lehen Zehra") are never cross-matched, even if one name happens to be the closest available option for the other.
2. **Attributes.** For each matched member, a detail is checked like a small field, with the same `sources`, `combine` and `compare` keys.

**Row deduplication before member matching.** When `match_on` names a table column that can repeat across rows — for example a borrower declaring two facilities from the same lender in the `existing_facilities_declaration.facilities` table — rows are grouped by that key value before member matching. Each unique key value becomes one member; attributes (such as `sanctioned_amount`) are then computed across all rows for that member using the specified `combine` operation (`sum` aggregates across the group). Member matching therefore compares distinct lenders, not individual facility rows.

**Document-level key attribution.** When a source's match key is a document-level field rather than a table column — for example `sanction_letter.lender_name`, which names the issuing bank once at the top of the document rather than in each table row — all facility rows in that document are attributed to that document's key value when computing attributes. Each uploaded sanction letter contributes one member (its `lender_name`) with attributes summed across its own facilities rows.

## 3. Defaults and fixed rules

Values every field and source takes unless it says otherwise, so a simple field such as VF-01 lists only its sources.

```yaml
defaults:
  grain: document
  combine: each
  compare: {method: exact}
```

| Line | Meaning | Example |
|---|---|---|
| `grain: document` | One value per document, with no period | A PAN card gives one PAN. Turnover overrides it with `grain: year`. |
| `combine: each` | Every copy is its own value; nothing is added | 12 GSTR-3Bs give 12 GSTINs, all compared. Turnover overrides it with `sum` or `as_is`. |
| `compare: {method: exact}` | Values must be identical | PAN, GSTIN, CIN. VF-04 overrides it with `method: name`. |

These are true defaults that a field may override. `accept_values` and `source_label` (§3.1, §3.2) are rules no field should change — they are fixed in code, not in this configuration block, so an administrator cannot accidentally disable them.

### 3.1 `accept_values`

A value reaches the system in one of three ways:

- **extracted**: read from its own document;
- **confirmed**: a person checked or corrected it;
- **filled**: found by the fill step on another page, because its own document left it empty.

Only extracted and confirmed values count toward agreement. A filled value is shown with the status `to_confirm` until a person confirms it, so a value the system found elsewhere cannot make a field agree by itself.

### 3.2 `source_label`

A filled value can be stored against one document but printed on another. For example, the audited statement for FY 2024-25 does not print revenue; the fill step finds a revenue figure on the ITR's P&L page and stores it on that audited statement as its line.

Without this rule, turnover would show "Audited statements: 48.2 Cr", which is really the ITR's figure, and the ITR would agree with itself. With `printed_document` the value is labelled by the page that printed it ("ITR, page 4"), so it cannot stand in for the audited figure.

The same applies to identity values: a PAN found by the sweep on a sanction letter is labelled by that page, not counted as a declared sanction-letter source. Both cases were found on the restructure branch (`engine/pending.py`, `statements._found_elsewhere`).

## 4. How periods and returns are handled

### 4.1 Example: `as_of` 27 Nov 2026

| Source | `grain`, `combine` | Completed years: FY 2025-26, FY 2024-25 | Year to date, monthly filer | Year to date, quarterly filer |
|---|---|---|---|---|
| Audited statements | year, as_is | One value per year | not applicable | not applicable |
| ITR | year, as_is | One value per year (AY 2026-27 is FY 2025-26) | not applicable | not applicable |
| GSTR-9 | year, as_is | One value per year | not applicable | not applicable |
| GSTR-3B | return_period, sum | 12 months or 4 quarters added | Apr to Oct, 7 returns added | Apr to Sep, 2 quarters added |
| Bank credits | month, sum, every_account | `part_period`: statements cover Nov 2025 to Oct 2026 | Apr to Oct, all accounts added | Apr to Sep, all accounts added |
| Window shown as | | Apr 2025 to Mar 2026; Apr 2024 to Mar 2025 | Apr to Oct 2026 | Apr to Sep 2026 (GSTR-3B is filed quarterly) |

### 4.2 GSTR-3B, monthly and quarterly

- Each return brings its own period: `tax_period` "Oct" is one month, "Jul-Sep" is three. The restructure branch already splits GSTR-3B by month or quarter, and the engine maps each return to its months without dividing a quarter's figure.
- A return counts only when its whole period lies inside the window.
- A window is complete when every month in it is covered by some return. Otherwise the source is `part_period`, showing the months it covers.
- A borrower may switch between monthly and quarterly filing at the start of a quarter; each return still covers its own months.
- Two returns covering the same month (a monthly July and a quarterly Jul to Sep) are marked for the analyst to confirm; neither is added twice.
- A return whose due date falls after `as_of` is `not_yet_due`, not missing.

### 4.3 Early in the year

- With `as_of` in April, the year to date is empty and shows as not applicable.
- Until about October, last year's audited statements and ITR may not be due. Those sources show `not_yet_due` for that year; the window does not move back a year.

### 4.4 Where the source statuses come from

| Status | Set when |
|---|---|
| `used` | The source has a value for the window |
| `to_confirm` | The value was found by the fill step and waits for a person |
| `not_found` | The document is present but the value was not extracted |
| `missing_document` | A required document is absent |
| `part_period` | `sum` lacks a period inside the window |
| `not_yet_due` | The document or return is not yet due at `as_of` |
| `replaced` | A revised document or return replaced this one |
| `set_aside` | A person excluded the value, with a reason |
| `not_required` | An `optional` source is absent, or `as_is` cannot fill the window |

## 5. The verification fields

A source that works today has no comment. A source that needs extraction or engine work is tagged `# needs:`. A source the model reads, and that the latest run could not confirm, is tagged `# check:`. Section 5.1 gives the status of every source.

```yaml
verification_fields:

  # ------------------------------ Identity ------------------------------

  - id: VF-01
    title: Entity PAN
    area: identity
    sources:
      - from: company_pan.pan
      - {from: certificate_of_incorporation.pan,          optional: true}
      - from: income_tax_return.pan
      - {from: itr_acknowledgement.pan,                   optional: true}   # a separate acknowledgement only; one filed with its computation is part of the ITR
      - {from: form_26as.pan,                             optional: true}
      - {from: gstr_3b.gstin,                             derive: pan_from_gstin}
      - {from: gstr_9.gstin,                              derive: pan_from_gstin, optional: true}
      - from: commercial_bureau_report.pan
      - {from: commercial_bureau_report.gstin,            derive: pan_from_gstin}
      - from: existing_facilities_declaration.pan
      - {from: existing_facilities_declaration.gstin,     derive: pan_from_gstin}
      - {from: case_documents.pan,                        optional: true}

  - id: VF-02
    title: GSTIN
    area: identity
    sources:
      - from: gstr_3b.gstin
      - {from: gstr_9.gstin,                              optional: true}
      - from: commercial_bureau_report.gstin
      - from: existing_facilities_declaration.gstin
      - {from: case_documents.gstin,                      optional: true}

  - id: VF-03
    title: CIN
    area: identity
    sources:
      - from: certificate_of_incorporation.cin
      - from: memorandum_articles_of_association.cin     # check: model-read
      - from: commercial_bureau_report.cin
      - from: existing_facilities_declaration.cin
      - {from: case_documents.cin,                        optional: true}

  - id: VF-04
    title: Legal name
    area: identity
    compare: {method: name, tolerance: name_match}
    sources:
      - from: certificate_of_incorporation.company_name
      - from: memorandum_articles_of_association.company_name
      - from: board_resolution_borrowing.company_name
      - from: company_pan.company_name
      - from: income_tax_return.taxpayer_name            # check: model-read
      - {from: itr_acknowledgement.name,                  optional: true}   # check: model-read
      - from: gstr_3b.legal_name
      - {from: gstr_9.legal_name,                         optional: true}
      - from: audited_financial_statements.company_name  # check: model-read
      - from: bank_statement.account_holder_name         # check: model-read (2 of 3 statements)
      - from: commercial_bureau_report.company_name
      - from: existing_facilities_declaration.company_name
      - from: sanction_letter.borrower_name
      - {from: case_documents.legal_name,                 optional: true}

  # ------------------------------ Turnover and profit ------------------------------

  - id: VF-05
    title: Turnover
    area: turnover
    windows:
      completed_years: {count: 2,
                        compare: {method: amount, tolerance: turnover_variance}}
      year_to_date:    {to: last_full_month, snap: coarsest_grain,
                        compare: {method: none}}
    sources:
      - {from: audited_financial_statements.line:revenue_from_operations, grain: year, combine: as_is}
      - {from: income_tax_return.line:turnover,                           grain: year, combine: as_is}   # needs: computation table read; Part A-P&L read
      - {from: gstr_9.total_outward_taxable_value,                        grain: year, combine: as_is, optional: true}
      - {from: gstr_3b.outward_supplies.taxable_value, rows: gst_outward, grain: return_period, combine: sum}
      - {derive: cleansed_credits,                     grain: month, combine: sum, coverage: every_account}   # includes GST

  - id: VF-07
    title: Profit before tax
    area: turnover
    # no year_to_date window: profit before tax is an annual figure; audited statements and ITR do not carry partial-year values
    windows:
      completed_years: {count: 2,
                        compare: {method: amount, tolerance: profit_variance}}
    sources:
      - {from: audited_financial_statements.line:profit_before_tax, grain: year, combine: as_is}
      - {from: income_tax_return.line:profit_before_tax,            grain: year, combine: as_is}   # needs: computation table read (the sheet prints "Net Profit Before Tax as per P & L a/c"); Schedule BP item 1
      - {from: income_tax_return.gross_total_income,                grain: year, combine: as_is, role: reference}   # interim, shown beside; check: model-read
      - {from: itr_acknowledgement.total_income,                    grain: year, combine: as_is, role: reference, optional: true}   # interim, shown beside; check: model-read

  - id: VF-08
    title: Prior-year figures
    area: financials
    enabled: false                                      # FS-01
    lines: [revenue_from_operations, profit_after_tax, net_worth, total_borrowings]   # one comparison per line; net_worth and total_borrowings are derived lines (config/statements.yaml)
    windows:
      completed_years: {count: 2,                       # a year is compared once the next year's statements are present
                        compare: {method: amount, tolerance: comparatives_variance}}
    sources:
      - {from: "audited_financial_statements.line:{line}", column: current_period,  grain: year, combine: as_is}
      - {from: "audited_financial_statements.line:{line}", column: previous_period, grain: year, combine: as_is}   # dated to the year before its statement

  # ------------------------------ Sets ------------------------------

  - id: VF-09
    title: Directors and promoters
    area: identity
    kind: set
    members:
      match_on: [din, pan, name]
      lists:
        - from: director_kyc.person_name                  # check: model-read; one document per ID page, so a director can appear twice
        - from: memorandum_articles_of_association.directors.name   # check: model-read
        - {from: commercial_bureau_report.related_parties.name, only: directors_and_promoters}   # needs: filter on relationship
        - {from: board_resolution_borrowing.authorized_persons, enabled: false}                   # BR-02
      report: missing_from_a_list
    attributes:
      din:
        sources: [director_kyc.din, memorandum_articles_of_association.directors.din]
      pan:
        sources: [director_kyc.pan, commercial_bureau_report.related_parties.pan]
      name:
        compare: {method: name_parts, tolerance: name_match}
        sources: [director_kyc.person_name,
                  memorandum_articles_of_association.directors.name,
                  commercial_bureau_report.related_parties.name]

  - id: VF-10
    title: Bank accounts
    area: accounts
    kind: set
    members:
      match_on: [account_number, bank_and_last4]          # bank_and_last4: bank_statement.bank_name against bank_accounts.bank
      lists:
        - {from: bank_statement.account_number,                                side: evidenced}   # check: model-read (2 of 3 statements)
        - {from: existing_facilities_declaration.bank_accounts.account_number, side: declared}
        - {derive: own_accounts_in_narration, side: evidenced, enabled: false}   # needs: engine reads new accounts from narrations
      report: [declared_without_statement, statement_not_declared]               # BA-01, BA-02

  - id: VF-11
    title: Existing obligations
    area: obligations
    kind: set
    members:
      match_on: [lender]
      lists:
        - from: existing_facilities_declaration.facilities.lender
        - from: sanction_letter.lender_name
        - from: commercial_bureau_report.credit_facilities.lender
        - {derive: recurring_instalments}                                         # OB-02
      report: missing_from_a_list
    attributes:                                           # each added up per lender across its facilities
      sanctioned_amount:
        combine: sum
        compare: {method: amount, tolerance: facility_amount_match}
        sources: [existing_facilities_declaration.facilities.sanctioned_amount,
                  sanction_letter.facilities.sanctioned_amount,
                  commercial_bureau_report.credit_facilities.sanctioned_amount]
      outstanding:                                        # different "as on" dates
        combine: sum
        compare: {method: none}
        sources: [existing_facilities_declaration.facilities.outstanding,
                  commercial_bureau_report.credit_facilities.outstanding]
      instalment:
        combine: sum
        compare: {method: none}
        sources: [existing_facilities_declaration.facilities.emi,
                  sanction_letter.facilities.emi,
                  {derive: recurring_instalments.typical_amount}]
```

### 5.1 Where each source stands

**Configuration.** Every document type and field named above exists in all three of:
- `config/ingestion/document_types.json`, as a field, a table column, or an item key such as `directors.name` and `directors.din`;
- `config/ingestion/fields.yaml`;
- the engine's `config/document_types.yaml`.

Every statement line exists in `config/statements.yaml`. `net_worth` and `total_borrowings` are derived lines there.

**Latest run.** Case BBG-2026-000009 was re-extracted on 27 Nov 2026 on the `feature/ingestion-restructure` code (`8718f82`), with the `itr_computation` wording for a CA's computation sheet added to `config/ingestion/keywords.yaml`. Each ITR file is now one `income_tax_return` document again, pages 1 and 2. Model answers came only from recordings. The model now asks some questions differently, and those questions had no recording, so a field the model reads is **Not confirmed** until a live run is recorded.

| Status | Sources |
|---|---|
| **Extracted** (read by rules) | `company_pan` pan and name.<br>`certificate_of_incorporation` pan, cin and name.<br>`commercial_bureau_report` pan, gstin, cin and name; `credit_facilities` (lender, sanctioned amount, outstanding); `related_parties` (name, relationship, pan).<br>`existing_facilities_declaration` pan, gstin, cin and name; `facilities` (lender, sanctioned amount, outstanding, emi); `bank_accounts` (bank, account number).<br>`board_resolution_borrowing` company name and authorised persons.<br>`gstr_3b` gstin and legal name (19 of 19); `outward_supplies` meets its table check, 19 of 19.<br>`audited_financial_statements` profit and loss and balance sheet meet their table checks, 3 of 3. This covers revenue from operations, profit before tax and the current and previous columns.<br>`sanction_letter` borrower, lender and `facilities`.<br>`bank_statement` transactions, 3 of 3.<br>`income_tax_return.pan`, 3 of 3. |
| **Not produced** | `income_tax_return` turnover and profit-before-tax lines. The `income_computation` table is not read from the CA's computation sheet: its columns are headed "Sch.No Rs. Rs. Rs.", not particulars and amount. Its profit line, "Net Profit Before Tax as per P & L a/c", is also not among the `itr_lines` wordings. |
| **Not confirmed** (read by the model) | `audited_financial_statements.company_name`.<br>`bank_statement` account number, holder name and bank name, for 2 of 3 statements.<br>`director_kyc` person name, pan and din.<br>`memorandum_articles_of_association` cin and `directors`.<br>`income_tax_return` taxpayer name, assessment year, gross total income and total income.<br>The run of 24 Nov, on the earlier code, had these values. |
| **Not in the case** | `gstr_9`, `form_26as`. These are optional sources. |
| **Engine** | `case_documents`, `cleansed_credits`, `recurring_instalments`, `own_accounts_in_narration`. These come from the engine, not from extraction. |

Two more changes show in the latest run:
- `director_kyc` now gives one document per ID page: 10 documents from 11 pages, where the earlier code gave 5. A director can therefore appear twice in VF-09, and `match_on` brings the two together.
- `audited_financial_statements` reads no `cash_flow` table. Nothing in this list uses it.

## 6. Not in this list

- **VF-06** (year-to-date turnover) is VF-05's `year_to_date` window.
- **ID-07** (constitution against PAN type) moves to extraction checks.
- **OB-03, BR-01, BR-03, BR-04, FS-02** stay as relationship rules in their own list (`docs/cross-verification-architecture.md`, §4, class C).

## 7. What needs work before every source is live

| Source | Needed | Layer |
|---|---|---|
| ITR computation table (VF-05, VF-07) | Read `income_computation` from a computation sheet whose columns are headed "Rs.", and add "net profit before tax as per p & l" to the `itr_lines` profit wordings (`config/statements.yaml`) | Extraction |
| Model-read sources (§5.1, Not confirmed) | Run the case live once so the new questions are recorded, then confirm the values | Extraction (recordings) |
| ITR turnover (VF-05) | Read Part A-P&L, row "Revenue from operations" | Extraction |
| ITR profit before tax (VF-07) | Read Schedule BP item 1, "Profit before tax as per statement of profit and loss"; Part A-P&L as fallback. Until then gross total income is shown as a reference. | Extraction |
| Bureau related parties, directors only (VF-09) | Keep rows whose relationship is director or promoter | Engine |
| Accounts in narrations (VF-10) | Read account numbers not already known from transfer narrations | Engine |
| `accept_values`, `source_label` (3.1, 3.2) | Label filled values by the page that printed them; start them as `to_confirm` | Engine |
| Tolerances (2.5) | Percentage and amount, with `pass_when`, in `config/tolerances.yaml` and the evaluator | Configuration and engine |
| GSTR-3B for completed years (VF-05) | The checklist asks for 12 rolling months. Ask by financial year (last 2 years plus the year to date), or rely on GSTR-9 | Readiness |

Until then, those sources show as `not_found` or stay switched off. Every other source is extracted on the latest run (§5.1).

## 8. Configuration and code

- **Configuration** chooses only from closed lists: document fields, `grain`, `combine`, window names, compare methods, tolerance names, row sets, filters and `derive` names.
- **Code** provides each named item: the resolvers behind `derive`, the filters behind `only`, and the combine, coverage and window logic.
- **Publishing** checks every name against those lists and refuses a version with an unknown name, so a typo fails at publish, not silently at run time. A publish creates a new immutable version (hard rule 4).
- **One source.** `config/verification_fields.yaml`, `config/tolerances.yaml` and `config/crosschecks.yaml` are the only place these settings are kept. A publish from Administration → Settings writes its edits into those files, rewriting only the lines that change and keeping the comments, and then publishes them. It is refused while a file holds changes that are not published yet, so it never overwrites them. To share the settings, commit the files. Another copy of the system takes them by pulling and running `creditiq config publish`. The published versions under the data root (`config_store/versions/`) record which settings each case was checked with; they are never edited and need not be shared. The policy norms and the approval matrix are not written back: a deployment keeps the bank's own in a private directory, never in the repository.
