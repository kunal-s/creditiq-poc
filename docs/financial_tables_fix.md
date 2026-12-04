# Financial statement tables: problems and fixes

Status: proposal. Two decisions are recorded (see [Decisions](#decisions)); one item is still open. Covers how the balance sheet, profit and loss statement and cash flow statement are found and read from financial-statement PDFs.

## How tables are read today

Tables are read by rules alone. No model is called.

- Each statement has a list of layout variants in [`config/ingestion/fields.yaml`](../config/ingestion/fields.yaml#L135-L244). Each variant has:
  - a `page_match` pattern that the page must contain;
  - a `start` pattern for the column-header line;
  - an optional `end` pattern;
  - column header patterns.
- [`run.py`](../services/ingestion/ingestion/stages/extract/run.py#L105) tries the variants in order and keeps the first one that returns a table.
- Inside a variant, [`_find_header`](../services/ingestion/ingestion/stages/extract/tables.py#L128) takes the first page where both `page_match` and `start` are found.
- [`build_table`](../services/ingestion/ingestion/stages/extract/tables.py#L150) then:
  - places each column by the x-position of its header word;
  - reads rows until the `end` pattern;
  - reads past the first page only when the variant sets `multi_page: true`.
- When no variant matches, the table is reported as `table_not_found`.

## Problems found in testing

### 1. The P&L is missed when its layout differs from the template

The test document had a P&L that spanned two pages and was headed differently from what the rules expect. The rules require all of the following:

- The heading match and the header line are on the same page.
- The heading is worded exactly `STATEMENT OF PROFIT AND LOSS FOR THE YEAR` or `PROFIT & LOSS STATEMENT FOR THE PERIOD`.
- The header line reads like `Year ended 31 … Year ended 31`, with a set number of header lines and a header cell that reads exactly `Year`.
- The table ends at `^EBITDA` or `^Notes referred to above`.

Any other wording or layout gives `table_not_found`.

### 2. A table that runs onto a second page is cut off, and still reported as found

Only the filed-format (XBRL) variants set `multi_page: true`. Every other variant stops at the end of its first page ([`tables.py:167`](../services/ingestion/ingestion/stages/extract/tables.py#L167)). When such a P&L continues onto the next page:

- the rows on that page are dropped;
- the table is still reported as `found`;
- nothing records that the `end` pattern was never reached.

This is worse than `table_not_found`, because the gap is not visible.

### 3. The first match wins

Both the variant and the page are chosen by first match. Pages are never compared, so the reader can pick the wrong one: a standalone statement when the consolidated one was wanted, the notes, or a summary page that repeats the heading.

The system also never records whether the statement it read is consolidated or standalone. The relationship manager uploading the report usually does not know either, so the system has to work it out.

### 4. There is no fallback when the rules fail

Fields have a recorded model fallback ([`llm_extract.fill`](../services/ingestion/ingestion/stages/extract/llm_extract.py#L45)). Tables do not. A table the rules miss stays missing.

### 5. Figures are not checked when the table is built

The balance-sheet check (`BS_BALANCES`, [`arithmetic.py:283`](../services/ingestion/ingestion/integrity/arithmetic.py#L283)) runs later, as an integrity check on the document. Nothing checks at extraction time whether the table was read correctly.

## Proposed fixes

### Fix 1: Make the rules more forgiving (configuration only)

- **Heading:** one pattern covers the common wordings, for example `(?:STATEMENT OF )?PROFIT\s*(?:AND|&)\s*LOSS(?: STATEMENT)?`. It replaces the two exact phrases.
- **Multi-page:** set `multi_page: true` on the balance sheet and P&L variants. The builder already handles a header repeated on the next page.
- **Column header:** accept the common forms as header cells: `Year ended`, `For the year ended`, `FY 2025-26`, `31.03.2026`, and so on. `^Year$` is no longer the only match.
- **End of table:** stop at any of several markers:
  - `EBITDA`
  - `Notes referred to above`
  - `As per our report of even date`
  - `Significant accounting policies`
  - the heading of the next statement

Each change is published as a new configuration version. The failing test document is added as a test fixture before the rules change.

### Fix 2: Report tables that stop early

When a variant has an `end` pattern and the reader runs out of pages before reaching it, report the table as `found_incomplete`, not `found`. This closes the silent gap in problem 2. It needs a small change in `build_table` and a new status in the extraction contract and on screen.

### Fix 3: Check the figures when each table is built

- **One shared function.** Move the accounting identities into one function that extraction and the integrity checks both call:
  - balance sheet: total assets = total equity and liabilities;
  - P&L: total income − total expenses = profit before tax;
  - P&L: profit before tax − tax expense = profit after tax.
- **Both periods.** Run the identities on both the current and the previous period columns.
- **Tolerance.** Allow for rounding according to the printed unit. A statement printed in lakhs or crores will not agree to the paisa.
- **Two questions, kept apart.**
  - Extraction asks whether the table was read correctly.
  - Integrity asks whether the document itself adds up.

  A failure on a text PDF may be a real defect in the document, not a reading error, so a failed identity is never corrected quietly. It marks the table for review.
- **Used by fixes 4 and 5.** The result ranks candidate reads in fix 4 and triggers the fallback in fix 5.

### Fix 4: Find the statements first, then read them

- **Score every page** as balance sheet, P&L, cash flow, notes or auditor's report. Use weighted signals; the weights live in configuration:
  - headings;
  - key line items, for example `Revenue from operations`, `Total assets` and `Cash flows from operating activities`;
  - how many numbers are on the page;
  - whether the page says consolidated or standalone.
- **Pick a page range.** Choose a continuous range of pages for each statement and run `build_table` on that range only.
- **Keep the best read, not the first.** Run every layout variant on the range and rank the results:
  1. the end marker was reached;
  2. the figures balance (fix 3);
  3. the most rows were read.

#### Telling consolidated from standalone

The relationship manager is not asked which kind of report was uploaded. The system finds out and records it.

- **Find the basis of each statement.** Look for these signals, with the weights in configuration:
  - the heading: `Consolidated Balance Sheet`, `Standalone Statement of Profit and Loss`, and so on;
  - the auditor's report title: `Independent Auditor's Report on the Consolidated Financial Statements`;
  - line items that appear only in consolidated accounts: `Non-controlling interest`, `Minority interest`, `Share of profit of associates / joint ventures`, `Goodwill on consolidation`.

  When no signal is present, the statement is treated as standalone and recorded as "standalone (not stated)". Most business-banking borrowers file standalone accounts only.
- **Keep statements of the same basis together.** The balance sheet, P&L and cash flow statement used for one assessment must all be consolidated or all be standalone. They are never mixed.
- **When the report has only one basis:** read it and record which one it is.
- **When the report has both:**
  - read both sets and tag every table with its basis;
  - use one set for the ratios and the assessment. By default this is standalone, because the facility is lent to the borrowing entity itself. The choice is a configuration setting for each document type;
  - keep the other set on screen as supporting evidence.
- **Show the basis on screen and in the outputs**, so the reviewer and the credit memo always say which accounts the figures came from.
- **Contract change:** each extracted table gains a `basis` field (`consolidated`, `standalone` or `standalone_not_stated`).

### Fix 5: Model fallback for tables

Decided: when the rules cannot read a table correctly, a model may read it.

- **When it runs:**
  - the table is not found;
  - the table stopped early (fix 2);
  - the figures do not balance (fix 3).
- **What the model sees:** only the page range from fix 4. It returns rows in the table's schema, with a page reference for each row.
- **Grounding:** every number the model returns must appear in that page's text, or the answer is rejected.
- **Checks:** the identities from fix 3 run on the model's answer.
- **Shown on screen:** rows read by the model are marked as such, so a reviewer can see where they came from.
- **Scanned pages:** a vision model is used only where OCR loses the layout.

The fallback must follow the existing rules:

- It is switched on per table in configuration, as fields are today.
- Model responses are recorded and replayed.
- The only sampling parameters sent are the `temperature` and `seed` named in `config/ingestion/llm.yaml`.
- Each document is read on its own, never against another document's values.

## Order of work

| Step | Fixes | Effort | Result |
|------|-------|--------|--------|
| 1 | Fixes 1 and 2 | About a day | The failing test case is read; tables cut off at a page break are reported, not hidden |
| 2 | Fix 3 | Small: mostly moving existing logic | Reading errors are caught; gives fixes 4 and 5 a measure of a good read |
| 3 | Fix 4 | Larger: a new step before table reading | The right pages are chosen; each statement is labelled consolidated or standalone without asking the relationship manager |
| 4 | Fix 5 | Larger | Tables the rules miss are recovered, with every figure grounded and checked |

Fix 5 comes last on purpose: a model answer is accepted only when it is grounded in the page and passes the checks from fixes 3 and 4.

## Decisions

1. **Consolidated or standalone.** The relationship manager will not know at upload which kind of report it is. The system identifies the basis of each statement and handles both cases (fix 4, "Telling consolidated from standalone"). When a report has both, standalone is used for the assessment by default. This is a configuration setting.
2. **Model reading of tables.** A model may read a table when the rules fail. Fix 5 goes ahead, under the safeguards listed there.

## Open question

1. **Test document.** The PDF from the failing test is needed as a fixture for fixes 1 and 2.
