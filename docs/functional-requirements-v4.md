# CreditIQ for RBL Bank, Business Banking Group: Functional Requirements Document

## Document control

### Document information

| Item               | Value                                                                                   |
| ------------------ | --------------------------------------------------------------------------------------- |
| Document           | PoC Functional Requirements Document (FRD)                                              |
| Current version    | 4.0, draft for review                                                                   |
| Status             | Draft. FRD v3.1 (`docs/functional-requirements.md`) governs the build until this is approved |
| Owner              | _to be named_                                                                           |
| Author             | Delivery team                                                                           |
| Date created       | 29 September 2026 (v3.0)                                                                |
| Date last updated  | 14 December 2026                                                                        |
| Approved by        | _pending_                                                                               |
| Approval date      | _pending_                                                                               |
| Measured by        | The PoC Scope, Success Criteria and Test Plan: tests TC-01 to TC-31, criteria C1 to C9   |

### Revision history

| Version | Date        | Brief description of changes                                                                                                   |
| ------- | ----------- | ------------------------------------------------------------------------------------------------------------------------------ |
| 3.0     | 29 Sep 2026 | First build FRD: features F-00 to F-27 traced to the test plan; architecture decisions AD-1 to AD-6                             |
| 3.1     | 30 Sep 2026 | One case workspace whose tabs follow the processing order; interim spread and on-screen CAM decided                            |
| 3.1 (amended, unversioned) | 6 Oct – 4 Dec 2026 | Document processing moved to a Python service; cross-checks board and Administration Settings; CAM and PD note downloads; spread moved to Financials and Policy; CAM sections and templates; money unit; case document types and gap fields; page-level classification and extraction; cross-verification facts |
| 4.0     | 14 Dec 2026 | Restructured to the standard FRD layout. States what the system must do and how acceptance is judged; method, file layout and build history moved to the design documents (Appendix C). Added references, operating environment, non-functional requirements, glossary and open decisions. Scope contradictions in 3.1 listed for decision (§8.2) |

From version 4.0, any change to a requirement raises the version and adds a row here. Changes to method or file layout go to the design documents and do not change this document.

### Approvals

| Role                                   | Name | Signature | Date |
| -------------------------------------- | ---- | --------- | ---- |
| Delivery lead                          |      |           |      |
| RBL BBG credit sponsor                 |      |           |      |
| RBL reviewer (Credit Manager role)     |      |           |      |

---

## Contents

1. Introduction
2. References
3. Approach
4. Solution overview
5. Functional requirements (F-00 to F-27)
6. Non-functional requirements
7. Assumptions, constraints and dependencies
8. Decisions and open points
- Appendix A: Glossary
- Appendix B: Traceability to the test plan
- Appendix C: Where the design lives

---

## 1. Introduction

### 1.1 Purpose

This document states the functional requirements for the CreditIQ proof of concept (PoC) for RBL Bank's Business Banking Group (BBG). It says what the system must do and how each requirement is accepted. It does not say how the system is built; that is in the design documents (Appendix C).

### 1.2 Conventions

- **Requirement IDs.** Requirements are numbered within their feature: F-05.3 is requirement 3 of F-05. Numbers are kept from version 3.1 so existing tickets still resolve; a requirement moved to the design documents leaves a gap in the numbering.
- **Feature layout.** Each feature has: goal, tests served, dependencies, inputs and outputs, requirements, exceptions (where they matter) and acceptance.
- **Done.** A feature is done when its acceptance checks pass. Its tests pass when they are run on RBL's cases.
- **Configured.** "Configured" means held in the published configuration (§4.5, principle 3), never in code.
- **Where this document is silent,** choose the simplest option that passes the acceptance checks, and record the choice in the pull request.

### 1.3 Background

In Business Banking, a credit application passes through several hands before credit can decide on it. The relationship manager (RM) collects the borrower's documents; the credit team checks the file against the checklist, chases what is missing, reads the key figures out of financial statements, tax returns, GST returns and bank statements, compares them across sources, tests them against policy and writes the Credit Approval Memo (CAM). Most of that work is reading and comparing, and gaps found late send the file back to the customer.

The PoC tests whether CreditIQ can do the preparation, checking and drafting on RBL's own cases, with every figure traceable to its page, so that credit starts from a checked file. Credit remains the decision-maker.

### 1.4 Scope

#### 1.4.1 Outcome

RBL's team watches a live session. An RM pastes a sourcing email and uploads a case file as RBL received it. CreditIQ then:

1. creates the application once the RM confirms it;
2. registers, splits, grades and classifies every document;
3. checks the file against RBL's checklist and produces one consolidated query list;
4. extracts the key fields, each with a confidence score and a link to its source page;
5. cross-checks identity, turnover, bank accounts and existing obligations across sources;
6. evaluates RBL's policy norms and the approving authority;
7. drafts the spread, the CAM and a personal-discussion (PD) question note;
8. compares everything with the record RBL credit made at the time.

#### 1.4.2 Included in scope

| Area                  | What the PoC demonstrates                                                                                                                          | Features           |
| --------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------ |
| Configuration         | Every rule, threshold and template as versioned configuration; the Administrator edits the settings listed in F-00.6 on screen                       | F-00               |
| Case creation         | From a sourcing email or RM notes, with confirmation before creation                                                                                | F-04               |
| Document intake       | Single files, multiple files and ZIP archives; merged PDFs split; duplicates identified; phone upload                                               | F-05, F-06, F-08   |
| Document quality      | A configurable quality gate, with the reason for each re-scan request                                                                               | F-07               |
| Classification        | By content, whatever the file name; mislabelled files and documents attributed to the wrong person identified                                       | F-09, F-10         |
| Completeness          | RBL's checklist by product and constitution; each item satisfied, insufficient or missing; one pre-login query list                                 | F-12 to F-14       |
| Extraction            | Key fields from identity, financial, tax, banking and bureau documents, including partner outputs, with confidence and page evidence                | F-11, F-15 to F-17 |
| Triangulation         | Identity, turnover, bank accounts, existing obligations                                                                                             | F-18, F-19         |
| Financials and policy | Spread year by year with the working-capital assessment; key BBG norms banded against acceptable and marginal values; deviations; approving authority | F-20 to F-22       |
| Outputs               | Draft CAM with citations, reviewed section by section with model-assisted redrafting; PD question note; Word and PDF downloads                     | F-23, F-24         |
| Comparison            | Side by side with RBL's record; scorecard against C1 to C9                                                                                          | F-25, F-26         |
| Live session          | End to end on screen, timed                                                                                                                         | F-27               |

#### 1.4.3 Excluded from scope

- Live integration with any RBL system or partner: GST, bank-statement analysis, bureau, internal screening, CRM, loan workflow, email or messaging. Partner outputs arrive as files.
- Customer consent and OTP-based retrieval of GST, income-tax or banking data.
- The credit recommendation and decision, internal rating, pricing, and executing approval routing or sanction.
- Segments other than Business Banking.
- A customer-facing portal, reminders and chase cadence, and portfolio monitoring.
- Editing configuration on screen beyond the settings in F-00.6 and the document-type proposals in F-09.10. Everything else is authored and published from the command line, then frozen for the scoring run.
- Screens with no feature here: memo library, audit walk-through, borrower, entity and person dossiers, consent journey, rating, submission. Screens of this kind that exist in the code are listed for decision in §8.2.

---

## 2. References

| #   | Document                                                     | Version or date          | Use                                                         |
| --- | ------------------------------------------------------------ | ------------------------ | ----------------------------------------------------------- |
| R1  | PoC Scope, Success Criteria and Test Plan                    | _version to be added_    | Defines TC-01 to TC-31 and C1 to C9; this FRD is measured by it |
| R2  | RBL PoC brief                                                | _version to be added_    | Business context and the case set                           |
| R3  | RBL BBG checklist, policy norms, approval matrix, templates  | As received (§7.1)       | Configuration inputs; interim versions until received       |
| R4  | FRD v3.1 (`docs/functional-requirements.md`)                  | 30 Sep 2026, amended to 4 Dec 2026 | Superseded by this document on approval; holds the method detail until the design documents are complete |
| R5  | Design documents                                             | Living                   | How each feature is built (Appendix C)                      |
| R6  | Terminology (`terminology/rbl.yaml`)                         | Living                   | Every label on screen                                       |

---

## 3. Approach

- **Build order.** Features are built in the phase order of §5 (Phase 0 to Phase 8). Each phase ends with a sign-off before the next starts.
- **Build order is not processing order.** A case is processed in the six stages of §4.2. Where a feature depends on one built later (for example the required-field check in F-04.10 depends on F-13.6 and F-15.10), the dependency is listed and the requirement is completed when the later feature lands.
- **Measured from the start.** Every feature ships with test documents tagged by test case and an expected result; the scorecard (F-26) runs from the first extraction.
- **Controlled data before RBL's cases arrive.** Development uses controlled test documents with expected results (decision 3).

---

## 4. Solution overview

### 4.1 Solution perspective

CreditIQ sits beside RBL's existing systems and is not connected to them. People bring files in and take drafts out.

```mermaid
flowchart LR
  RM["Relationship Manager<br/>(desktop or phone)"] -- "sourcing message,<br/>documents, ZIP" --> CIQ["CreditIQ"]
  PF["Partner outputs<br/>(GST, bank analysis, bureau)<br/>as files"] --> CIQ
  CA["Credit Analyst"] <-- "review, decisions,<br/>drafts" --> CIQ
  CM["Credit Manager"] <-- "checker decisions,<br/>adjudication" --> CIQ
  AD["Administrator"] -- "published<br/>configuration" --> CIQ
  CIQ -- "query list (copied),<br/>CAM and PD note (Word, PDF)" --> OUT["RBL's own channels<br/>and systems"]
  REF["RBL credit record<br/>(baseline workbook)"] --> CIQ
```

### 4.2 Processing flow

A case moves through six stages, in this order. The case screens follow the same order (§5.1).

1. **Quality and classification:** read and grade each page, split merged files, classify by content, check labels and parties (F-07 to F-11).
2. **Extraction:** key fields with page evidence and confidence (F-15 to F-17).
3. **Validation and completeness:** each document's required fields and format, then each checklist item's status and the query list (F-12 to F-14).
4. **Cross-verification:** facts aligned across sources and cross-checked (F-18, F-19).
5. **Policy checks:** norms, deviations and the approving authority (F-20, F-21).
6. **Outputs:** the spread, the draft CAM and the PD note (F-22 to F-24), then the comparison and scorecard (F-25, F-26).

```mermaid
flowchart LR
  A["Paste message (F-04)"] --> B{"RM confirms?"}
  B -- yes --> C["Application;<br/>checklist derived (F-12)"]
  C --> D["Upload (F-05)"]
  D --> S1["1. Quality and<br/>classification"]
  S1 --> S2["2. Extraction"]
  S2 --> S3["3. Validation and<br/>completeness"]
  S3 --> K["Query list (F-14)"]
  S3 --> CS{"Checks passed,<br/>or created anyway<br/>with a reason?"}
  CS -- yes --> CASE["Case (F-04.10)"]
  S3 --> S4["4. Cross-verification"]
  S4 --> K
  S4 --> S5["5. Policy"]
  S5 --> S6["6. Outputs, comparison,<br/>scorecard"]
```

Three properties hold throughout:

- **Early missing items.** A checklist item with no document is marked missing as soon as classification finishes, so the RM can ask for it without waiting for extraction.
- **Late documents.** A document added later re-runs only its own stages and the case-level stages after it (checklist, query list, cross-checks, outputs).
- **Order independence.** Processing a case in bulk, or one document at a time in any order, gives the same result.

### 4.3 User classes

| Role                      | In the PoC                                                                                                                 | Main screens                                                                  |
| ------------------------- | -------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------- |
| Relationship Manager (RM) | Creates the application, uploads documents, reads the checklist and the query list. Uses a phone as well as a desktop       | Appraisals, New appraisal; in an appraisal: Overview, Documents, Completeness |
| Credit Analyst            | Resolves review items; reads extracted data, cross-checks and policy; produces outputs                                      | Appraisals, New appraisal, Review queue; every appraisal tab except Comparison |
| Credit Manager            | Checker for maker-checker items; decides escalated discrepancies; adjudicates the comparison (the RBL reviewer signs in with this role) | Appraisals, Review queue, Scorecard; every appraisal tab                       |
| Administrator             | Edits and publishes the settings in F-00.6; publishes case document types (F-09.10); no access to appraisals                 | Administration                                                                |

Role gating is enforced on the server, and a role sees only the screens listed for it.

### 4.4 Operating environment

| Item                 | Requirement                                                                                                              |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| Desktop browsers     | _To confirm with RBL: the browsers on RBL's desktops._ Proposed: current Chrome and Edge                                  |
| Screen widths        | Desktop-first from 1280 px; the RM screens in F-06 work at phone width without horizontal scrolling                       |
| Phone                | Upload from the camera or files on the RM screens (F-06)                                                                  |
| Hosting              | The agreed environment for RBL data (decision 4, open). RBL data never leaves it                                         |
| Model provider       | Configured; for RBL data, the provider and location are decision 4 (open)                                                 |
| External connections | None to RBL systems or partners (§1.4.3)                                                                                  |

### 4.5 Design and implementation constraints

These apply to every feature. A change that breaks one is not mergeable.

1. **Credit decides.** Nothing is created, accepted or settled without the configured human step. The CAM's recommendation section is left for credit.
2. **Traceable.** Every extracted value, figure and flag links to its source document and page (C7). The page is mandatory; the region on the page is shown where available.
3. **One frozen configuration.** Checklist, document types, field lists, tolerances, permitted ages, quality thresholds, cross-verification facts, policy norms, approval matrix and templates are versioned configuration, published as immutable versions. Every output records the version that produced it. Configuration is not adjusted per case; a change after the freeze is recorded, applies to every case, and every case is re-run.
4. **Nothing learns at runtime.** Review decisions are recorded as overlays with reasons. They never change configuration, prompts or model behaviour. Two recorded exceptions are made at runtime and kept as case or bank data, not configuration, because they change no rule, figure or outcome on their own: CAM templates (decision 12) and case document types (decision 13).
5. **Uncertainty is surfaced.** Below-threshold results go to a person, never silently accepted.
6. **Deterministic re-runs.** A re-run on the same configuration and the same recorded model answers gives the same result. Model answers are recorded and replayed; only the sampling settings named in configuration are sent.
7. **Extraction is per document and context-free.** A value is never corrected toward another document's value. Mismatches must survive to cross-verification.
8. **No wall clock in rules.** Age and window checks use the case's fixed `as_of` date.
9. **Licences.** No AGPL, GPL or LGPL runtime dependencies.
10. **Reads as a working bank system.** No screen shows words such as "demo", "sample" or "mock", names a person at the bank, or shows internal identifiers. Every label comes from the terminology file (R6).

### 4.6 User documentation

- An in-app help page.
- A rehearsal script for the live session (F-27.4).
- _To confirm with RBL:_ whether a short user guide for the RM and credit roles is wanted for the PoC.

---

## 5. Functional requirements

### 5.1 Screen map

The screens keep the visual style of the CreditIQ prototype that RBL has seen. Each case has **one appraisal workspace** whose tabs are the six stages in order, preceded by an overview.

| Screen                    | What it holds                                                                                                                     | Features           | Roles                                          | Phone |
| ------------------------- | --------------------------------------------------------------------------------------------------------------------------------- | ------------------ | ---------------------------------------------- | ----- |
| Sign in                   | Sign in                                                                                                                           | F-03               | All                                            | Yes   |
| Appraisals                | Every appraisal the user may see, with counts; filter by stage, owner and open review items                                       | F-01               | All                                            | Yes   |
| New appraisal             | Paste the message, confirm the proposed application, add documents                                                                | F-04, F-05         | RM, Analyst                                    | Yes   |
| Overview                  | Stage progress, what is blocking, the next action, live processing, counts of open review items, missing documents and findings   | F-01, F-02, F-13.4 | All                                            | Yes   |
| 1. Documents              | Upload; one row per document with live status, grade, split, label mismatch, party attribution; type assignment for unclassified documents | F-05, F-07 to F-11 | All                                            | Yes   |
| 2. Extraction             | Key fields grouped as entity and parties, financials, GST and banking; confidence and page; confirm or correct in place           | F-15 to F-17       | Analyst, Manager                               | No    |
| 3. Completeness           | Each document's required fields; the checklist with each item's status and deficiency; readiness; the query list                  | F-12 to F-14       | All                                            | Yes   |
| 4. Cross-verification     | The four areas, then each area's discrepancies ranked by credit impact, sources side by side, a decision on each                  | F-18, F-19         | Analyst, Manager                               | No    |
| 5. Financials and Policy  | The spread, turnover from every source and the working-capital assessment; each norm in its band; deviations; approving authority | F-20 to F-22       | Analyst, Manager                               | No    |
| 6. Outputs                | The draft CAM and the PD note, with citations and downloads                                                                       | F-23, F-24         | Analyst, Manager                               | No    |
| Comparison                | This case's outputs beside RBL's record, with adjudication                                                                        | F-25               | Manager                                        | No    |
| Review queue              | Everything waiting for a person, across cases                                                                                     | F-17               | Analyst, Manager                               | No    |
| Scorecard                 | The criteria per case and across the case set                                                                                     | F-26               | Manager                                        | No    |
| Administration            | Settings (F-00.6) and document-type proposals (F-09.10)                                                                           | F-00, F-09         | Administrator (edits); Analyst, Manager (read) | No    |

Every tab of the workspace shows:

- a case header: borrower, constitution, product and amount, PAN and GSTIN, case ID, RM, open review items;
- the stage progress, each stage marked not started, in progress, needs attention or done; a stage the role may not open shows its status but is not a link;
- what the tab is waiting for when it has nothing to show yet, never an empty screen.

Across the workspace, any value, finding or flag opens the evidence viewer at its source page without leaving the tab; a review item can be resolved where it arises as well as in the review queue; processing status updates without a page reload. Earlier routes redirect to their new equivalents.

### 5.2 Core objects

```mermaid
erDiagram
  CASE ||--o{ FILE : "receives"
  FILE ||--o{ DOCUMENT : "splits into"
  DOCUMENT }o--o{ CHECKLIST_ITEM : "satisfies"
  DOCUMENT ||--o{ FIELD_VALUE : "yields"
  FIELD_VALUE }o--|| EVIDENCE : "grounded by"
  CASE ||--o{ CHECKLIST_ITEM : "requires"
  CASE ||--o{ FINDING : "raises"
  FINDING }o--o{ FIELD_VALUE : "compares"
  CASE ||--o{ QUERY_ITEM : "asks"
  CASE ||--o{ REVIEW_ITEM : "routes"
  CASE ||--o| REFERENCE_RECORD : "compared with"
  CASE }o--|| CONFIG_VERSION : "processed under"
```

| Object           | What it is                            | Key attributes                                                                                                      |
| ---------------- | ------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| Case             | One borrower's application            | ID (configured format); borrower header with a source per field; constitution; product and amount; `as_of`; stage; creator; channel; configuration version |
| File             | Bytes as received                     | Hash; original name; path inside an archive; channel; uploader; time                                                |
| Document         | One logical document                  | File and page range; type or types; period; quality grade per page; party attributed; status                        |
| Field value      | One extracted value                   | Field; value; text as printed; method; confidence; review overlay                                                   |
| Evidence         | Where a value came from               | Document, page, optional region                                                                                     |
| Finding          | A cross-check or policy outcome       | The compared values with evidence for each side; tolerance; outcome; severity; explanation                          |
| Query item       | One line on the pre-login query list  | Checklist item or finding; plain-language request                                                                   |
| Review item      | Something waiting for a person        | Kind; decision; reason; who; when                                                                                   |
| Reference record | RBL's original assessment of the case | Classification, key fields, discrepancies, queries, deviations, authority, decision                                 |

**Case stages.** The case's stage is the first of the §4.2 stages not yet done; a late document moves it back to the earliest stage it re-opens.

| Stage              | Entered when                                                                                                       |
| ------------------ | ------------------------------------------------------------------------------------------------------------------ |
| Application        | The RM confirms the proposed application (F-04.7)                                                                  |
| Documents          | A document is uploaded. The application becomes a case when its checks pass, or a person creates it with a reason (F-04.10) |
| Extraction         | Every submitted document is classified, or assigned a type by a person                                             |
| Completeness       | Every classified document is extracted and its key fields accepted                                                 |
| Cross-verification | The checklist's first gate is met, or credit proceeds anyway (recorded)                                            |
| Policy             | The cross-checks have run                                                                                          |
| Outputs            | The policy norms have been evaluated                                                                               |
| Completed          | The spread, CAM and PD note are generated and the comparison adjudicated                                           |

**Document statuses.**

```mermaid
stateDiagram-v2
  [*] --> Received
  Received --> Duplicate: same content as an existing file
  Received --> Graded
  Graded --> InException: grade U
  InException --> Superseded: better copy uploaded
  InException --> Accepted: manual entry, maker-checker
  Graded --> Split
  Split --> Classified
  Split --> Unclassified
  Unclassified --> Classified: person assigns a type
  Classified --> Extracted
  Extracted --> Accepted
  Extracted --> InReview: key field below threshold
  InReview --> Accepted: confirmed or corrected
```

### 5.3 Data dictionary

The fields of each document type, the global field list and their validations are configuration (F-00.1), published with each version. The published version is the data dictionary; it is not repeated here.

---

## Phase 0: Foundation

### F-00. Configuration catalogue

**Goal.** Everything that steers a decision is versioned configuration, so the scoring run uses one frozen version.
**Tests.** All, indirectly. Constraint 3.
**Depends on.** Nothing.
**In → out.** Authored configuration → validated, immutable published versions.

**Requirements**

- **F-00.1** These sections are authored, validated against a schema, and published. Each is tagged with its source (RBL-supplied, published policy, or provisional):

  | Section                    | Content                                                                                       | Used by          |
  | -------------------------- | --------------------------------------------------------------------------------------------- | ---------------- |
  | Checklist                  | Items by constitution and attributes, blocking flag, weights, gates                           | F-12, F-13       |
  | Document types             | The closed list (F-00.4); for each type its category, signals, fields, instance key, checklist items satisfied, whether it is switched on | F-09 to F-11, F-15 |
  | Global field list          | The fields the case needs from any document, raw and derived; which are required; the gap fields | F-13.6, F-15     |
  | Quality thresholds         | Grade floors and reason codes                                                                 | F-07             |
  | Document ages              | Permitted age per type                                                                        | F-13             |
  | Tolerances                 | Turnover, amount and name-matching limits                                                     | F-19             |
  | Cross-verification facts   | The facts compared across sources (F-19.2)                                                    | F-19             |
  | Policy norms               | Eligibility, ratios with acceptable and marginal values, security cover, documentation, deviation categories | F-20             |
  | Approval matrix            | Authority by amount, product and deviation (provisional until RBL supplies it)                | F-21             |
  | Output templates           | Spread layout, CAM sections, PD note layout                                                   | F-22 to F-24     |
  | Confidence                 | Weights, caps and review thresholds                                                           | F-17             |
  | Roles, terminology, model settings | Roles and navigation; every label; the model and its sampling settings                | F-03, all screens, constraint 6 |

- **F-00.2** Every section can be validated, published, versioned and compared from the command line.
- **F-00.3** Every processing run records the published version it used.
- **F-00.4** The document-type catalogue covers at least these types, each of which can be switched on or off, plus `none_of_these`:

  | Group         | Types                                                                                                   |
  | ------------- | ------------------------------------------------------------------------------------------------------- |
  | Origination   | The RM's sourcing message                                                                               |
  | Constitution  | Certificate of incorporation; MOA and AOA; partnership deed; board resolution for borrowing             |
  | Registration  | Company PAN; Udyam registration                                                                         |
  | KYC           | Director KYC (one instance per person)                                                                  |
  | Financials    | Audited financial statements (per year); provisional statements; projected statements; CMA data         |
  | Tax           | Income tax return; ITR acknowledgement; Form 26AS; GSTR-3B; GSTR-1; GSTR-9                              |
  | Banking       | Bank statement (per account); sanction letter of another lender; declaration of existing facilities     |
  | Working capital | Stock statement                                                                                       |
  | Bureau        | Commercial bureau report                                                                                |

  Partner GST and bank-statement analysis reports are added when RBL's samples arrive (F-11).
- **F-00.5** The checklist includes the bureau report, the declaration of existing facilities, and sanction letters of existing facilities when facilities are declared.
- **F-00.6** The Administrator edits these settings on the Administration screen:

  - the cross-check tolerances;
  - each policy norm's threshold (a ratio's acceptable and marginal values; the threshold of every other norm);
  - each cross-check: whether it runs, its severity and whether it blocks submission;
  - the approval matrix: each product's amount bands and authorities, and each deviation category's steps;
  - the unit statement figures are shown in (rupees, thousand, lakh or crore; crore by default).

  A change is previewed with each value before and after and any reason it cannot be published. It is published with the Administrator's name and a note, becomes a new immutable version, is recorded in the audit trail, and every case's checks re-run. Analysts and Credit Managers see the same settings read-only. A later publish from the files does not undo an on-screen edit unless asked to.

**Exceptions.** A section that fails validation is not published and the reason is shown. RBL's own artefacts are published from outside the repository and never committed.

**Acceptance**

- Every section validates and publishes; publishing unchanged configuration reuses the same version.
- Processing code cannot write configuration: only the command line and the Administrator's publish can.
- A setting changed on screen is in force for every case once published, and a publish from the files does not undo it unnoticed.

### F-01. Case record and workbench

**Goal.** A case store and a list of appraisals.
**Tests.** Prerequisite for all.
**Depends on.** F-00.
**In → out.** Confirmed application → case record, listed on Appraisals.

**Requirements**

- **F-01.1** Case IDs are issued from a configured format and a sequence that survives restarts, unique under concurrent creation.
- **F-01.2** The case header keeps both values for every field: what the system proposed, with its source, and what a person confirmed or edited.
- **F-01.3** `as_of` is fixed at creation and used by every age or window rule.
- **F-01.4** Appraisals lists: borrower, case ID, product and amount, stage, RM, created date and open review items. The RM sees their own cases; credit roles see all.
- **F-01.5** A case can be reset (derived outputs cleared; files and audit record kept) or purged (all data deleted; a purge record kept).

**Acceptance**

- A created case appears on Appraisals; IDs are unique under concurrent creation; reset and purge behave as stated.

### F-02. Document register and processing jobs

**Goal.** Every file and document has a status, a lineage and stage timings; processing survives interruption.
**Tests.** TC-03, TC-31 (C9).
**Depends on.** F-01.
**In → out.** Uploaded files → registered documents with status, lineage and timings.

**Requirements**

- **F-02.1** The register records files and documents with lineage (file, page range, document), supersession and duplicates.
- **F-02.2** Document statuses follow §5.2 and change on screen without a page reload.
- **F-02.3** Interrupted processing resumes without processing anything twice; re-submitting unchanged files processes nothing new.
- **F-02.4** Each stage records its start and end time per document and per case; timings can be exported (C9).
- **F-02.5** An append-only decision log records case creation, uploads, review decisions, the configuration version per run, resets and purges.

**Acceptance**

- An interrupted job resumes; re-submission is idempotent; per-stage timings appear for a processed case.

### F-03. Sign-in and roles

**Goal.** Named users with server-enforced roles.
**Tests.** Prerequisite for all.
**Depends on.** Nothing.

**Requirements**

- **F-03.1** Every data request needs a valid session; without one it is refused as unauthenticated, and with the wrong role as forbidden.
- **F-03.2** Roles and navigation come from configuration (§4.3).
- **F-03.3** Sessions survive a server restart and expire after a configured idle time.
- **F-03.4** A maker-checker checker must differ from the maker; the server enforces this.

**Acceptance**

- A role-by-request test matrix passes.

---

## Phase 1: Case creation and intake

### F-04. New application from a pasted message

**Goal.** The RM pastes a sourcing email or notes; CreditIQ proposes the application and the RM confirms it before it exists.
**Tests.** TC-01 (C3); mobile TC-02.
**Depends on.** F-01, F-03. F-13.6 and F-15.10 for F-04.10.
**In → out.** Pasted message → proposed header for confirmation → application, then case.

**Requirements**

- **F-04.1** Channel options are configured (email, WhatsApp, phone note, walk-in, other). The pasted original is stored unchanged.
- **F-04.2** Fields proposed: borrower name, constitution, product, amount requested, PAN, GSTIN, CIN or Udyam, promoter names, declared turnover, existing banking, contact.
- **F-04.3** Each field is **found** (with its source text highlighted), **unclear** (with its candidates, for example "3 cr or 30 cr?") or **not found**. A value with no source text in the message is not proposed.
- **F-04.4** Identifiers that fail their checksum or format are flagged invalid and never corrected.
- **F-04.5** If an existing case matches on PAN, GSTIN or normalised name, the RM can open it or create anyway; creating anyway needs a reason.
- **F-04.6** The minimum fields to create an application are configured (default: borrower name, product and amount).
- **F-04.7** Nothing exists until the RM confirms; discarding leaves nothing behind. Confirming creates the **application**, which holds the message, the confirmed header and the uploads; its documents are processed as they arrive.
- **F-04.8** On confirmation the checklist is derived (F-12), the message becomes the first document, and declared figures (turnover, loan ask, existing facilities) are kept as the source "RM declaration, unverified" for F-19.
- **F-04.9** Rules are tried first; a model may read names and free text, under constraint 6.
- **F-04.10** The application becomes a **case** only when its document check and required-field check pass (F-13.6). A person may create the case anyway, with a recorded reason; the open items stay on the query list.

**Exceptions.** An unclear or invalid field blocks confirmation only if it is one of the minimum fields (F-04.6).

**Acceptance (TC-01)**

- For each case's message, every proposed field is correct or highlighted as unclear.
- No application exists without confirmation, and no case before its checks pass unless a person creates it with a recorded reason.

### F-05. Document upload: single, multiple and ZIP

**Goal.** Accept every file the RM has, register each one, and lose nothing silently.
**Tests.** TC-03 (C1); mobile TC-02.
**Depends on.** F-02.
**In → out.** Files or archives → every file in a visible final state.

**Requirements**

- **F-05.1** Accept single files, multiple files and ZIP archives: PDF, JPG, PNG, TIFF, XLSX, CSV and DOCX. Size limits are configured (default 50 MB per file, 500 MB per archive).
- **F-05.2** Nested folders and archives are unpacked to a configured depth, keeping each file's path. Path traversal and decompression bombs are refused with a reason; system junk files are listed as ignored.
- **F-05.3** The true type is detected from content, not the extension.
- **F-05.4** Exact duplicates, within the upload or already in the case, are recorded as duplicates of the original and not processed. Near-duplicates are found in F-08.
- **F-05.5** Every file ends in a visible state: registered, duplicate, ignored, rejected or exception. Archives show as a tree.
- **F-05.7** Files can be added at any time; only new files are processed. A better copy of an exception document supersedes it.
- **F-05.8** Stored file names are generated; the original name is kept.

**Exceptions.** Unsupported files are rejected with a reason. Password-protected, corrupt or empty files become exceptions (grade U, F-07).

**Acceptance (TC-03)**

- A full case uploaded as a ZIP, and again as multiple files including a duplicate, registers every file and identifies the duplicate.

### F-06. Mobile RM screens

**Goal.** An RM on a phone can do what they do on a desktop.
**Tests.** TC-02.
**Depends on.** F-04, F-05, F-14. Built alongside each.

**Requirements**

- **F-06.1** At phone width these screens work without horizontal scrolling: Sign in, Appraisals, New appraisal, Overview, Documents (including camera upload) and Completeness (including the query list).
- **F-06.2** Navigation is a menu button at phone width.
- **F-06.3** Other screens are desktop-first and do not break on a phone.

**Acceptance (TC-02)**

- At phone width, an application is created and documents uploaded with the same result as on a desktop.

---

## Phase 2: Document intelligence (priority 1)

### F-07. Page reading and quality grade

**Goal.** Read and grade every page, so unusable documents are flagged with a reason and a re-scan request.
**Tests.** TC-05 (C1).
**Depends on.** F-05.
**In → out.** Registered file → readable pages with a grade per page.

**Requirements**

- **F-07.1** Each page is read by the route that suits it (text layer when trustworthy, OCR for scans and photos, cells for spreadsheets), keeping the position of every word.
- **F-07.2** Each page gets a grade, using configured thresholds:

  | Grade | Meaning                                                   | Effect                                                     |
  | ----- | --------------------------------------------------------- | ---------------------------------------------------------- |
  | A     | Clean                                                     | Normal                                                     |
  | B     | Degraded (low resolution, skew, blur, noise)              | Processed; confidence caps apply                           |
  | C     | Poor: OCR confidence below the floor on pages with fields | Processed; every key field goes to review; re-scan advised |
  | U     | Unreadable: corrupt, encrypted, blank, nothing legible    | Exception: re-scan or maker-checker manual entry           |

- **F-07.3** A document's grade is the worst of its non-blank pages; page grades are kept, so one bad page raises a page-level exception, not a document rejection.
- **F-07.4** Grades C and U carry a reason (resolution, blur, skew, shadow, OCR floor, corrupt, encrypted, blank, missing page) and a plain-language re-scan request on the query list.
- **F-07.5** Grade U is resolved by a better copy (which supersedes it), by maker-checker manual entry (values marked manual everywhere and excluded from C3), or by a waiver with a reason for a non-mandatory item.
- **F-07.6** Classification is still attempted on grades C and U.

**Acceptance (TC-05)**

- Flags on blurred, skewed, shadowed and low-resolution scans agree with the RBL reviewer's view of legibility.

### F-08. Splitting merged documents

**Goal.** A file holding several documents becomes several documents, each with its page range.
**Tests.** TC-04 (C1).
**Depends on.** F-07, F-09 (page types).
**In → out.** One file → logical documents with type, page range and period.

**Requirements**

- **F-08.1** A new document starts where the page type changes or where the period, account or person changes. A document's period is read from the document itself, never from another document, the file name or the upload date.
- **F-08.1a** A document whose title and tables disagree on its period goes to review. A document with no period is kept as "period not found" for a person to set; checks that need a year skip it and say why.
- **F-08.2** Each document keeps its source file and page range and is classified separately.
- **F-08.3** Repeating instances are separate documents: twelve GSTR-3Bs, two ITR years, two directors' KYC, one statement per account.
- **F-08.4** Several images that are pages of one document are grouped; uncertain grouping goes to review.
- **F-08.5** Near-duplicates (same content at a different hash, or a document contained in another) are recorded as duplicates; the executed copy is preferred to a draft.
- **F-08.6** An uncertain split point goes to review.

**Acceptance (TC-04)**

- For each merged PDF, the split points and the type of each part are correct.

### F-09. Classification by content, and the unclassified route

**Goal.** Identify every page's type from its content, map documents to the checklist, and route anything unrecognised to a person.
**Tests.** TC-06, TC-09 (C1).
**Depends on.** F-00, F-07.
**In → out.** Read pages → one or more types per page, with confidence and basis; unclassified pages to review.

**Requirements**

- **F-09.1** Types come only from the published closed list, or `none_of_these`. **The file name is never an input** (it is used only by F-10). A switched-off type is never offered.
- **F-09.2** Classification is per page. A page may carry several types (the end of the balance sheet and the start of the profit and loss); a document may have several types (a combined ITR acknowledgement and computation). An index or covering page that lists many documents is not classified as each of them.
- **F-09.3** Look-alikes are kept apart: a bank narration reading "GST PAYMENT" does not make a page a GST return. A page is placed only when its best type is clearly ahead of the next.
- **F-09.4** Every page records how it was placed, its confidence, the evidence found and its top three candidates, shown on the document's detail panel.
- **F-09.5** Unclassified documents go to review with their top three candidates and are **never assigned to a checklist item** until a person assigns a type. The assignment is a recorded overlay; extraction then proceeds.
- **F-09.6** Mapping a type to checklist items is a separate, case-aware step: what a type satisfies can depend on constitution and product.
- **F-09.7** An unclassified document's row offers its top three candidates and every published type and case document type.
- **F-09.8** When no published type fits, a person may add a **case document type**: a name, an optional description and optionally the fields to read. It belongs to that case only, is never offered to the classifier, and is never edited in place. Who made it and when is logged.
- **F-09.9** A case document type satisfies a checklist item only when a person maps it, and only an item one document can satisfy. Mapping to a mandatory item is maker-checker: the Credit Analyst proposes and a different Credit Manager confirms.
- **F-09.10** Case document types are listed under Administration as proposals, with the cases that use them. The Administrator may publish one as a type in the closed list in a new configuration version; documents already assigned keep their assignment.

**Acceptance**

- **TC-06:** each document is identified by type and mapped to its checklist item, whatever its file name. C1 at least 90%; documents routed to a person are reported separately.
- **TC-09:** a document outside the checklist goes to review with suggested types and is not assigned wrongly.

### F-10. Label mismatch and party attribution

**Goal.** Report file names that contradict the content, and attribute personal documents to the right person.
**Tests.** TC-07, TC-08 (C1).
**Depends on.** F-09; identity fields from F-15.
**In → out.** File names and KYC fields → mismatch flags; documents attributed to parties.

**Requirements**

- **F-10.1** A label hint is read from the file name and archive path, stored, never used to classify, and compared with the classified type. A mismatch is shown on Documents.
- **F-10.2** The case's party set is built from constitution documents, the message, the bureau report and person input, each party with its source.
- **F-10.3** Personal documents are attributed by PAN or DIN first, then by normalised name. If the label names a different party, the document is re-filed and flagged; a document matching no party is flagged as possibly not belonging to the case.
- **F-10.4** Parties needing KYC are compared with the KYC received; gaps go to the checklist.
- **F-10.5** A person can confirm or override every attribution, with a reason.

**Acceptance**

- **TC-07:** a balance sheet named as a bank statement is classified correctly and the mismatch reported.
- **TC-08:** one director's KYC filed under another director's name is attributed to the right person and flagged.

### F-11. Partner outputs as sources

**Goal.** Treat RBL's partner GST, bank-statement analysis and bureau reports as first-class sources.
**Tests.** TC-10 (C1, C3).
**Depends on.** F-09, F-15. **RBL's partner samples** (§7.1).

**Requirements**

- **F-11.1** Partner reports are document types, recognised in the format RBL supplies (PDF or spreadsheet).
- **F-11.2** A partner report satisfies the same checklist item as the underlying documents; where both are present, both are sources for F-19.
- **F-11.3** Fields read: GST report (turnover by period, filing dates, periods missing); analysis report (credits, debits and balances by account and month, EMIs, cheque returns, cash deposits); bureau (score, facilities with lender, amount and EMI, overdue status, key observations).

**Acceptance (TC-10)**

- Each partner output is recognised and its key fields extracted, measured under C3.

---

## Phase 3: Completeness

### F-12. Checklist by constitution and product

**Goal.** Apply the correct RBL checklist to every case.
**Tests.** TC-15 (C2).
**Depends on.** F-00, F-01.

**Requirements**

- **F-12.1** The checklist is derived from constitution, product and attributes: collateral present, term loan, cash credit, MPBF applicable, existing facilities declared.
- **F-12.2** Attributes come from the case header, not typed by hand; MPBF applicability follows the amount and a configured rule.
- **F-12.3** While constitution or product is unknown, the checklist is provisional; it is re-derived when either changes.
- **F-12.4** Each item shows why it is required and its basis, from configuration.

**Acceptance (TC-15)**

- The correct checklist is applied in every case of the set.

### F-13. Document sufficiency: satisfied, insufficient, missing

**Goal.** Mark every checklist item with its status and the specific deficiency.
**Tests.** TC-11 to TC-14 (C2).
**Depends on.** F-09, F-10, F-12; dates, periods and signatures from F-15.

**Requirements**

- **F-13.1** Each item is **Satisfied** (present and valid), **Insufficient** (present but incomplete, outdated, unsigned or unstamped; the deficiency stated), **Missing** (the document needed stated), **In review** (waiting for a type or quality decision) or **Waived** (non-mandatory only, with a reason).
- **F-13.2** Defects checked: pages absent (including a missing statement section); period gaps against the required coverage (GST months, statement months, ITR years); unsigned or unstamped where required; outdated against the permitted age, measured from `as_of` (the message gives the date and the permitted age); KYC incomplete against the party set.
- **F-13.3** Document defects make the item insufficient; they do not lower extraction confidence.
- **F-13.4** Readiness is the weighted proportion satisfied, compared with the configured gates. A missing or insufficient blocking item prevents the first gate whatever the proportion.
- **F-13.5** When every item is satisfied, the case is marked **ready for credit**.
- **F-13.6** Before an application becomes a case (F-04.10): the **document check** (every mandatory item has a classified document) and the **required-field check** (every required field in the global field list has a value). Each gap is named, with the derived figures it stops (for example "EBITDA cannot be calculated: finance cost missing"), and goes onto the query list. A late document re-runs both.

**Acceptance**

- **TC-11:** a complete file shows every item satisfied and is marked ready for credit, as confirmed by the reviewer.
- **TC-12:** every missing item is identified with a specific request.
- **TC-13:** each incomplete document is identified with its deficiency.
- **TC-14:** each outdated document is identified with its date and the permitted age.

### F-14. Consolidated pre-login query list

**Goal.** One list of everything needed from the customer, in plain language, so the RM asks once.
**Tests.** TC-16 (C6); TC-12.
**Depends on.** F-07, F-13; findings from F-19.
**In → out.** Gaps, exceptions, flags and findings → one grouped list, copied out by the RM.

**Requirements**

- **F-14.1** The list draws on missing and insufficient items, quality exceptions and re-scan requests, unresolved label and party flags, and findings that need the customer's explanation.
- **F-14.2** It is grouped as documents needed, documents to redo and clarifications; each item is in configured plain language and links to its evidence.
- **F-14.3** It can be copied as email or plain text. Nothing is sent from the system.
- **F-14.4** It refreshes as items are resolved; resolved items show as resolved, not deleted.

**Acceptance (TC-16)**

- A single list is produced for any case with gaps. C6: at least 80% of the document and data queries RBL credit raised appear in it.

---

## Phase 4: Extraction with evidence (priority 2)

### F-15. Field extraction per document type

**Goal.** Extract the key fields of every document, each grounded to a page.
**Tests.** TC-17 to TC-20 (C3).
**Depends on.** F-00, F-09.
**In → out.** Classified documents → field values with page, method and confidence, or "missing" with a reason.

**Requirements**

- **F-15.1** Extraction runs per document, against its type's fields. Every field returns a value (with the text as printed, page, region where available, method and confidence) or **missing** with a reason.
- **F-15.2** Rules run first (identifiers by pattern and checksum, labelled values, table cells, known positions); a model fills only what remains.
- **F-15.3** Tables are read so that they reconcile: a bank statement's running balance and a financial statement's printed totals are the check. A model reading a table points to the page's numbers and never supplies numbers of its own. Every repair is recorded.
- **F-15.4** Every value must be found on its page; **a value that cannot be found is rejected** and shown as missing. The value kept is the text as printed.
- **F-15.5** Identifiers are attributed to the right party (the borrower's GSTIN, not a customer's GSTIN printed on the same invoice).
- **F-15.6** Key fields (to be finalised with RBL):

  | Area        | Key fields                                                                                                                 | Sources                                                   |
  | ----------- | -------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------- |
  | Identity    | Legal name, constitution, PAN, GSTIN, CIN or Udyam, directors, partners or promoters                                       | Constitution, registration and KYC documents; ITR; bureau |
  | Request     | Facility type, amount requested                                                                                            | Message, application                                      |
  | Financials  | Turnover each year; EBITDA, PAT, net worth, total borrowings, current assets, current liabilities                           | Audited, provisional and projected statements             |
  | GST         | Turnover by period, filing dates, periods missing                                                                          | GSTR-3B, GSTR-1, GSTR-9, partner GST report               |
  | Banking     | Credits, debits, balances by account and month; EMIs; cheque returns; cash deposits; the accounts held                     | Bank statements, analysis report                          |
  | Obligations | Existing monthly obligations; facilities with lender and amount                                                            | Declaration, sanction letters, bureau, bank statements    |
  | Bureau      | Score, key observations                                                                                                    | Bureau reports                                            |

- **F-15.7** Accuracy is measured separately for digital and for scanned or photographed documents.
- **F-15.8** A document of a case document type is read for the fields the person named; if none were named, the model proposes up to a configured number of key fields, marked **discovered**.
- **F-15.9** Every document, whatever its type, is also read for the configured **gap fields** (at first PAN, GSTIN, CIN and legal name), with the same request for every document. A value that fills a field the case has from no other document is marked as filling a gap.
- **F-15.10** **Global fields.** One configured list holds the fields the case needs from any document, raw and derived. Fields still empty after every document is read form the pending list.
- **F-15.11** Pending fields are sought in the case's leftovers (unclassified pages, unclaimed tables and rows), in a fixed order so a rerun gives the same result. A value found this way carries its source page, never overwrites a value from the field's own document, and always goes to review.
- **F-15.12** Leftover rows and tables that fill no field are kept with their page for the case summary; they are not shown as fields.
- **F-15.14** Statement lines must add up to the printed section and grand totals within the rounding allowance; a difference names the rows and becomes a review item. An unknown unit is a review item, never rupees by default.

**Acceptance**

- **TC-17:** identifiers, names, dates and the promoter set are extracted with evidence.
- **TC-18:** P&L and balance-sheet items are extracted for each year.
- **TC-19:** GST turnover by period and filing dates are extracted; missing periods identified.
- **TC-20:** credits, debits, balances, EMIs, returns and cash deposits are extracted by account and month.
- C3: at least 90% on digital documents and at least 80% on scanned documents.

### F-16. Evidence viewer

**Goal.** Any value, figure or flag opens its source page in one click.
**Tests.** TC-21 (C7); used by TC-22 to TC-29.
**Depends on.** F-05, F-15.

**Requirements**

- **F-16.1** Any extracted value, derived figure, finding side, checklist evidence, CAM citation or PD-note link opens the viewer at the source page, with the region highlighted where known.
- **F-16.2** The viewer can show two sources side by side.
- **F-16.3** It shows the document type, file name, page, grade, and the value's confidence and method.

**Acceptance (TC-21, C7)**

- At least 90% of figures, fields and flags link to the correct document and page, checked by an automated sample on every screen.

### F-17. Confidence and the review queue

**Goal.** Every field carries a confidence score; low-confidence key fields and everything else needing a person land in one queue.
**Tests.** TC-21 (C7); supports TC-05, TC-08, TC-09.
**Depends on.** F-15.

**Requirements**

- **F-17.1** Confidence is computed per field from configured components (classification, page grade, reading trust, validation, agreement between reads), weights and caps. A model's own stated confidence is never an input.
- **F-17.2** A key field below its threshold goes to review **before** cross-verification uses it; other fields are accepted with their confidence shown.
- **F-17.3** Document and case confidence are roll-ups shown with their composition, never presented as a credit score.
- **F-17.4** The queue holds: type assignments, field reviews, quality exceptions, party and label flags, uncertain splits, manual entries awaiting a checker, and escalated discrepancies (F-19.8).
- **F-17.5** Decisions are confirm, correct or waive, with a reason for correct and waive. The system's value and the decision are both kept and shown. Decisions never change configuration.
- **F-17.6** The review count per case is reported.
- **F-17.7** Discovered and gap-field values (F-15.8, F-15.9) wait for a person's confirmation before any check, norm or output uses them.

**Acceptance (TC-21)**

- Every field carries a confidence and a page link; low-confidence key fields go to review; a correction is used downstream and both values are shown.

---

## Phase 5: Triangulation (priority 3)

### F-18. Fact alignment

**Goal.** Turn extracted fields into comparable facts.
**Tests.** Prerequisite for TC-22 to TC-25.
**Depends on.** F-15, F-17.

**Requirements**

- **F-18.1** Annual, monthly and transaction figures are brought to the same window (financial year, GST period, statement month); coverage gaps are recorded.
- **F-18.2** Inter-account transfers, loan disbursals, reversals and returned cheques are removed from bank credits by configured rules before the rest counts as business inflow; every exclusion is recorded with its transactions.
- **F-18.3** Variant names for one person, firm or lender resolve to one entity, keeping the variants.
- **F-18.4** Recurring debits to lenders are identified as obligations, each with its transactions.
- **F-18.5** The accounts evidenced across all documents are collected into one account set.
- **F-18.6** Every aligned fact links to the values it came from.

**Acceptance**

- Aligned turnover by period, cleansed credits, inferred obligations and the account set can be inspected for each case, each with its evidence.

### F-19. Cross-verification: identity, turnover, bank accounts, obligations

**Goal.** Surface the discrepancies credit would otherwise find later, with evidence on every side.
**Tests.** TC-22 to TC-25 (C4, C5).
**Depends on.** F-18; tolerances from F-00.
**In → out.** Aligned facts → findings (pass, fail, incomplete, not applicable) with a decision on each failure.

**Requirements**

- **F-19.1** Each compared fact is configuration: the sources that state it, how values combine per period, the periods compared, the comparison (exact, name similarity, name part by part, amount within tolerance, set membership), its severity and whether it blocks. A fact can be switched off.
- **F-19.2** Minimum set:

  | Area                 | Fact                      | Sources compared                                                                                       | Comparison               | Test  |
  | -------------------- | ------------------------- | ------------------------------------------------------------------------------------------------------ | ------------------------ | ----- |
  | Identity             | Entity PAN                | PAN card, incorporation certificate, ITR, ITR acknowledgement, Form 26AS, GST returns, bureau, declaration | Exact                    | TC-22 |
  | Identity             | GSTIN                     | GST returns, bureau, declaration                                                                       | Exact                    | TC-22 |
  | Identity             | CIN                       | Incorporation certificate, MOA and AOA, bureau, declaration                                            | Exact                    | TC-22 |
  | Identity             | Legal name                | Every identity-bearing document, bank statements, sanction letters                                     | Name similarity          | TC-22 |
  | Identity             | Directors and promoters   | Constitution documents, KYC, bureau                                                                    | Set; each name part by part | TC-22 |
  | Turnover             | Turnover by year          | Audited statements, ITR, GSTR-9, GSTR-3B, cleansed bank credits                                        | Amount within tolerance  | TC-23 |
  | Turnover             | Profit before tax by year | Audited statements, ITR, ITR acknowledgement                                                           | Amount within tolerance  | TC-23 |
  | Bank accounts        | Accounts held             | Account set (F-18.5), statements received, declaration                                                 | Set                      | TC-24 |
  | Existing obligations | Facilities and instalments | Declaration, sanction letters, bureau, recurring instalments in bank statements                       | Set                      | TC-25 |

  Documents of a case document type count as a source for identity facts once their values are confirmed (F-17.7).
- **F-19.3** Every outcome is pass, fail, incomplete (the missing coverage named) or not applicable. A failure records each side's value with evidence, the tolerance and the explanation.
- **F-19.4** A finding that relies on a manual or corrected value says so.
- **F-19.5** Findings needing the customer's explanation feed the query list. Blocking findings show on the checklist and block submission until accepted or dismissed.
- **F-19.6** Changing one tolerance and re-running changes exactly the findings that depend on it.
- **F-19.7** The Cross-verification tab shows the four areas, each with its open discrepancies by severity, whether one blocks, checks that could not run or passed, and the top finding; then each area's discrepancies ranked by credit impact (severity, then the size of the gap), with the sources side by side, each source's provenance (declared, borrower-supplied or independent), value, coverage and pages. A discrepancy keeps its identity across re-runs. The screen shows the engine's results and recomputes nothing.
- **F-19.8** A person accepts a discrepancy (valid; it stays on the query list), dismisses it (not valid) or escalates it to the Credit Manager, who alone then decides it. Every decision needs a comment; the user, time, decision and comment are kept, and an escalation survives re-runs. While a blocking discrepancy is undecided, the draft CAM cannot be started.
- **F-19.9** A check that could not run says what would complete it, and a person can put that request on the query list.

**Acceptance**

- **TC-22:** mismatches in PAN, GSTIN, CIN, names or the promoter set are flagged with their sources.
- **TC-23:** turnover is compared across sources; variances beyond tolerance are flagged with their values; incomplete coverage is stated.
- **TC-24:** accounts without statements, and undeclared accounts, are identified.
- **TC-25:** obligations are reconciled, and instalments to undeclared lenders identified.
- C4: at least 85% of evidenced discrepancies in RBL's record are found. C5: at least 85% of the flags are accepted as valid.

---

## Phase 6: Policy

### F-20. Policy norms and deviations

**Goal.** Evaluate RBL's key BBG norms from the documents and list the deviations.
**Tests.** TC-26 (C4, C5).
**Depends on.** F-18, F-22 (normalised financials); F-25 for the acceptance check.

**Requirements**

- **F-20.1** Each norm is configured with its inputs, threshold, deviation category and source. Families: eligibility, ratios, security cover, documentation.
- **F-20.2** Each applicable norm shows the requirement, the actual value, the source figures with evidence, and its result. A ratio is banded within, marginal or outside against its acceptable and marginal values; a marginal result is still a deviation.
- **F-20.3** A norm whose inputs are missing shows "cannot evaluate", naming the input; it is never shown as a pass.
- **F-20.4** The deviation list feeds the CAM (F-23).

**Acceptance (TC-26)**

- Norms are assessed and deviations listed with norm, actual value and source, agreeing with RBL's deviation record.

### F-21. Approving authority

**Goal.** Identify the authority the case requires and compare it with the recorded approval.
**Tests.** TC-27 (C4). Not counted in C4 while the matrix is provisional (decision 9).
**Depends on.** F-20; F-25 for the recorded approval.

**Requirements**

- **F-21.1** The required authority is looked up from the configured matrix by amount, product and deviation categories. Authorities are roles and committees, never people; a provisional matrix is labelled as such on screen.
- **F-21.2** It is compared with the approval in RBL's record; a difference shows the rule applied.

**Acceptance (TC-27)**

- The required authority agrees with the matrix for every case.

---

## Phase 7: Outputs

### F-22. Spread

**Goal.** Populate the spread from the extracted financials.
**Tests.** TC-18 (C3, C8).
**Depends on.** F-15, F-18. **RBL's spread template** (§7.1); an interim layout until then (decision 8).

**Requirements**

- **F-22.1** Statement lines are mapped to the spread's rows for each year: audited, provisional and projected.
- **F-22.2** Ratios and the working-capital assessment (turnover method or MPBF, as configured) are shown with their workings. Ratios appear once, as the financial-ratio norms (F-20).
- **F-22.3** Every figure links to its source page; derived figures show their inputs.
- **F-22.4** When RBL's template arrives, the spread follows its rows and exports to Excel in its structure.
- **F-22.5** Statement figures are shown in the configured unit (F-00.6).

**Acceptance (TC-18)**

- The spread's structure matches RBL's format once received; populated figures meet C3; the reviewer rates it usable as a first draft (C8).

### F-23. Draft CAM

**Goal.** A draft Credit Approval Memo with citations, ending in a structured summary.
**Tests.** TC-28 (C7, C8).
**Depends on.** F-14, F-19, F-20, F-22. **RBL's CAM template** and examples (§7.1).

**Requirements**

- **F-23.1** Sections follow the configured template; until RBL's arrives, the interim eight-section layout (decision 11). Analysts may make further templates and choose one per appraisal (decision 12).
- **F-23.2** Every quantitative statement cites its source page. Narrative is neutral and drawn from facts only.
- **F-23.3** The memo ends with a structured summary of findings, deviations and open queries.
- **F-23.4** The recommendation section is present and empty, for credit.
- **F-23.5** The memo is viewable with working citations and downloads as Word and PDF with numbered citations and a sources list.
- **F-23.6** A person reviews each section: edit in their own words, ask the model to redraft, override a figure (with the drafted value and a reason) or request more data (onto the query list). A redraft that introduces a figure the section does not hold is refused; nothing is kept until a person keeps it; every action is logged with who and when.
- **F-23.7** Model-drafted text is recorded and replayed (constraint 6).

**Acceptance (TC-28)**

- The reviewer rates the draft usable with minor edits in at least 75% of cases (C8); citations resolve under C7.

### F-24. PD question note

**Goal.** Questions for the personal discussion with the promoter, each tied to its finding.
**Tests.** TC-29 (C8).
**Depends on.** F-19, F-20.

**Requirements**

- **F-24.1** Questions come from findings, deviations and unresolved gaps, ranked by severity.
- **F-24.2** Each question links to its finding and evidence.
- **F-24.3** The note is viewable and downloads with the CAM as Word and PDF, with space for each answer.

**Acceptance (TC-29)**

- The reviewer confirms the questions are relevant.

---

## Phase 8: Evaluation

### F-25. Reference record and comparison

**Goal.** Place CreditIQ's output beside RBL's original record for each case and let the RBL reviewer adjudicate.
**Tests.** TC-30 (all criteria); the recorded approval for TC-27.
**Depends on.** F-13, F-14, F-15, F-19, F-20.

**Requirements**

- **F-25.1** Each case's record is captured in a baseline workbook with one sheet per area: classification, key fields, discrepancies, queries, deviations, approving authority, decision. The delivery team fills it from RBL's record; the RBL reviewer confirms it before anything is adjudicated.
- **F-25.2** Import validates the workbook and attaches it to the case.
- **F-25.3** Items are compared by area and marked agree, differ, new or missed; every CreditIQ item opens its evidence.
- **F-25.4** For each difference and new finding, the reviewer records valid or not valid with a reason. A valid finding the record is silent on counts as valid.
- **F-25.5** Adjudications are overlays and never change the processed output. Processing never reads the record or the adjudications.

**Acceptance (TC-30)**

- For every case the comparison is complete, with agreement, differences and new findings marked.

### F-26. Scorecard and test log

**Goal.** Compute C1 to C9 per case and across the set, and keep the test log.
**Tests.** All criteria.
**Depends on.** F-25, F-02.4.

**Requirements**

- **F-26.1** The scorecard shows each criterion per case and across the set:

  | Criterion                     | Target                                         | Computed from                     |
  | ----------------------------- | ---------------------------------------------- | --------------------------------- |
  | C1 Classification             | ≥ 90% (routed documents reported separately)   | F-09 vs baseline                  |
  | C2 Completeness               | ≥ 90%                                          | F-13 vs reviewer                  |
  | C3 Key fields                 | ≥ 90% digital, ≥ 80% scanned                   | F-15 vs baseline, split by grade  |
  | C4 Discrepancy identification | ≥ 85%                                          | F-19 to F-21 vs record            |
  | C5 Flag validity              | ≥ 85%                                          | Adjudications                     |
  | C6 Query coverage             | ≥ 80%                                          | F-14 vs record                    |
  | C7 Traceability               | ≥ 90%                                          | F-16 sample                       |
  | C8 Output fitness             | ≥ 75% of cases                                 | Reviewer rating per case          |
  | C9 Processing time            | Baseline                                       | F-02.4 timings                    |

- **F-26.2** Also reported: new findings; issues caught at login that the record shows were raised later; review items per case.
- **F-26.3** Every controlled variant is logged with its source documents and what was changed (a renamed file, merged or removed pages, a withheld document). Variants never alter a document's content.
- **F-26.4** A criterion short of target has its shortfall attributed to document quality, configuration or capability.
- **F-26.5** The scorecard reconciles to the comparison items and can be exported.

**Acceptance**

- Every criterion is computed for the case set and reconciles to the comparison.

### F-27. Live run

**Goal.** Cases processed end to end on screen, timed.
**Tests.** TC-31 (C9).
**Depends on.** All previous features.

**Requirements**

- **F-27.1** The full path runs from the screens alone: new application, upload, processing, checklist and queries, extracted data, cross-verification, policy, outputs, comparison.
- **F-27.2** Progress is visible per document while processing runs.
- **F-27.3** Elapsed time from upload to draft CAM is recorded per case, excluding human review time.
- **F-27.4** A rehearsal covers the same path before each session, with a dead-link check and the excluded-terms check.

**Acceptance (TC-31)**

- Jointly agreed cases are created, processed and output on screen, with their times recorded.

---

## 6. Non-functional requirements

Values marked _to confirm_ are not set by the test plan and need agreement with RBL.

### 6.1 Interfaces

- **NFR-1** No live interface to any RBL system or partner. Inputs arrive as uploaded files; outputs leave as copied text and downloaded Word, PDF or Excel files.
- **NFR-2** The model provider is reached through one configured interface; no other external call is made with case data.

### 6.2 Security and privacy

- **NFR-3** Every data request is authenticated and role-checked on the server (F-03).
- **NFR-4** RBL data stays in the agreed environment (decision 4), under a data area that is never committed to source control, and is never used to train a model.
- **NFR-5** Secrets (model keys, the stakeholder list used by the excluded-terms check) are kept outside source control.
- **NFR-6** Stored file names are generated; uploaded archives are checked for path traversal and decompression bombs (F-05.2).

### 6.3 Audit trail

- **NFR-7** An append-only decision log records who did what and when: case creation, uploads, every review and adjudication decision with its reason, configuration publishes, resets and purges (F-02.5).
- **NFR-8** Every output records the configuration version that produced it (F-00.3).

### 6.4 Reliability and recoverability

- **NFR-9** Interrupted processing resumes without loss or double processing (F-02.3); sessions survive a server restart (F-03.3).
- **NFR-10** A re-run on the same configuration and recorded model answers gives the same result (constraint 6).
- **NFR-11** _To confirm:_ backup of the case data area during the PoC window.

### 6.5 Availability

- **NFR-12** Available for the agreed testing window and the live session. _To confirm:_ the hours and any support expected outside them.

### 6.6 Performance

- **NFR-13** Processing time per case is recorded as a baseline (C9); the test plan sets no target.
- **NFR-14** Upload limits: 50 MB per file and 500 MB per archive by default (F-05.1).
- **NFR-15** Status changes appear on screen without a page reload (§5.1).
- **NFR-16** _To confirm:_ target screen response times and concurrent users for the live session.

### 6.7 Data retention

- **NFR-17** RBL data is deleted, with a record of the deletion, within 15 working days of the readout.
- **NFR-18** A purge deletes all of a case's data and keeps a purge record (F-01.5).

### 6.8 Error handling

- **NFR-19** No file or document is lost silently: each ends in a visible state with a reason (F-05.5).
- **NFR-20** A check that cannot run says what would complete it (F-19.9, F-20.3); a screen with nothing to show says what it is waiting for (§5.1).
- **NFR-21** Errors shown to a person say what to do next, in the bank's terms.

### 6.9 Validation rules

- **NFR-22** Identifiers (PAN, GSTIN, CIN, Udyam, IFSC, TAN, DIN, UDIN, ITR) are validated by checksum or format and never corrected (F-04.4).
- **NFR-23** Statement lines tie out to printed totals; bank statements to their running balance (F-15.3, F-15.14).
- **NFR-24** Configuration is validated against its schema before publication (F-00.1).

### 6.10 Usability and accessibility

- **NFR-25** Every label comes from the terminology file; no internal identifiers or placeholders on screen.
- **NFR-26** Colour is never the only signal; small text meets a 4.5:1 contrast ratio; keyboard paths work with visible focus.
- **NFR-27** The RM screens work at phone width (F-06).

### 6.11 Standards

- **NFR-28** No AGPL, GPL or LGPL runtime dependencies (constraint 9).
- **NFR-29** Every merge passes the project's automated checks (types, lint, tests, the configuration-writer import contract, the excluded-terms check and the build).

---

## 7. Assumptions, constraints and dependencies

### 7.1 Inputs required from RBL

| Input                                                                         | Needed by    | Interim until received                                   |
| ----------------------------------------------------------------------------- | ------------ | -------------------------------------------------------- |
| BBG document checklist by product and constitution                            | F-12, F-13   | Published-policy checklist                               |
| CAM template (blank) and two or three completed examples                      | F-23         | Interim eight-section layout                             |
| Spread template (Excel)                                                       | F-22         | Interim spread on screen, no export                      |
| Key BBG policy norms                                                          | F-20         | Published-policy ratios, provisional                     |
| Approval and delegation matrix                                                | F-21         | Provisional matrix; TC-27 not scored                     |
| Credit tolerances                                                             | F-19         | Delivery-team proposal, provisional                      |
| Permitted document ages                                                       | F-13         | Delivery-team proposal, provisional                      |
| Samples of partner GST, bank-statement analysis and bureau outputs            | F-11         | None: F-11 waits                                         |
| The case set (seven to eight cases): source documents **and** credit record   | F-25 to F-27 | Controlled test documents                                |
| Final key-field list and tolerances                                           | F-15, F-19   | The F-15.6 list                                          |

### 7.2 Assumptions

| ID  | Assumption                                                                                                  |
| --- | ----------------------------------------------------------------------------------------------------------- |
| A1  | RBL supplies the case set as received at the time, with the credit record for each case                     |
| A2  | An RBL reviewer is available to confirm baseline workbooks and adjudicate comparisons (Credit Manager role) |
| A3  | Partner outputs are supplied as files, in the format RBL receives them                                      |
| A4  | The constitutions in the case set are private limited, partnership and proprietorship unless decision 2 adds others |

### 7.3 Constraints and dependencies

| ID  | Constraint or dependency                                                                                       |
| --- | -------------------------------------------------------------------------------------------------------------- |
| D1  | Live use of RBL data waits for decision 4 (where the model runs, and which provider)                           |
| D2  | F-11 waits for partner samples; F-22.4 for the spread template; F-21 scoring for the approval matrix           |
| D3  | Configuration is frozen before the scoring run (constraint 3)                                                  |

---

## 8. Decisions and open points

### 8.1 Decisions in force

The current state of each decision. Its history is in the revision log and the design documents.

| #  | Decision                                                      | In force                                                                                                                  |
| -- | ------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| 1  | Who implements document processing (F-07 to F-11, F-15)       | A separate document-processing service behind one interface; the case engine never parses documents itself                 |
| 3  | Development data before RBL's cases arrive                    | Controlled test documents, each with its expected result                                                                  |
| 5  | CAM and PD note format                                        | Word and PDF in an interim layout until RBL's template arrives; then the template's format                                 |
| 6  | Evidence region                                               | Page for every value; region where cheaply available                                                                      |
| 7  | Screen structure                                              | One appraisal workspace whose tabs follow the processing order; the prototype's visual style kept                          |
| 8  | Spread before RBL's template                                  | Interim spread on screen, marked interim; Excel export once the template arrives                                          |
| 9  | Approving authority before RBL's matrix                       | Provisional matrix, labelled on screen; TC-27 not counted in C4 while provisional                                          |
| 10 | Where the spread is shown                                     | The Financials section of the Financials and Policy tab, before the norms that test it                                     |
| 11 | CAM sections and review                                       | Eight interim sections; section-by-section review with model-assisted redraft (F-23.6)                                     |
| 12 | CAM templates                                                 | Analysts may make templates; kept bank-wide as data, not configuration (constraint 4 exception)                            |
| 13 | Unclassified documents no published type fits                 | Case document types (F-09.8 to F-09.10); kept with the case, not configuration (constraint 4 exception)                    |
| 14 | Classification and extraction granularity                     | Classification per page; global field list, leftovers and statement tie-out in extraction; application before case (F-04.10) |

### 8.2 Open points

| #   | Open point                                                                                                                                                                                        | Needed before   | Owner |
| --- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------- | ----- |
| 2   | Constitutions: add LLP and public limited to the checklist? Add them if the case set includes either                                                                                              | F-12            | RBL   |
| 4   | Where the model runs for RBL data, and which provider. Development uses recorded answers                                                                                                         | Live RBL data   | RBL and delivery |
| O-1 | **Screens in the code outside this scope**: Rating, Submission, Audit, Memo library, DocReady console, a workbench and case assistant (copilot), and Administration screens beyond Settings and Document types (Users, Templates, Policy, Checklist, Model usage). Bring each into scope with a feature, hide it, or remove it | Phase 8 sign-off | Delivery lead |
| O-2 | **RM-declared turnover against evidenced turnover** was a check in v3.1 (TO-04) and is not among the current cross-verification facts. Restore it for TC-23, or record that TC-23 is met without it | TC-23 scoring   | Delivery lead |
| O-3 | **Prior-year figures** (audited figures against the comparatives in the next year's statements) are configured but switched off. Keep off, or switch on and add to F-19.2                      | TC-23 scoring   | Delivery lead |
| O-4 | Browsers, response-time targets, availability hours and backup for the PoC window (§4.4, §6)                                                                                                     | Live session    | RBL   |
| O-5 | Versions of the test plan and brief to cite (§2)                                                                                                                                                 | Approval of v4.0 | Delivery lead |

---

## Appendix A: Glossary

| Term                       | Meaning                                                                                                   |
| -------------------------- | --------------------------------------------------------------------------------------------------------- |
| Application                | A confirmed proposal from the RM's message, before its document and required-field checks pass            |
| Appraisal                  | The word used on screen for a case                                                                        |
| `as_of`                    | The case's fixed reference date for every age and window check                                            |
| BBG                        | Business Banking Group, RBL Bank                                                                          |
| Bureau report              | A credit bureau's report on the company (commercial) or a person (consumer)                               |
| CAM                        | Credit Approval Memo: the memo credit uses to decide                                                      |
| Case                       | One borrower's application once its checks pass or a person creates it with a reason                      |
| Case document type         | A type a person makes for one case when no published type fits (F-09.8)                                   |
| Cleansed bank credits      | Bank credits after transfers, disbursals, reversals and returns are removed (F-18.2)                      |
| CMA data                   | Credit Monitoring Arrangement data: the borrower's financial projections in the bank's format             |
| Configuration version      | An immutable published set of every rule, threshold and template                                         |
| Cross-verification         | Comparing one fact across the documents that state it (F-19); also "triangulation"                       |
| Deviation                  | A policy norm the case does not meet, in a configured category                                            |
| Discrepancy / finding      | A cross-verification outcome where the sources disagree beyond tolerance                                  |
| GSTR-1, GSTR-3B, GSTR-9    | Monthly outward-supply return, monthly summary return and annual return under GST                         |
| Gap fields                 | Fields read from every document whatever its type, because cross-verification needs them (F-15.9)         |
| Gate                       | A readiness threshold on the checklist (F-13.4)                                                           |
| ITR, Form 26AS             | Income tax return; the tax credit statement                                                               |
| Key field                  | A field that must be confirmed before cross-verification uses it when its confidence is low               |
| Maker-checker              | A decision proposed by one person and confirmed by a different person                                     |
| MPBF                       | Maximum Permissible Bank Finance, a working-capital assessment method                                     |
| Overlay                    | A person's recorded decision kept beside the system's value, never replacing it                           |
| Partner output             | A GST, bank-statement analysis or bureau report from one of RBL's partners, received as a file            |
| PD note                    | Questions for the personal discussion with the promoter                                                   |
| Provisional                | Configuration proposed by the delivery team until RBL supplies its own                                    |
| Query list                 | The consolidated pre-login list of what is needed from the customer (F-14)                                |
| RM                         | Relationship Manager                                                                                      |
| Spread                     | The borrower's financial statements laid out year by year in the bank's format, with ratios               |
| Udyam                      | MSME registration                                                                                         |

## Appendix B: Traceability to the test plan

### B.1 Tests

| TC    | Test                                    | Features               | Criteria   |
| ----- | --------------------------------------- | ---------------------- | ---------- |
| TC-01 | Case from RM email or notes             | F-04                   | C3         |
| TC-02 | Mobile access                           | F-06 (with F-04, F-05) | Functional |
| TC-03 | Bulk and ZIP upload                     | F-05, F-02             | C1         |
| TC-04 | Merged documents                        | F-08                   | C1         |
| TC-05 | Poor-quality documents                  | F-07                   | C1         |
| TC-06 | Classification by content               | F-09                   | C1         |
| TC-07 | Mislabelled file                        | F-10                   | C1         |
| TC-08 | Document attributed to the wrong person | F-10                   | C1         |
| TC-09 | Unrecognised document                   | F-09, F-17             | C1         |
| TC-10 | Partner outputs                         | F-11                   | C1, C3     |
| TC-11 | Complete file                           | F-13                   | C2         |
| TC-12 | Missing documents                       | F-13, F-14             | C2, C6     |
| TC-13 | Incomplete documents                    | F-13                   | C2         |
| TC-14 | Outdated documents                      | F-13                   | C2         |
| TC-15 | Checklist by constitution and product   | F-12                   | C2         |
| TC-16 | Consolidated pre-login query list       | F-14                   | C6         |
| TC-17 | Identity and registration               | F-15                   | C3         |
| TC-18 | Financial statements and spread         | F-15, F-22             | C3, C8     |
| TC-19 | GST                                     | F-15                   | C3         |
| TC-20 | Banking                                 | F-15                   | C3         |
| TC-21 | Confidence and evidence                 | F-16, F-17             | C7         |
| TC-22 | Identity consistency                    | F-19                   | C4, C5     |
| TC-23 | Turnover                                | F-18, F-19             | C4, C5     |
| TC-24 | Bank accounts                           | F-18, F-19             | C4, C5     |
| TC-25 | Existing obligations                    | F-18, F-19             | C4, C5     |
| TC-26 | Policy norms and deviations             | F-20                   | C4, C5     |
| TC-27 | Approving authority                     | F-21                   | C4         |
| TC-28 | Draft CAM                               | F-23                   | C7, C8     |
| TC-29 | PD question note                        | F-24                   | C8         |
| TC-30 | Comparison with RBL's record            | F-25                   | All        |
| TC-31 | End-to-end live run                     | F-27                   | C9         |

### B.2 Criteria

| Criterion              | Produced by        | Measured by | Must meet target       |
| ---------------------- | ------------------ | ----------- | ---------------------- |
| C1 Classification      | F-05, F-07 to F-11 | F-26        | Yes                    |
| C2 Completeness        | F-12, F-13         | F-26        | Or shortfall explained |
| C3 Key fields          | F-04, F-11, F-15   | F-26        | Yes                    |
| C4 Discrepancies found | F-19 to F-21       | F-26        | Yes                    |
| C5 Flag validity       | F-19, F-20         | F-25, F-26  | Yes                    |
| C6 Query coverage      | F-14               | F-26        | Or shortfall explained |
| C7 Traceability        | F-15, F-16         | F-26        | Yes                    |
| C8 Output fitness      | F-22 to F-24       | F-26        | Or shortfall explained |
| C9 Processing time     | F-02, F-27         | F-26        | Baseline only          |

## Appendix C: Where the design lives

This document states what the system must do. How it does it is in the design documents, which change with the code without changing this document.

| Area                                   | Design document                                                                                   |
| -------------------------------------- | ------------------------------------------------------------------------------------------------- |
| Architecture decisions (services, storage, contracts, model layer, test approach) | FRD v3.1 §C.6 until moved to `docs/design/architecture-decisions.md`        |
| Page reading, classification and splitting (F-07 to F-09) | FRD v3.1 F-07 to F-09 until moved to `docs/design/document-intelligence.md`                 |
| Extraction, tables, statement lines, leftovers (F-15) | FRD v3.1 F-15 until moved to `docs/design/extraction.md`                                       |
| Confidence formula (F-17)              | FRD v3.1 F-17.1 until moved to `docs/design/extraction.md`                                        |
| Cross-verification (F-18, F-19)        | `docs/cross-verification-architecture.md`, `docs/cross-verification-schema.md`                     |
| Policy norms and authority (F-20, F-21)| `docs/policy-norms-logic-v2.md`, `docs/policy-authority-changes.md`                               |
| Outputs (F-22 to F-24)                 | `docs/outputs-logic.md`, `docs/outputs-cam-pd.md`                                                  |
| Administration settings (F-00.6)       | `docs/admin-settings.md`                                                                          |
| Screen content and layout              | FRD v3.1 screen mocks; the UI skill (`.claude/skills/creditiq-ui`)                                |
| Configuration file layout              | FRD v3.1 F-00.1 and AD-2b until moved to `docs/design/configuration.md`                           |
| Starting baseline of the repository    | FRD v3.1 §C.5 (history only)                                                                      |
