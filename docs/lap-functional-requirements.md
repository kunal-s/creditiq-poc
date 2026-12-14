# CreditIQ for RBL Bank, Loan Against Property: Functional Requirements

| | |
|---|---|
| Document | Functional requirements for the Loan Against Property (LAP) product in CreditIQ |
| Version | 1.1, 26 November 2026 (reviewed against the RBL scope line by line; gaps closed) |
| Extends | `docs/functional-requirements.md` (FRD v3.0, features F-00 to F-27, Business Banking) |
| Source scope | *Retail Assets AI POC Scope, Track 1 and 2* (RBL, 4 November 2026), §2.2 LAP input documents, §3 use cases, §4 outcomes, §5 success parameters |
| Codebase baseline | `app-creditiq-poc`, branch `dev`, commit `51fbf41` |
| Background | `LAP-Scope-Assessment.md` (market workflow, gap analysis, sizing) |

## Contents

- Part A: Context
  - 1. How to use this document
  - 2. Outcome and scope
  - 3. Principles
  - 4. Users and roles
  - 5. The end-to-end LAP flow
  - 6. Core objects
  - 7. Case stages and statuses
  - 8. Screen map
- Part B: Features, by stage
  - Stage 1: Inbound request (L-01 to L-05)
  - Stage 2: Document checklist (L-06, L-07)
  - Stage 3: Collection tracking (L-08 to L-10)
  - Stage 4: Completeness (L-11 to L-13)
  - Stage 5: Initiating case review (L-14 to L-16)
  - Stage 6: Credit writing (L-17 to L-28)
  - Stage 7: Outputs (L-29 to L-34)
- Part C: Reference
  - C.1 Configuration added or changed
  - C.2 Non-functional requirements
  - C.3 Inputs required from RBL
  - C.4 Releases
  - C.5 Traceability to the RBL scope
  - C.6 Decisions required

---

# Part A: Context

## 1. How to use this document

This document adds LAP as a second product on the CreditIQ pipeline. It does not replace FRD v3. Every principle, control and feature of FRD v3 applies to LAP cases unless a requirement here says otherwise.

- **F-nn** refers to an existing FRD v3 feature. Where LAP reuses one, the requirement here says "extends F-nn" and lists only what changes.
- **L-nn** is a new LAP feature. Requirements are numbered **L-nn.m**.
- **R1** and **R2** mark the release a requirement belongs to (C.4). R1 is the PoC-limited LAP release. R2 adds the legal and technical depth the scope says "may be added based on the selected POC stage".
- Diagrams use Mermaid. Screen mocks use plain text boxes, as in FRD v3. Figures in mocks are illustrative and synthetic.
- Every threshold, haircut, grid and list named here is configuration with a provisional value until RBL's LAP policy arrives (C.3). Nothing in this document is a credit policy.

## 2. Outcome and scope

### 2.1 Outcome

For a LAP application, CreditIQ produces:

1. A case with every applicant, co-applicant, guarantor and property owner, and the property offered.
2. The applicable RBL LAP checklist, per applicant and per property, by stage.
3. A collection tracker showing what was asked, what came back and what is still open.
4. A completeness result and a consolidated query list.
5. A frozen login pack handed to credit, with verification initiation packs (field investigation, RCU, legal, technical).
6. A credit workspace in which the analyst reviews applicants, bureau, banking, income by program, obligations, property, eligibility, cross-checks and policy norms, every figure source-linked.
7. Outputs: an editable LAP CAM in RBL's format, an editable workbook with the financial spread of every self-employed or non-individual applicant and the income and eligibility working, a PD question note, and a draft list of sanction conditions and post-disbursal documents.

### 2.2 In scope

| Area | R1 | R2 |
|---|---|---|
| Borrower profiles | Salaried, self-employed professional (SEP), self-employed non-professional (SENP), non-individual (company, partnership, proprietorship from FRD v3) | Trusts, HUF, LLP |
| Case types | Fresh, balance transfer (BT), top-up, BT plus top-up | Renewal of LRD-style facilities |
| Income programs | Normal income (salaried and self-employed), banking surrogate; other income added to either: rental, agricultural, commission | GST surrogate, gross profit or gross receipts, low LTV, liquid income |
| Property types | Residential, commercial | Industrial, mixed use, plot |
| Property documents | Ownership papers (sale or conveyance deed), property tax receipt, occupancy or completion certificate, approved plan, society NOC and share certificate, owner KYC | Encumbrance certificate, title search report, technical valuation reports, CERSAI search, revenue records (7/12, mutation), list of documents from the existing lender |
| Languages | English, Hindi | Marathi, Gujarati, Tamil, Kannada, Telugu |

### 2.3 Out of scope

- Sanction, decline, pricing and rate decisions. Credit decides (FRD v3 §3.1).
- Generating a property valuation or a legal opinion. CreditIQ reads, compares and highlights the reports of RBL's empanelled vendors.
- Sending anything to the customer, RM, vendor or LOS. Requests and packs are produced for a person to send.
- KFS, sanction letter and loan agreement generation (the LOS produces them).
- Mortgage creation, disbursal, collections and document custody.
- Live integration with LOS, DMS, bureau, CERSAI or registration portals (file-based in the PoC).

## 3. Principles

FRD v3 §3 applies in full: credit decides, traceable, one frozen configuration, nothing learns at runtime, uncertainty surfaced, deterministic re-runs, context-free extraction, no wall clock in rules, licences, data handling, reads as a working bank system. LAP adds five:

1. **Per applicant, then combined.** KYC, bureau, banking and income are assessed for each applicant on their own documents, then combined at case level. A value is never attributed to an applicant without a document that names them or a person's decision.
2. **Program is a credit choice.** CreditIQ computes eligible income under every program the documents support and shows the result of each. The analyst selects the program applied. The selection is recorded with its reason.
3. **The property is one object.** Every property document is linked to one property record. Differences between documents about the same property are findings, never silently merged.
4. **AI reads reports; it does not produce them.** Valuation figures and legal conclusions come only from vendor reports or from a person. CreditIQ never states a property value or a title opinion of its own.
5. **Every limit is shown.** Eligibility shows the loan each constraint allows and which one binds, not only a final number.

## 4. Users and roles

LAP uses the four FRD v3 roles and adds one optional role. Where RBL does not separate credit operations from underwriting, the Credit Operations permissions are given to the Credit Analyst.

| Role | In LAP | Main screens |
|---|---|---|
| Relationship Manager (RM) or sales | Creates the case, adds applicants and the property, uploads documents, works the collection tracker and query list, submits the case for credit | Appraisals, New appraisal; Overview, Applicants, Documents, Collection, Completeness |
| Credit Operations (new, optional) | Login scrutiny: checks the file against the checklist, raises and closes requests, accepts deferrals within delegation, initiates verifications, hands the case to credit | As RM, plus Verification, Review queue |
| Credit Analyst (underwriter) | Reviews applicants, bureau, banking, income, obligations, property, eligibility, cross-checks and norms; selects the income program; drafts and edits the CAM; prepares PD | Every appraisal tab except Comparison |
| Credit Manager | Checker for maker-checker items; approves deviations and waivers within delegation; signs off the CAM for submission; adjudicates in the comparison | Every appraisal tab, Review queue, Scorecard |
| Administrator | Publishes the LAP checklist, document types, programs, grids, norms, CAM template and approval matrix as configuration versions | Administration |

Role gating is enforced on the server (FRD v3 §4).

## 5. The end-to-end LAP flow

The flow has seven stages. Stages 1 to 5 bring the file to credit. Stages 6 and 7 are credit's work and its outputs.

```mermaid
flowchart TB
  subgraph S1["Stage 1. Inbound request"]
    A1["LOS handoff, RM message<br/>or new-application form (L-02)"] --> A2["Applicants and roles (L-03)"]
    A2 --> A3["Property declared (L-04)"]
    A3 --> A4["Indicative eligibility<br/>from declared values (L-05)"]
  end
  subgraph S2["Stage 2. Document checklist"]
    B1["Derive checklist by product, case type,<br/>profile, program, property, stage (L-06)"]
  end
  subgraph S3["Stage 3. Collection tracking"]
    C1["Upload, classify, extract<br/>(F-05 to F-17, L-07)"] --> C2["Request rounds and<br/>item tracking (L-08)"]
    C2 --> C3["Deferrals and waivers (L-09)"]
  end
  subgraph S4["Stage 4. Completeness"]
    D1["Sufficiency per item (L-11)"] --> D2["Readiness and gates (L-12)"]
    D2 --> D3["Query list per applicant (L-13)"]
  end
  subgraph S5["Stage 5. Initiating case review"]
    E1["Submit for credit,<br/>login pack frozen (L-14)"] --> E2["Verification initiation:<br/>FI, RCU, legal, technical (L-15)"]
    E2 --> E3["Credit review cockpit (L-16)"]
  end
  subgraph S6["Stage 6. Credit writing"]
    F1["Applicants and KYC (L-17)"] --> F2["Bureau (L-18)"]
    F2 --> F3["Banking (L-19)"]
    F3 --> F4["Income by program (L-20)"]
    F4 --> F5["Obligations and FOIR (L-21)"]
    F5 --> F6["Property and collateral (L-22)"]
    F6 --> F7["Eligibility (L-23)"]
    F7 --> F8["Cross-verification (L-24)"]
    F8 --> F9["Norms and deviations (L-25)"]
    F9 --> F10["PD (L-26)"]
    F10 --> F11["Risks and mitigants (L-27)"]
    F11 --> F12["CAM drafting and sign-off (L-28)"]
  end
  subgraph S7["Stage 7. Outputs"]
    G1["LAP CAM (L-29)"]
    G2["Spread and eligibility<br/>workbook (L-30)"]
    G3["PD note (L-31)"]
    G4["Conditions and PDD (L-32)"]
  end
  S1 --> S2 --> S3 --> S4
  D3 -.->|"open items"| C2
  S4 --> S5 --> S6 --> S7
  F10 -.->|"answers re-open<br/>or close findings"| F8
```

Three properties hold throughout, as in FRD v3 §5:

- **Late documents.** A document received after the case reaches credit re-runs its own stages and every case-level stage after them. Anything credit has already decided on stays decided unless the new document changes an input it used; then the decision is flagged for re-confirmation, not reversed.
- **Order independence.** The same documents give the same result in any order.
- **Stage 3 and Stage 4 loop.** Completeness feeds the next request round until the credit-review gate is met or credit accepts the case with open items (recorded).

## 6. Core objects

LAP adds six objects to the FRD v3 model (Case, File, Document, Field value, Evidence, Finding, Query item, Review item, Reference record).

```mermaid
erDiagram
  CASE ||--|{ APPLICANT : "has"
  CASE ||--|{ PROPERTY : "secured by"
  PROPERTY ||--|{ OWNERSHIP : "owned through"
  APPLICANT ||--o{ OWNERSHIP : "holds"
  PROPERTY ||--o{ TITLE_EVENT : "chain of"
  PROPERTY ||--o{ VALUATION : "valued in"
  APPLICANT ||--o{ INCOME_SOURCE : "earns"
  APPLICANT ||--o{ OBLIGATION : "owes"
  APPLICANT ||--o| BUREAU_SUMMARY : "scored in"
  CASE ||--o{ REQUEST_ROUND : "asks in"
  REQUEST_ROUND ||--|{ QUERY_ITEM : "contains"
  CASE ||--o{ VERIFICATION_TASK : "initiates"
  CASE ||--o{ ELIGIBILITY_RUN : "computes"
  CASE ||--o{ CONDITION : "proposes"
  DOCUMENT }o--o| APPLICANT : "belongs to"
  DOCUMENT }o--o| PROPERTY : "describes"
  INCOME_SOURCE }o--o{ FIELD_VALUE : "computed from"
  VALUATION }o--|| DOCUMENT : "read from"
```

| Object | What it is | Key attributes |
|---|---|---|
| Applicant | A person or entity on the application | Role (applicant, co-applicant, guarantor, property owner only); profile (salaried, SEP, SENP, non-individual); name, PAN, DOB or incorporation date; relationship to the main applicant; income considered (yes, no); source per field |
| Property | The security offered | Address; survey, CTS, plot or flat number; type; occupancy; built-up and carpet area; age; approvals; declared value; existing charge holder |
| Ownership | An owner's share in a property | Applicant; share (%); mode (sole, joint); source document |
| Title event | One transfer in the chain | Date; instrument (sale, gift, partition, will, release, allotment); from; to; registration number and office; document and page |
| Valuation | One valuer's reading | Valuer; date; market value; distress or forced-sale value; land rate; areas; property age and residual life; remarks; document |
| Income source | One stream of eligible income | Applicant; program; type (salary, business, professional, rent, agriculture, commission, other); gross; haircut; eligible monthly amount; period; working |
| Obligation | One repayment commitment | Applicant; lender; type; sanctioned amount; outstanding; EMI; status (continuing, closing before disbursal, taken over); sources (bureau, bank, declaration) |
| Bureau summary | One applicant's bureau position | Bureau; report date; score; DPD history; enquiries; written-off or settled flags; accounts |
| Request round | One batch of requests to the customer | Number; created; by; items; channel recorded; status |
| Verification task | A check initiated outside CreditIQ | Kind (residence FI, office FI, RCU, legal, technical); target applicant or property; initiated; report received; outcome read; status |
| Eligibility run | One computation of eligibility | Inputs used; program per applicant; constraints and their limits; binding constraint; configuration version; time |
| Condition | A proposed sanction condition or PDD | Text; category (pre-disbursal, PDD, covenant); due stage; source finding or norm |

## 7. Case stages and statuses

### 7.1 Case stages

| Stage | Entered when | Owner |
|---|---|---|
| Intake | The case is created | RM |
| Collection | The first document is uploaded or the first request round is created | RM, Credit Operations |
| Completeness | Every submitted document is classified and extracted | RM, Credit Operations |
| Ready for credit | The credit-review gate is met (L-12), or Credit Operations submits with open items (recorded) | Credit Operations |
| Under review | A credit analyst opens the case from the queue | Credit Analyst |
| PD | The analyst schedules or records the personal discussion | Credit Analyst |
| CAM drafting | Eligibility, norms and cross-checks have run and the analyst starts the CAM | Credit Analyst |
| Submitted | The Credit Manager signs off the CAM for the approving authority | Credit Manager |
| Returned | The case is sent back to collection with a reason | Credit Analyst, Credit Manager |

```mermaid
stateDiagram-v2
  [*] --> Intake
  Intake --> Collection
  Collection --> Completeness
  Completeness --> Collection: open items, next request round
  Completeness --> ReadyForCredit: gate met or submitted with open items
  ReadyForCredit --> UnderReview: analyst opens
  UnderReview --> PD
  PD --> CAMDrafting
  UnderReview --> Returned: file not reviewable
  CAMDrafting --> Returned: material gap found
  Returned --> Collection
  CAMDrafting --> Submitted: manager sign-off
  Submitted --> [*]
```

### 7.2 Query item statuses

```mermaid
stateDiagram-v2
  [*] --> Open
  Open --> Requested: included in a request round
  Requested --> Received: matching document uploaded
  Received --> Accepted: item now satisfied
  Received --> Rejected: still insufficient, reason stated
  Rejected --> Requested: next round
  Requested --> Deferred: deferred to a later stage, with approval
  Open --> Waived: non-mandatory, with authority
  Deferred --> Requested: stage reached
  Accepted --> [*]
  Waived --> [*]
```

## 8. Screen map

LAP keeps the FRD v3 appraisal workspace and adds four tabs: Applicants, Collection, Property, and Income and Eligibility. Tab visibility depends on the product of the case.

```mermaid
flowchart LR
  CW["LAP appraisal workspace"] --> OV["Overview"]
  CW --> AP["Applicants (L-03, L-17)"]
  CW --> DO["Documents (F-05 to F-11)"]
  CW --> CO["Collection (L-08 to L-10)"]
  CW --> CP["Completeness (L-11 to L-13)"]
  CW --> VE["Verification (L-15)"]
  CW --> BB["Bureau and Banking (L-18, L-19)"]
  CW --> IE["Income and Eligibility (L-20, L-21, L-23)"]
  CW --> PR["Property (L-22)"]
  CW --> XV["Cross-verification (L-24)"]
  CW --> PO["Policy (L-25)"]
  CW --> PD["PD (L-26)"]
  CW --> OU["Outputs (L-29 to L-32)"]
  CW --> CM["Comparison (F-25)"]
```

| Tab | Route | Holds | Roles |
|---|---|---|---|
| Overview | `/appraisals/$caseId` | Stage, blockers, next action, indicative eligibility, counts | All |
| Applicants | `/appraisals/$caseId/applicants` | Every applicant with role, profile, KYC status, bureau score, income considered | All |
| Documents | `/appraisals/$caseId/documents` | As FRD v3, with an applicant and property column | All |
| Collection | `/appraisals/$caseId/collection` | Request rounds, open items by applicant, ageing, deferrals | RM, Credit Operations, Analyst, Manager |
| Completeness | `/appraisals/$caseId/completeness` | Checklist by stage and applicant, readiness, gates, query list | All |
| Verification | `/appraisals/$caseId/verification` | FI, RCU, legal and technical tasks, their packs and outcomes | Credit Operations, Analyst, Manager |
| Bureau and Banking | `/appraisals/$caseId/bureau-banking` | Bureau summary per applicant; banking analysis per account | Analyst, Manager |
| Income and Eligibility | `/appraisals/$caseId/eligibility` | Income by program, obligations, FOIR, LTV, eligibility and what-if | Analyst, Manager |
| Property | `/appraisals/$caseId/property` | Property record, ownership, title chain, encumbrances, valuations, LTV | Analyst, Manager |
| Cross-verification | `/appraisals/$caseId/cross-verification` | As FRD v3, with LAP rule areas | Analyst, Manager |
| Policy | `/appraisals/$caseId/policy` | LAP norms, deviations, approving authority | Analyst, Manager |
| PD | `/appraisals/$caseId/pd` | PD questions, PD record, findings answered | Analyst, Manager |
| Outputs | `/appraisals/$caseId/outputs` | CAM, workbook, PD note, conditions and PDD | Analyst, Manager |

The case assistant beside every tab works on a LAP case as on a business banking one (FRD F-23A): one document, identified or not, can be chosen with the "+" and asked about, its figures and ratios each with its page, and any answer drafted into an email.

---

# Part B: Features, by stage

## Stage 1: Inbound request

### L-01. LAP product configuration

**Goal.** Make LAP a selectable product whose checklist, norms, screens and outputs are its own.

**Depends on.** F-00 (configuration catalogue), F-01 (case record).

**Requirements**

- **L-01.1** `config/app.yaml` `products.options` gains `lap` (label "Loan against property"). A case's product is set at creation and can be changed only by the Credit Analyst or Credit Manager before Ready for credit, with a reason. A change re-derives the checklist (L-06).
- **L-01.2** The case ID format is configured per product: `LAP-{year}-{seq:06d}` for LAP, `BBG-{year}-{seq:06d}` for BBG. Sequences are per product and never reused (F-01.5).
- **L-01.3** LAP case types, with message aliases as for BBG:

  | Case type | Meaning | Aliases (provisional) |
  |---|---|---|
  | Fresh | New loan, no existing loan on the property | fresh, new, NTB |
  | Balance transfer | Existing loan on the property taken over from another lender | BT, balance transfer, takeover |
  | Top-up | Additional amount over an existing RBL LAP | top-up, top up, additional |
  | BT plus top-up | Takeover with additional amount | BT with top-up, BT + top-up |

- **L-01.4** LAP-specific case attributes, each with its source and a "not yet confirmed" value: end use (business expansion, working capital, debt consolidation, education, medical, marriage, purchase of property, other); requested tenor in months; requested amount for BT and for top-up separately; LOS application and customer IDs.
- **L-01.5** Facilities (`facilities`) do not apply to LAP. The LAP request is one term loan, or two components for BT plus top-up.
- **L-01.6** The approval matrix (`config/approval_matrix.yaml`) gains a `lap` product with its own bands.
- **L-01.7** Screen labels come from `terminology/rbl.yaml` under a `lap` key.

**Acceptance**
- A LAP case opens with a LAP ID, LAP tabs, the LAP checklist and the LAP CAM template. A BBG case is unchanged.

### L-02. Inbound request capture

**Goal.** Create a LAP case from what arrives first: a LOS handoff, an RM message, or a form.

**Depends on.** L-01, F-04 (proposal from a pasted message).

**Screen mock: New appraisal, LAP**

```text
┌ New appraisal ─────────────────────────────────────────────── Product: [Loan against property ▾] ┐
│ Source   (•) LOS handoff file   ( ) Paste RM message   ( ) Enter details                         │
│                                                                                                   │
│ Request                                   │ Applicants                                            │
│  Case type     BT + top-up    ← msg l.2   │  1 Applicant     Meera Joshi    SENP   PAN ✓  ← LOS   │
│  Amount        ₹ 85,00,000    ← msg l.2   │  2 Co-applicant  Anil Joshi     SAL    PAN ✓  ← LOS   │
│    BT          ₹ 40,00,000                │  + Add applicant                                      │
│    Top-up      ₹ 45,00,000                │                                                       │
│  Tenor         180 months     ← msg l.3   │ Property                                              │
│  End use       Business expansion  ← l.4  │  Residential · self-occupied · Pune 411038  ← msg l.5 │
│  Branch        Pune Camp      ← RM        │  Owners: Meera Joshi, Anil Joshi (joint)              │
│  Application   LA0012345      ← LOS       │  Existing charge: HDFC Bank (BT)                      │
│                                                                                                   │
│ Possible duplicate: PAN of applicant 1 is on LAP-2026-000041 (Under review). [View] [Continue]    │
│                                                                   [Create case]  [Save as draft]  │
└───────────────────────────────────────────────────────────────────────────────────────────────────┘
```

**Requirements**

- **L-02.1** Three sources create a case; each proposed value carries its source, as F-04 does:
  - **LOS handoff file.** A JSON or CSV file in a configured schema (C.1) with application ID, customer ID, product, case type, amount, tenor, branch, RM, applicants and property. File-based in the PoC.
  - **RM message.** F-04 with a LAP vocabulary: property words (flat, bungalow, shop, office, plot, society, CTS, survey), BT and top-up words, co-applicant and relationship words (spouse, wife, husband, father, mother, son, daughter, brother), income words (salary, business, practice, rent).
  - **Form.** The same fields typed by hand.
- **L-02.2** Minimum to create a LAP case: product, main applicant name, case type, amount, and at least the city or PIN of the property. Missing values are shown as "not yet confirmed" and become checklist or query items.
- **L-02.3** Dedupe at creation, shown as warnings that the user confirms or overrides with a reason:
  - any applicant PAN on another open LAP or BBG case;
  - a property with the same normalised address or survey number on another open case (L-22.1 normaliser);
  - an application ID already used.
- **L-02.4** A draft can be saved before creation. A draft has no case ID and no checklist.
- **L-02.5** The case's `as_of` date is the creation date unless the LOS file states a login date.
- **L-02.6** Reference and review inputs (scope §2.1) can be attached to the case at any stage, each as its own reference type, never classified as case evidence:
  - RM or sourcing summary (the RM message of L-02.1, or a separate note);
  - historical CAM, financial spread and eligibility working of earlier RBL loans to the same applicants;
  - prior credit queries and the customer's clarifications to them;
  - reviewer comments from an earlier appraisal.

  They are shown to the analyst in the cockpit (L-16) as prior context, with their dates. Prior queries that are still relevant (same applicant, same document or finding) are shown beside the matching item of the current query list. They feed the comparison (L-34). They never change an extracted value or a computation.

**Acceptance**
- From each source, the case is created with the right product, case type, amounts, applicants and property, each value showing its source.
- A duplicate PAN or property raises the warning and the override is recorded.

### L-03. Applicant set and roles

**Goal.** Record everyone on the application with the role and profile that drive the checklist, income and eligibility.

**Depends on.** L-02; extends F-10 (party attribution).

**Requirements**

- **L-03.1** Roles: applicant (exactly one main applicant), co-applicant, guarantor, property owner only. A person may hold more than one role (for example co-applicant and property owner).
- **L-03.2** Profiles: salaried, SEP (doctor, chartered accountant, architect, lawyer, other configured professions), SENP (trader, manufacturer, service provider), non-individual (constitutions from FRD v3), and non-earning (income not considered).
- **L-03.3** Each applicant carries: name, PAN or Form 60, DOB or incorporation date, constitution (non-individual), GSTIN and Udyam number where held, current address, permanent address, residence ownership (owned, rented, family-owned, employer-provided), gender (optional, for policy only where RBL requires it), relationship to the main applicant, mobile and email as typed (masked in screens), income considered (yes or no), declared monthly income and declared program (optional), and the source of each field.
- **L-03.3a** For a non-individual applicant, its promoters, directors, partners or proprietor are recorded as parties with their roles (FRD v3 F-10.2), whether or not they are co-applicants.
- **L-03.4** Rule, configurable: every owner of the property must be an applicant or co-applicant. An owner who is not is shown as a blocking item (L-06) and a query.
- **L-03.5** Rule, configurable: a non-individual borrower's key person (proprietor, managing partner, promoter director) must be a co-applicant.
- **L-03.6** Age at application and age at loan maturity are computed from DOB, `as_of` and requested tenor, and used by L-23 and L-25.
- **L-03.7** Applicants can be added, edited or removed until Submitted. Each change is recorded and re-derives the checklist. Removing an applicant whose documents are on file moves those documents to "not attributed" for review; nothing is deleted.
- **L-03.8** Party attribution (F-10.3) matches documents to applicants by PAN, Aadhaar last four digits, DIN, then normalised name and DOB. A document that matches no applicant is flagged (F-10).

**Acceptance**
- The checklist and the Applicants tab show one block per applicant with role and profile. Adding a co-applicant adds their items; removing one removes them.
- A property owner who is not an applicant raises the blocking item and the query.

### L-04. Property declaration

**Goal.** Capture the property offered at intake, so the checklist, dedupe and indicative LTV can start before any document arrives.

**Depends on.** L-02.

**Requirements**

- **L-04.1** Property fields at intake: address with PIN; type (residential flat, residential independent house, commercial office, commercial shop, industrial, mixed use, plot); occupancy (self-occupied residence, self-occupied business, rented, vacant); declared market value; declared owners and shares; existing charge holder and outstanding (BT and top-up).
- **L-04.2** More than one property can be offered. Each property is its own record with its own checklist items. Eligibility uses the combined value with LTV applied per property (L-23).
- **L-04.3** Declared values are marked "declared" until a document or a vendor report replaces them (L-22).

**Acceptance**
- Two properties declared produce two property blocks in the checklist and two rows in the LTV table.

### L-05. Indicative eligibility at login

**Goal.** Tell the RM and Credit Operations early whether the request is within range, from declared values.

**Depends on.** L-03, L-04, L-23 (same calculator).

**Requirements**

- **L-05.1** The calculator of L-23 runs on declared income, declared obligations and declared property value, under the declared program (or normal income if none).
- **L-05.2** The result is labelled "Indicative, from declared values" everywhere it appears, and it never enters the CAM.
- **L-05.3** It shows the requested amount, the indicative eligible amount, and the binding constraint (for example "LTV limits the loan to ₹ 78.0 lakh"). It does not show approve or decline language.

**Acceptance**
- With declared values, the Overview shows the indicative amount and the binding constraint. Once documents are extracted, the label changes to "Superseded by the credit computation" with a link to L-23.

---

## Stage 2: Document checklist

### L-06. LAP checklist derivation

**Goal.** Apply the RBL LAP checklist that fits this case, per applicant, per property and per stage.

**Depends on.** L-01 to L-04; extends F-12 (checklist by constitution and product) and F-13.

**Requirements**

- **L-06.1** The checklist is derived from these dimensions, all from the case and never typed:

  | Dimension | Values | Source |
  |---|---|---|
  | Product | lap | L-01 |
  | Case type | fresh, bt, top_up, bt_top_up | L-01.3 |
  | Applicant role | applicant, co_applicant, guarantor, owner | L-03.1 |
  | Applicant profile | salaried, sep, senp, non_individual, non_earning | L-03.2 |
  | Income considered | yes, no | L-03.3 |
  | Income program | normal, banking, gst, rental, gross_profit, low_ltv | L-03.3, then L-20 selection |
  | Property type and occupancy | as L-04.1 | L-04 |
  | Amount band | from configuration | L-01.4 |
  | Bank stage | login, pre_sanction, pre_disbursal, pdd | L-14 |

- **L-06.2** An item is defined in `config/checklist_taxonomy.yaml` with an `applies_to` rule over these dimensions and a `scope` of `case`, `applicant` or `property`. Example:

  ```yaml
  - id: lap_salary_slips
    name: Salary slips, latest three months
    product: lap
    scope: applicant
    applies_to: {profile: [salaried], income_considered: true}
    stage: login
    satisfied_by: [salary_slip]
    coverage: {kind: months, count: 3, consecutive: true, latest_within_days: 45}
    blocking: true
    weight: 4
    why: Establishes current gross and net salary and deductions.
    basis: RBL LAP policy, income documents.
    request: Salary slips for the latest three months of {applicant}
  ```

- **L-06.3** Applicant-scoped items repeat per matching applicant and name the applicant in the item and its request. Property-scoped items repeat per property.
- **L-06.4** Each item carries a stage. The checklist screen shows all stages, and the gates (L-12) count only the stages up to the gate.
- **L-06.5** Items that do not apply are listed under "Not applicable" with the reason (for example "Not applicable: Anil Joshi is salaried"), so the scorer can see why an item was excluded.
- **L-06.6** Alternative documents: an item may be satisfied by any one of a set (for example address proof by utility bill, rent agreement or passport). The first satisfying document in the set is used; others are listed as additional.
- **L-06.7** The checklist is re-derived when any dimension changes, including the program selected by the analyst in L-20. Items already satisfied keep their documents. Items that no longer apply move to "Not applicable", never deleted.
- **L-06.8** Until RBL's LAP checklist arrives, a provisional checklist is shipped (C.3) and marked `source: provisional` on each item.

**Provisional LAP checklist outline**

| Section | Case-level | Per applicant | Per property |
|---|---|---|---|
| Application | Application form, signed; declarations; RM or sourcing summary | Consent; photograph | |
| KYC | | PAN or Form 60; identity proof (Aadhaar masked, passport, voter ID, driving licence), with original-seen-and-verified (OSV) marking; photograph; signature proof (cancelled cheque or bank verification); non-individual: authorised-person document | |
| Address and residence | | Current address proof; permanent address proof where different; residence ownership proof or rent agreement; utility bill (electricity or gas) | |
| Business and constitution | | SENP and SEP: business proof (GST registration, Udyam, Shop Act), vintage proof; partnership or LLP: deed and registration proof; company: FRD v3 constitution items; details of directors, shareholders or partners | |
| Income | | Salaried: salary slips (3 months), Form 16 (latest year), salary certificate where required, salary credits in bank; SEP and SENP: ITR with computation (2 or 3 years per program), financials (P&L, balance sheet, schedules, audit report where audited, provisional for the current year), GST returns (GST program), sales and purchase records or business registers, TDS certificates; professional: registration and qualification certificate | |
| Other income | | Rental: rent agreement, rent credits; agricultural: land record and income proof; commission: certificate, slips and TDS evidence | |
| Banking | | Bank statements of all declared accounts (salary, business, rent credits, EMI accounts), 6 or 12 months per program | |
| Bureau and loans | Consumer bureau for each applicant (bank-obtained); commercial bureau for non-individual | For every running loan: sanction letter, SOA, repayment schedule, loan agreement where required; closure letter for loans shown as closed but still on the bureau; foreclosure letter for BT | |
| Property | | Owner KYC | Title document (sale or conveyance deed); chain documents; property tax receipt (latest); OC or CC; approved plan; society NOC and share certificate (flats); R2: EC, title search report, two valuation reports, CERSAI search, revenue records |
| BT | | | Sanction letter and SOA of existing lender; list of documents held by existing lender |
| Supporting and exception | Affidavits and discrepancy declarations, as raised; approval, deferral or waiver documents | Customer explanations, as raised | |

**Acceptance**
- For each case in the test set, the derived checklist matches RBL's applicable checklist, per applicant and per property, including the "not applicable" items.

### L-07. LAP document catalogue

**Goal.** Classify and extract every document the LAP checklist asks for.

**Depends on.** F-07 to F-17 (reading, splitting, classification, extraction, evidence, review). Each type is added to `config/ingestion/document_types.json`, `config/document_types.yaml`, `config/ingestion/fields.yaml` and `app.yaml` `label_keywords`, with fixtures.

**Requirements**

- **L-07.1** New document types. "Key fields" are the critical fields scored under C1 to C3 of the success measures; every other field is extracted with evidence but not scored as critical.

  | Type id | Document | Scope | Key fields | Permitted age | Release |
  |---|---|---|---|---|---|
  | `lap_application_form` | Application form | Case | Applicant names, PAN, DOB, amount, tenor, end use, property address, signatures | 90 days | R1 |
  | `individual_pan` | PAN card (individual) | Applicant | PAN, name, father's name, DOB | None | R1 |
  | `aadhaar_masked` | Aadhaar (masked) | Applicant | Last four digits, name, DOB or YOB, address | None | R1 |
  | `passport` / `voter_id` / `driving_licence` | Other OVDs | Applicant | Number, name, DOB, address, expiry | Valid on `as_of` | R1 |
  | `utility_bill` | Electricity, gas, water, telephone bill | Applicant | Name, address, bill date, consumer number | 60 days | R1 |
  | `rent_agreement` | Rent or leave-and-licence agreement | Applicant or property | Parties, property address, rent, deposit, start, end, registration | Current on `as_of` | R1 |
  | `salary_slip` | Salary slip | Applicant | Employer, employee, month, gross, each earning, each deduction, net pay | 45 days (latest) | R1 |
  | `form_16` | Form 16 Part A and B | Applicant | Employer TAN, employee PAN, assessment year, gross salary, exemptions, taxable income, TDS | Latest FY | R1 |
  | `salary_certificate` | Employer salary certificate | Applicant | Employer, employee, designation, joining date, gross, net | 60 days | R1 |
  | `individual_itr` | ITR (individual) with computation | Applicant | PAN, AY, form type, gross total income by head, deductions, taxable income, tax paid, filing date, acknowledgement | Latest 2 or 3 AYs | R1 (extends `income_tax_return`) |
  | `form_26as_ais` | Form 26AS or AIS | Applicant | PAN, AY, TDS by deductor, total credits | Latest FY | R2 |
  | `consumer_bureau_report` | Consumer bureau report (CIBIL and equivalents) | Applicant | Score, report date, accounts (lender, type, sanctioned, outstanding, EMI, DPD string, status), enquiries | 30 days | R1 |
  | `loan_soa` | Loan statement of account | Applicant | Lender, account, sanctioned amount, outstanding, EMI, ROI, tenor, start, repayment track | 30 days | R1 |
  | `repayment_schedule` | Repayment schedule | Applicant | Lender, account, EMI, remaining tenure | 30 days | R1 |
  | `foreclosure_letter` | Foreclosure or payoff letter | Case | Lender, account, payoff amount, valid until | Valid on `as_of` | R1 |
  | `lender_document_list` | List of documents held by existing lender | Property | Lender, account, property, document list | 30 days | R2 |
  | `sale_deed` | Sale or conveyance deed | Property | Seller, buyer, property description, area, consideration, stamp duty, registration number, date, sub-registrar office | None | R1 |
  | `chain_deed` | Earlier deed in the chain (sale, gift, partition, release, allotment, will) | Property | Instrument, parties, date, registration, property description | None | R2 |
  | `property_tax_receipt` | Property tax receipt | Property | Assessee name, property ID, address, period, amount paid | Current year | R1 |
  | `occupancy_certificate` | OC or completion certificate | Property | Authority, property, date, building or wing | None | R1 |
  | `approved_plan` | Approved building plan or sanction | Property | Authority, approval number, date, permitted floors and area | None | R1 |
  | `society_noc` / `share_certificate` | Society NOC and share certificate | Property | Society, member, flat number, share numbers, NOC date | 90 days (NOC) | R1 |
  | `encumbrance_certificate` | Encumbrance certificate | Property | Property, period, each transaction (date, nature, parties, registration) | 30 days | R2 |
  | `title_search_report` | Legal title search report and opinion | Property | Advocate, period searched, chain of title, encumbrances, opinion (clear, clear with conditions, not clear), documents to be deposited | 90 days | R2 |
  | `valuation_report` | Technical valuation report | Property | Valuer, inspection date, address, type, areas (land, built-up, carpet), age, residual life, land rate, market value, distress value, approvals seen, deviations, geo-coordinates, photos | 90 days | R2 |
  | `cersai_search` | CERSAI search result | Property | Search date, asset ID, security interests found (lender, date) | 30 days | R2 |
  | `revenue_record` | 7/12 extract, mutation entry, khata, patta | Property | Survey number, owner names, area, mutation history | 90 days | R2 |
  | `gst_registration` | GST registration certificate | Applicant | GSTIN, legal name, trade name, address, date of registration | None | R1 |
  | `udyam_certificate` | Udyam registration | Applicant | Udyam number, enterprise name, type, date of incorporation, NIC codes | None | R1 |
  | `shop_establishment` | Shop and establishment certificate | Applicant | Number, name, address, date, validity | Valid on `as_of` | R1 |
  | `professional_registration` | Professional registration (medical council, ICAI, COA, bar council) | Applicant | Registration number, name, qualification, body, date | Valid on `as_of` | R1 |
  | `qualification_certificate` | Degree or qualification certificate (MBBS, MD, CA, other) | Applicant | Name, qualification, institution or university, year | None | R1 |
  | `consent_form` | Customer consent (bureau, KYC, data processing) | Applicant | Applicant name, purposes consented, date, signature | 90 days | R1 |
  | `photograph` | Applicant photograph (standalone or affixed on the form) | Applicant | Applicant attributed, cross-signature present, date where stated | 90 days | R1 |
  | `form_60` | Form 60 (in place of PAN) | Applicant | Name, DOB, address, document relied on, date, signature | 90 days | R1 |
  | `signature_proof_cheque` | Cancelled cheque or bank-verified signature proof | Applicant | Account holder, bank, IFSC, account number (masked), signature present | None | R1 |
  | `residence_ownership_proof` | Proof of ownership of the residence (where not the property offered): tax receipt, deed, allotment letter | Applicant | Owner names, address, document date | Current year for tax receipts | R1 |
  | `partnership_llp_deed` | Partnership deed or LLP agreement, and proof of application for registration | Applicant | Firm name, partners and shares, date, registration status, authorised signatories, borrowing powers | None | R1 |
  | `authority_letter` | Authorised-person document (board resolution, partners' authority letter, LLP resolution) | Applicant | Entity, authorised persons, purpose, date, signatures | 90 days | R1 (extends `board_resolution_borrowing`) |
  | `sales_purchase_register` | Sales and purchase records or registers | Applicant | Period, monthly sales and purchases, top customers and suppliers | 90 days | R1 |
  | `business_register` | Other business registers (stock, daybook, OPD register for clinics) | Applicant | Register kind, period, monthly totals | 90 days | R1 |
  | `tds_certificate` | TDS certificate (Form 16A) | Applicant | Deductor, TAN, deductee PAN, period, amount paid or credited, TDS | Latest FY | R1 |
  | `existing_loan_sanction_letter` | Sanction letter of an existing loan (other lenders and RBL) | Applicant | Lender, facility, amount, ROI, tenor, EMI, security, date | None | R1 (extends `sanction_letter`) |
  | `loan_agreement` | Loan agreement of an existing loan | Applicant | Lender, borrowers, amount, tenor, security, date | None | R1 |
  | `loan_closure_letter` | Closure letter or NOC of a closed loan | Applicant | Lender, account, closure date, no-dues statement | None | R1 |
  | `agricultural_income_proof` | Agricultural land record and income proof (7/12, crop certificate, mandi or APMC receipts, sale bills) | Applicant | Owner, survey number, area, crop, season, income or sale amount | 12 months | R1 |
  | `commission_certificate` | Commission certificate (insurance or other principal) | Applicant | Principal, agent, agency code, period, commission earned | 12 months | R1 |
  | `commission_slip` | Commission statement or slip | Applicant | Principal, agent, month, gross commission, TDS | 45 days (latest) | R1 |
  | `affidavit_declaration` | Affidavit or discrepancy declaration | Case or applicant | Declarant, subject, date, notarisation, stamp | None | R1 |
  | `customer_explanation` | Customer explanation letter | Case or applicant | Author, subject, finding or query addressed, date, signature | None | R1 |
  | `approval_waiver_document` | Approval, deferral or waiver document issued outside CreditIQ | Case | Approver, item, decision, conditions, date | None | R1 |

- **L-07.2** Reused types: `bank_statement`, `audited_financial_statements` (also provisional and non-audited P&L, balance sheet, schedules and audit report for SEP and SENP), `gstr_3b`, `gstr_1`, `income_tax_return` (business), `sanction_letter`, `commercial_bureau_report`, and the FRD v3 company types (certificate of incorporation, MOA and AOA, board resolution, company PAN, director KYC). The partnership or LLP deed is new in L-07.1; FRD v3 does not read it, and BBG partnerships gain it from this work.
- **L-07.2a** Field and residence verification reports (`fi_report`) and RCU reports (`rcu_report`) are classified and read for outcome and remarks (L-15.5).
- **L-07.3** Language: types marked "Property" are read in English and Hindi in R1, and in the R2 languages (§2.2). The OCR language is detected per page. A page in an unsupported script is graded for review, not extracted.
- **L-07.4** Property bundles are commonly scanned as one file. Splitting (F-08) must separate deeds, tax receipts, OC, plans and NOCs inside one file, using the sibling-document pass (F-08.1).
- **L-07.5** Party attribution for property documents uses owner names; for income documents, PAN and employee or assessee name.
- **L-07.6** Integrity checks (F-07A) run on every new type. Salary slips, rent agreements, property tax receipts and utility bills are the priority for template and edit detection.

**Acceptance**
- Classification, key-field and table extraction accuracy are measured per type on the LAP test set, reported separately for English and for regional-language documents.

---

## Stage 3: Collection tracking

### L-08. Request rounds and item tracking

**Goal.** Know at any time what has been asked of the customer, when, what came back, and what is still open, per applicant.

**Depends on.** L-06, F-13, F-14.

**Screen mock: Collection tab**

```text
┌ Collection · LAP-2026-000052 · Round 2 of 2 · 6 open · oldest 5 days ────── [New round] [Copy round 2] ┐
│ Applicant / property        Item                                   Status       Round   Age   Action   │
│ Meera Joshi (SENP)          ITR AY 2024-25 with computation        Requested    2       3d             │
│                             Bank statement HDFC ****4521, 12 m     Rejected     1 → 2   5d   Why ▸     │
│                             (Apr to Jun 2026 missing)                                                  │
│ Anil Joshi (salaried)       Salary slips Aug to Oct 2026           Accepted     1       -    → doc 14  │
│                             Form 16 FY 2025-26                     Received     2       0d   Review ▸  │
│ Property 1, Pune 411038     Occupancy certificate                  Deferred     1       -    PDD · CM ✓│
│                             Society NOC                            Requested    2       3d             │
│ Case                        Foreclosure letter, HDFC Bank          Requested    1 → 2   5d             │
│                                                                                                         │
│ Closed this round: 9 accepted · 1 waived                    Credit-review gate: 78% (needs 85%)        │
└─────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

**Requirements**

- **L-08.1** A request round is created by the RM or Credit Operations from the current query list (L-13). It snapshots the items included, the wording, the user and the time. Creating a round sends nothing; the round can be copied as email or text (F-14.3) and the channel used is recorded by the user.
- **L-08.2** Each query item has the statuses of §7.2. Transitions:
  - Requested to Received when a newly uploaded document is attributed to the item's applicant or property and classified as a satisfying type.
  - Received to Accepted when completeness (L-11) marks the item satisfied.
  - Received to Rejected when the item stays insufficient; the reason is the deficiency from L-11 and becomes the wording in the next round.
- **L-08.3** Item age is counted in working days from the first round that requested it, using a configured holiday calendar. Ageing bands (for example 0 to 3, 4 to 7, over 7 days) are configuration.
- **L-08.4** An item requested in more than a configured number of rounds (default 2) is highlighted for the RM and shown to Credit Operations.
- **L-08.5** The tracker shows per applicant and per property: open, received awaiting review, accepted, deferred, waived.
- **L-08.6** Every transition is in the audit trail with the document that caused it.
- **L-08.7** The Appraisals list gains filters for collection status: awaiting customer, awaiting review, ready for credit, and oldest open item.
- **L-08.8** Customer clarifications: a clarification item (L-13 clarifications section) is answered by uploading the customer's explanation letter (`customer_explanation`, L-07) or by recording the explanation as typed, with who gave it and when. The answer is linked to the finding it explains. The analyst decides whether the finding is resolved (FRD v3 F-19 decision); the answer alone resolves nothing.

**Acceptance**
- After two rounds with partial responses, the tracker shows the correct status, round history and age for every item, and the second round contains only the items still open, with the deficiency wording for rejected ones.

### L-09. Deferrals and waivers

**Goal.** Let an item move to a later stage or be waived only with the right authority, and keep it visible until closed.

**Depends on.** L-08, F-21 (approving authority).

**Requirements**

- **L-09.1** Deferral: an item can be deferred to pre-sanction, pre-disbursal or PDD. Each item's configuration says whether it may be deferred and to which stages. The user records a reason and a target date.
- **L-09.2** Waiver: only non-mandatory items, with a reason.
- **L-09.3** Authority for deferrals and waivers comes from a configured delegation table by item category and amount band (for example Credit Operations may defer society NOC to pre-disbursal; OC deferral to PDD needs the Credit Manager). A user without authority can propose; the approver accepts or declines.
- **L-09.4** Deferred items stay on the checklist under their new stage, appear in the CAM's documentation section, and become proposed conditions (L-32).

**Acceptance**
- A deferral by a user without authority waits for the approver. An approved deferral moves the item to its stage and appears in the conditions list.

### L-10. Collection view for the RM

**Goal.** Give the RM, on a phone or desktop, one view of what to collect next.

**Depends on.** L-08; extends F-06 (mobile RM screens).

**Requirements**

- **L-10.1** The RM view lists open items grouped by the person who must provide them (applicant, co-applicant, employer, existing lender, society), with the plain-language request.
- **L-10.2** Upload from the phone camera attaches the capture to the item the RM selects. The capture is still classified by content (FRD v3 F-09); a disagreement with the selected item is a label mismatch.
- **L-10.3** The view shows the next gate and how many blocking items stand between the case and it.

**Acceptance**
- On a phone, the RM sees open items per person and can capture a document against an item; the document is classified and the item's status updates.

---

## Stage 4: Completeness

### L-11. LAP document sufficiency

**Goal.** Mark every LAP checklist item satisfied, insufficient or missing, with the specific deficiency.

**Depends on.** L-06, L-07; extends F-13.

**Requirements**

- **L-11.1** Statuses and their meaning are those of F-13.1, plus "Deferred" (L-09) and "Not applicable" (L-06.5).
- **L-11.2** LAP sufficiency checks, in addition to F-13.2:

  | Item | Check | Deficiency wording (example) |
  |---|---|---|
  | Salary slips | Required months present, consecutive, latest within permitted age, same employer, employee name matches applicant | "Salary slip for September 2026 is missing." |
  | Form 16 | Latest FY, Part A and Part B both present, PAN matches | "Form 16 Part B is missing." |
  | ITR | Required AYs present, computation attached, acknowledgement present, filed (not draft) | "ITR AY 2024-25 has no computation of income." |
  | Bank statements | Every declared account and every account receiving salary or business credits; required months; no gaps; account holder matches | "HDFC ****4521: April to June 2026 are missing." |
  | KYC | Identity and address proofs per applicant; OVD valid on `as_of`; name and DOB consistent with PAN | "Passport of Anil Joshi expired on 3 March 2026." |
| KYC OSV | Original-seen-and-verified marking (stamp, name and signature of the bank official, date) on every KYC copy where RBL requires it | "PAN copy of Meera Joshi has no OSV marking." |
| Form 60 | Accepted only for an applicant without PAN; signed; document relied on is on file | "Form 60 of Anil Joshi is unsigned." |
| Signature proof | Cancelled cheque or bank verification for every signatory; account holder matches | "Signature proof is needed for Anil Joshi." |
| Photograph and consent | One per applicant; consent covers the purposes RBL requires; signed and dated | "Consent of Anil Joshi does not cover bureau enquiry." |
| Residence | Current address proof matches declared residence; permanent address proof where different; residence ownership proof where residence is declared as owned | "Residence is declared as owned; proof of ownership is needed." |
| Partnership or LLP deed | Present for a firm applicant; partners on the deed match the parties; registration or proof of application | "Partnership deed names three partners; two are on the application." |
| Business records | Sales and purchase records or registers cover the required months | "Sales register for July to September 2026 is needed." |
| TDS certificates | Form 16A for income declared as professional or commission receipts, for the latest FY | "Form 16A for FY 2025-26 from the insurance principal is needed." |
| Existing loans | Sanction letter and SOA for every running loan; closure letter for a loan shown closed by the customer but live on the bureau | "Closure letter for the Axis Bank personal loan is needed; the bureau shows it as live." |
| Other income | Rental: agreement current, rent credits present; agricultural: land record and income proof for the latest season; commission: certificate or slips for the required months | "Commission slips for August and September 2026 are needed." |
| Exceptions | An affidavit or explanation that an item or finding relies on is signed, dated and, where required, notarised or stamped | "The name-discrepancy affidavit is not notarised." |
  | Address proof | Address matches the declared residence; age within permitted days | "Electricity bill is dated 12 June 2026; a bill within 60 days is needed." |
  | Consumer bureau | One report per applicant, within permitted age | "Bureau report for Anil Joshi is not on file." |
  | Running loans | SOA for every active loan on the bureau that is not closing | "SOA for the Bajaj Finance loan (EMI ₹ 18,400) is needed." |
  | BT | Foreclosure letter valid on `as_of`; SOA of the loan to be taken over | "Foreclosure letter from HDFC Bank expired on 20 November 2026." |
  | Title document | Present; registered (registration number and date); buyers include every declared owner | "Sale deed names only Meera Joshi; Anil Joshi is declared as joint owner." |
  | Property tax receipt | Latest period; property ID and address match the deed | "Tax receipt is for 2024-25; 2026-27 is needed." |
  | OC or CC | Present for constructed property; building and wing match | "Occupancy certificate is for Wing B; the flat is in Wing C." |
  | Society NOC | Flats in a society; within permitted age | "Society NOC is needed for flat 402." |
  | R2: EC | Period covers the configured years; property matches | "EC covers 2013 to 2026; 2011 to 2013 are needed." |
  | R2: valuation | Number of reports by amount band (for example two above a configured value); within permitted age | "A second valuation report is needed for a property above ₹ 1 crore." |

- **L-11.3** Checks that need values from more than one document (for example "buyers include every declared owner") run after extraction and are recorded with evidence for both sides.
- **L-11.4** A defect never lowers extraction confidence (F-13.3).
- **L-11.5** Document status. Every document in the inventory carries one of: available (classified and accepted), incomplete, poor quality (grade C or U, F-07), duplicate, unrecognised (unclassified after review), not applicable (classified but not required by this case's checklist). These are the statuses scope §3A names; they are shown on the Documents tab and in the login pack.
- **L-11.6** Duplicates are detected at document level, not only as identical files:
  - exact: same file hash (FRD v3);
  - same document re-scanned or re-exported: same type, same party, and the same key fields (for example the same salary slip month and net pay, the same statement account and period, the same deed registration number), or near-identical page images;
  - overlapping: two bank statements of the same account with overlapping periods, merged into one coverage with the overlap shown.

  A duplicate is linked to the document it repeats. The better-graded copy is used and the other is marked duplicate; a person can swap them. Duplicates that differ in a key field are not duplicates: they are a finding (possible alteration) for review.

**Acceptance**
- On the controlled variants (missing, incomplete, outdated, wrong applicant, wrong property), each item has the expected status and the specific deficiency.

### L-12. Readiness and gates

**Goal.** Show how close the case is to each stage, and stop a case reaching credit with a blocking gap unless someone decides it should.

**Depends on.** L-11; extends F-13.4, F-13.5.

**Requirements**

- **L-12.1** Four gates, each counting the items of its stage and every earlier stage:

  | Gate | Stages counted | Threshold (provisional) | Effect |
  |---|---|---|---|
  | Login complete | Login | 100% of blocking login items | Case may be submitted for credit |
  | Credit review | Login | Configured % (default 85%) and no blocking item open | Case enters the credit queue without exception |
  | Sanction | Login, pre-sanction | 100% of blocking items, or deferred with approval | CAM may be signed off for submission |
  | Disbursal | Login, pre-sanction, pre-disbursal | 100%, or deferred to PDD with approval | Shown for information; disbursal is outside CreditIQ |

- **L-12.2** Readiness is the weighted proportion satisfied, by section and item weight, shown per gate.
- **L-12.3** Credit Operations may submit a case for credit below the credit-review gate with a reason; the case enters the queue marked "Submitted with open items" and the open items are listed in the cockpit (L-16).

**Acceptance**
- A case with one blocking item open cannot pass the credit-review gate whatever its readiness percentage, and can be submitted only with the recorded exception.

### L-13. Consolidated query list per applicant

**Goal.** One list of everything needed, grouped by who provides it.

**Depends on.** L-11; extends F-14.

**Requirements**

- **L-13.1** The list is generated as in F-14.1, with three sections (documents needed, documents to redo, clarifications), and within each section grouped by applicant, property and case.
- **L-13.2** Clarifications include LAP cross-check findings that need the customer's explanation (L-24): for example an EMI in the bank statement not on the bureau or declaration, a salary credit lower than the slip, an owner name spelled differently across deeds.
- **L-13.3** Wording comes from configured phrasing with the applicant's name and the item's specific deficiency.
- **L-13.4** The list feeds request rounds (L-08). Items already requested show their round.

**Acceptance**
- TC-16 equivalent for LAP: at least 80% of the document and data queries RBL credit raised on each test case appear in the list.

---

## Stage 5: Initiating case review

### L-14. Submission for credit and the login pack

**Goal.** Hand the case to credit as a fixed, reviewable package.

**Depends on.** L-12.

**Requirements**

- **L-14.1** Credit Operations (or the RM where no Credit Operations role is used) submits the case for credit with a note. Submission requires the login-complete gate or the recorded exception (L-12.3).
- **L-14.2** On submission, a **login pack** is frozen: the document inventory with statuses, the applicant set, the property record as declared and as read, the checklist and gate results, open items with their ages, the indicative eligibility (L-05), and the configuration version. Later changes do not alter the pack; they appear as changes since submission.
- **L-14.3** The case's bank stage moves to pre-sanction. Pre-sanction items become active on the checklist.
- **L-14.4** Assignment: the case enters the credit queue. Assignment to an analyst follows a configured rule (branch or region, amount band, round robin), and can be changed by the Credit Manager.
- **L-14.5** The turnaround clock starts at submission and is shown on the case and the Appraisals list. Time in credit, time waiting for customer and time waiting for vendors are counted separately (supports the reviewer-time measure of scope §5).

**Acceptance**
- After submission, the login pack can be opened and does not change when a new document is added; the change appears as "since submission".

### L-15. Verification initiation and tracking

**Goal.** Start the field, fraud, legal and technical checks with the right pack, and track them until their reports are read.

**Depends on.** L-14.

**Requirements**

- **L-15.1** Verification tasks are proposed from configuration when the case is submitted:

  | Kind | Proposed when | Pack contents |
  |---|---|---|
  | Residence FI | Every applicant whose income is considered, and the property address if self-occupied | Applicant name, address, contact as typed, points to verify (residence ownership, family, stability) |
  | Office or business FI | SEP and SENP applicants | Business name, address, activity, points to verify (existence, activity, staff, stock, signage) |
  | RCU sampling | Rule-based list plus risk-based additions | Documents selected and why (see L-15.2) |
  | Legal | Every property | Property description, owners, chain documents on file, EC period required, BT lender |
  | Technical | Every property; number of valuers by amount band | Property address, type, declared area, approvals on file, owner contact |

- **L-15.2** RCU sampling selects documents by configured rules (for example all salary slips and ITRs for amounts above a band, a percentage of KYC documents) and adds every document with an integrity flag (F-07A), a label mismatch, or a cross-check finding on its content. Each selection states its reason.
- **L-15.3** CreditIQ produces each pack as a PDF and a list of files; nothing is sent. The user records the vendor and the date initiated.
- **L-15.4** Task statuses: proposed, initiated, report received, read, reviewed. A received report is uploaded to the case, classified (L-07: valuation report, title search report, FI report, RCU report) and linked to its task.
- **L-15.5** Report reading:
  - R1: FI and RCU reports are read for outcome (positive, negative, refer) and remarks.
  - R2: valuation and legal reports are read in full and feed L-22.
- **L-15.6** A negative or refer outcome raises a review item for the analyst and appears in the cockpit and the CAM.

**Acceptance**
- On submission, the proposed tasks match the configuration for the case; the RCU list states a reason per document; an uploaded report is linked to its task and its outcome is read.

### L-16. Credit review cockpit

**Goal.** Give the analyst one starting view of the case.

**Depends on.** L-14, L-15.

**Screen mock: Overview for credit**

```text
┌ LAP-2026-000052 · Meera Joshi + 1 · BT + top-up ₹ 85.0 L · 180 m · Pune Camp ─── Under review · day 2 ┐
│ Request          BT ₹ 40.0 L (HDFC Bank) + top-up ₹ 45.0 L · end use: business expansion            │
│ Applicants       Meera Joshi, SENP, 46 y (61 at maturity), bureau 762                               │
│                  Anil Joshi, salaried, 49 y (64 at maturity), bureau 741                            │
│ Property         Residential flat, self-occupied, Pune 411038 · declared ₹ 1.30 Cr · R2 valuations: 0│
│ Indicative       ₹ 78.0 L · LTV binding (declared value)                                            │
│                                                                                                     │
│ Login pack       Submitted 24 Nov by Credit Operations · readiness 91% · 2 open items               │
│ Open items       Society NOC (requested, 3d) · OC deferred to PDD (approved)                        │
│ Verification     Residence FI: positive · Office FI: initiated · RCU: 6 docs initiated              │
│                  Legal: initiated · Technical: 2 valuers initiated                                  │
│ Flags            2 integrity flags (salary slip Sep 2026) · 3 cross-check findings · 1 bureau flag  │
│                                                                                                     │
│ Next             Confirm income program for Meera Joshi ▸   Review bureau flag ▸   Open PD ▸        │
└─────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

**Requirements**

- **L-16.1** The cockpit shows: request, applicants with age at maturity and bureau score, property with declared and read values, indicative eligibility, total exposure (L-21.6), login pack summary, open items, verification status, flags (integrity, cross-check, bureau, verification outcomes), reference inputs on file (L-02.6), and the next actions.
- **L-16.2** Next actions are derived from what blocks the next credit step: program not selected, findings undecided, verification outcomes unreviewed, PD not recorded, CAM sections not drafted.
- **L-16.3** The analyst can return the case to collection (§7.1 Returned) with a reason and the items needed; the items join the next request round.

**Acceptance**
- The cockpit lists every open item and flag of the case and each next action opens the screen where it is resolved.

---

## Stage 6: Credit writing

Credit writing is the analyst's work from the cockpit to a signed-off CAM. Each feature below produces a section of the CAM (L-29) and a sheet of the workbook (L-30). The analyst can work in any order; the CAM shows which sections still lack an input.

```mermaid
flowchart LR
  subgraph IN["Inputs (extracted, with evidence)"]
    K["KYC"]:::i
    B["Bureau"]:::i
    BK["Bank statements"]:::i
    IT["ITR, Form 16, slips,<br/>financials, GST, rent"]:::i
    P["Property documents<br/>and vendor reports"]:::i
  end
  K --> A1["L-17 Applicant review"]
  B --> A2["L-18 Bureau summary"]
  BK --> A3["L-19 Banking analysis"]
  IT --> A4["L-20 Income by program"]
  A3 --> A4
  A2 --> A5["L-21 Obligations"]
  A3 --> A5
  A4 --> E["L-23 Eligibility"]
  A5 --> E
  P --> A6["L-22 Property, title,<br/>valuation, LTV"]
  A6 --> E
  A1 --> X["L-24 Cross-verification"]
  A4 --> X
  A6 --> X
  E --> N["L-25 Norms, deviations,<br/>approving authority"]
  X --> N
  N --> PD["L-26 PD"]
  X --> PD
  PD --> R["L-27 Risks and mitigants"]
  R --> C["L-28 CAM drafting,<br/>review, sign-off"]
  classDef i fill:#eef,stroke:#88a
```

**Worked example used in this stage.** Synthetic. Meera Joshi (SENP, proprietor of a printing business, 46) and Anil Joshi (salaried, 49), joint owners of a self-occupied flat in Pune. Request: BT of ₹ 40.0 lakh from HDFC Bank plus top-up of ₹ 45.0 lakh, 180 months. All rates, grids and haircuts are provisional configuration.

### L-17. Applicant and KYC review

**Goal.** Confirm who the applicants are, that their documents agree, and that each meets the profile rules.

**Depends on.** L-03, L-07, F-10.

**Requirements**

- **L-17.1** Per applicant, the Applicants tab shows name, PAN, DOB, address as read from each KYC document, side by side, with differences marked (name spelling, initials, DOB, address).
- **L-17.2** Derived per applicant: age at application, age at maturity, residence stability (from address proofs and FI), employment or business vintage (from Form 16 history, salary certificate, GST or Udyam registration date, ITR history).
- **L-17.3** Profile checks from configuration: minimum and maximum age, minimum employment or business vintage, PAN status where available (L-24).
- **L-17.4** The analyst confirms each applicant's profile and whether income is considered; the confirmation is recorded.

**Output.** CAM section 2 (Applicant profiles).

### L-18. Bureau analysis

**Goal.** Summarise each applicant's credit history and surface what credit policy and PD need.

**Depends on.** L-07 `consumer_bureau_report`, FRD v3 `commercial_bureau_report`.

**Requirements**

- **L-18.1** Per applicant: score and report date; number of live and closed accounts; total sanctioned and outstanding by type (home, LAP, auto, personal, business, card, gold, other); worst DPD in 3, 6, 12 and 24 months; accounts with status written-off, settled, suit filed, wilful default or restructured; enquiries in 30 days, 3 months and 6 months, by type; oldest account age.
- **L-18.2** Flags from configuration (provisional): score below threshold; any DPD above 30 in 12 months; any written-off or settled account in 36 months; more than a configured number of unsecured enquiries in 3 months; a live loan against property with a lender not named in the BT.
- **L-18.3** Every live account becomes a candidate obligation for L-21.
- **L-18.4** The DPD string is shown as a 24-month strip per account, so the analyst sees the pattern, not only the worst value.

**Screen mock: Bureau summary**

```text
┌ Bureau · Meera Joshi · score 762 · 18 Nov 2026 ─────────────────────────────────────────────┐
│ Live 4 · closed 7 · oldest 11 y · enquiries 3 m: 2 (1 PL, 1 card)                           │
│ Lender        Type   Sanctioned   Outstanding   EMI       DPD 24 m                Status     │
│ HDFC Bank     LAP    50.0 L       38.6 L        45,000    000000000000000000000000 BT        │
│ Bajaj Fin.    Auto   9.5 L        4.1 L         18,400    000000000000000030000000 Running   │
│ ICICI Bank    Card   3.0 L lim    0.6 L         -         000000000000000000000000 Running   │
│ Axis Bank     PL     5.0 L        0.0           -         000000000000000000000000 Closed    │
│ ⚠ DPD 30 in Jun 2025 on Bajaj Finance auto loan                         → PD question 4    │
└──────────────────────────────────────────────────────────────────────────────────────────────┘
```

**Output.** CAM section 4 (Bureau summary); PD questions; norm inputs (L-25).

### L-19. Banking analysis for LAP

**Goal.** Read the conduct of every account and produce the inputs the income programs need.

**Depends on.** FRD v3 bank-statement analysis (`engine/bank_txns.py`, `engine/txn_intel`), L-07.

**Requirements**

- **L-19.1** Everything FRD v3 computes per account applies: monthly credits and debits, transaction categories, bounces and returns, cash share, round-tripping, related-party flows, EMI detection.
- **L-19.2** LAP additions per account:
  - **Salary credits:** recurring credits from the employer named on the slips; amount per month against net pay on the slip; month of change.
  - **Rent credits:** recurring credits matching the rent agreement's tenant or amount.
  - **Average bank balance (ABB):** balance on configured days of each month (for example 5th, 15th, 25th), averaged over the configured months.
  - **Credit summation:** total credits less inward returns, loan disbursals, transfers between the applicants' own accounts, refunds and reversals, by month.
  - **EMI and obligation debits:** each recurring debit to a lender, with lender, amount and first and last month seen.
  - **Inward and outward cheque or ECS returns** in the last 6 and 12 months, with the reason where stated.
- **L-19.3** Transfers between accounts of applicants on the case are excluded from credit summation and shown as internal.
- **L-19.4** The analyst can reclassify a transaction with a reason (maker-checker, FRD v3); every derived figure updates.

**Output.** CAM section 5 (Banking); inputs to L-20 and L-21.

### L-20. Income assessment by program

**Goal.** Compute each applicant's eligible monthly income under every program their documents support, show the working, and let the analyst choose the program applied.

**Depends on.** L-07, L-17, L-19; FRD v3 spread for financial statements.

**Requirements**

- **L-20.1** Programs and calculations, each defined in `config/lap_income_programs.yaml` (C.1):

  | Program | Applies to | Inputs | Calculation (provisional) |
  |---|---|---|---|
  | Normal income, salaried | Salaried | Salary slips, Form 16, salary credits | Monthly gross fixed pay less statutory deductions (PF, professional tax, TDS); variable pay at configured % of its 12-month average; reimbursements and one-time payments excluded. Cross-checked with Form 16 annual gross and with salary credits. |
  | Normal income, self-employed | SEP, SENP, non-individual | ITR with computation (2 or 3 AYs), financials | Profit after tax plus depreciation, plus partner remuneration and interest for a firm where the applicant is the partner, plus interest on term loans being taken over; per year; then latest year or average of years per configured rule (for example latest if growth is within a band, else average). Divided by 12. |
  | Banking surrogate | SENP, SEP | 12 months of the main business account(s) | EMI capacity = ABB divided by a configured multiple; or eligible income = credit summation times a configured margin. Program variant is configuration. |
  | GST surrogate (R2) | SENP with GST | GSTR-3B for 12 months, GSTR-1 | Turnover from GSTR-3B times a configured industry margin, by NIC or declared industry. Cross-checked against bank credits. |
  | Rental income (R1, other income) | Any applicant with rented property | Rent agreement, rent credits, ITR house property income | Lower of agreement rent and credited rent, times a configured haircut (for example 50% to 70%); only for agreements with a configured minimum residual term. |
  | Agricultural income (R1, other income) | Applicants with agricultural land | Land record (7/12 or equivalent), income proof (crop certificate, mandi receipts, sale bills), ITR exempt-income schedule, bank credits | Lower of documented income and income in the ITR exempt schedule, times a configured haircut, annualised over the configured seasons; capped at a configured % of total eligible income. |
  | Commission income (R1, other income) | Insurance and other agents | Commission certificate, commission slips, Form 16A or 26AS, bank credits | Average monthly commission over the configured months, net of TDS reversals and clawbacks, times a configured haircut; cross-checked with Form 16A and bank credits. |
  | Gross profit or gross receipts (R2) | SEP, traders | ITR, financials | Gross receipts or gross profit times a configured factor. |
  | Low LTV (R2) | SENP with thin documentation | Banking, business proof | Income from banking or declared, with eligibility then constrained by a lower LTV grid. |

- **L-20.1a** Other income (rental, agricultural, commission) is added to an applicant's main program income, never chosen as a program on its own unless configuration allows it. Each other-income line is selected or excluded by the analyst with a reason.
- **L-20.2** Every input figure links to its document and page. Every haircut and factor shows its configuration key and value.
- **L-20.3** For each applicant, every program whose inputs are on file is computed. Programs whose inputs are incomplete show what is missing.
- **L-20.4** The analyst selects one program per applicant (or "income not considered"), with a reason. The selection re-derives the checklist (L-06.7) and feeds eligibility.
- **L-20.5** Combined eligible income is the sum over applicants of each one's eligible income under the selected program. The same income is never counted twice: rent credited to a joint account is attributed to one applicant; salary of an applicant who is also a partner is not added to the firm's profit.
- **L-20.6** Income-consistency checks raise findings (L-24): ITR income against bank credits; salary slip net against salary credit; Form 16 gross against 12 months of slips; GST turnover against ITR turnover.
- **L-20.7** A program the analyst selects that is not the one with the highest income is allowed; the CAM shows all computed programs so the approver sees the choice.

**Screen mock: Income by program**

```text
┌ Income and Eligibility · Income ─────────────────────────────────────────────────────────────────┐
│ Meera Joshi · SENP · proprietor, printing                                                         │
│   Program                       Monthly eligible   Basis                              Selected    │
│   Normal income (ITR)           1,03,333           avg AY24-25, AY25-26: PAT 11.4 L   (•)         │
│                                                    + dep. 1.0 L = 12.4 L / 12   → p.3, p.7        │
│   Banking surrogate (ABB)       EMI cap 88,000     ABB 1,10,000 / 1.25         → stmt 1           │
│   GST surrogate                 Not available      GSTR-3B for 4 of 12 months on file             │
│   Reason: ITRs filed on time; ITR turnover within 12% of bank credits net of internal transfers. │
│                                                                                                   │
│ Anil Joshi · salaried · Kestrel Systems Pvt Ltd                                                   │
│   Normal income (salary)        1,00,000           gross 1,20,000 less PF 7,200,      (•)         │
│                                                    PT 200, TDS 12,600   → slips Aug to Oct        │
│   Check: net pay 1,00,000 vs salary credit 1,00,000 in Aug, Sep, Oct ✓                            │
│                                                                                                   │
│ Combined eligible monthly income                    2,03,333                                      │
└───────────────────────────────────────────────────────────────────────────────────────────────────┘
```

**Output.** CAM section 6 (Income assessment); workbook sheet "Income".

### L-21. Obligations and FOIR

**Goal.** Establish every repayment the applicants carry, which continue after disbursal, and the resulting FOIR.

**Depends on.** L-18, L-19, L-07 (SOA, foreclosure letter).

**Requirements**

- **L-21.1** Obligations are reconciled across three sources: bureau accounts (L-18.3), EMI debits in banking (L-19.2), and the declaration or application form. Each obligation shows which sources have it. One seen in only one source is a finding (L-24).
- **L-21.2** Status per obligation, set by rule and confirmed by the analyst: continuing; closing before disbursal (with evidence: foreclosure letter or closure in bureau); taken over by this loan (BT); closed.
- **L-21.3** Revolving credit: credit cards at a configured % of outstanding or limit; overdrafts at a configured % of limit; gold loans by configuration.
- **L-21.4** Obligations of guarantors are shown but not included in FOIR unless configuration says so.
- **L-21.5** FOIR = (continuing obligations + proposed EMI) / combined eligible income. The FOIR cap is read from a grid by income band and profile (`config/lap_grids.yaml`).
- **L-21.6** Total exposure is computed per applicant and for the case:
  - existing exposure with RBL (from the reference inputs of L-02.6 or the LOS file), by facility;
  - exposure with other lenders (bureau, sanction letters and SOAs), by lender and type;
  - for a non-individual applicant, group exposure of its related entities where their bureau or sanction letters are on file;
  - proposed exposure (this loan), less exposure taken over or closing before disbursal.

  Each figure shows sanctioned and outstanding amounts with sources. Total exposure feeds the approval matrix (where RBL bands by exposure rather than by loan amount) and CAM section 7.
- **L-21.7** Repayment conduct per obligation: months of repayment seen, bounces of its EMI debit (L-19.2), bureau DPD for the account, and any restructuring.

**Worked example**

| Obligation | Applicant | Sources | EMI | Status | In FOIR |
|---|---|---|---|---|---|
| HDFC Bank LAP | Meera, Anil | Bureau, bank, declaration, SOA, foreclosure letter | 45,000 | Taken over (BT) | No |
| Bajaj Finance auto | Meera | Bureau, bank | 18,400 | Continuing | 18,400 |
| ICICI card, outstanding ₹ 60,000 | Meera | Bureau | 5% of outstanding | Continuing | 3,000 |
| **Continuing obligations** | | | | | **21,400** |

| Exposure | Sanctioned | Outstanding |
|---|---|---|
| RBL Bank, existing | Nil | Nil |
| Other lenders, continuing (Bajaj Finance auto; ICICI card limit) | ₹ 12.5 L | ₹ 4.7 L |
| Other lenders, taken over (HDFC Bank LAP) | ₹ 50.0 L | ₹ 38.6 L (payoff ₹ 38.9 L) |
| Proposed (this loan) | ₹ 76.8 L | ₹ 76.8 L |
| **Total exposure after disbursal** | **₹ 89.3 L** | **₹ 81.5 L** |

**Output.** CAM section 7 (Obligations and FOIR); workbook sheet "Obligations".

### L-22. Property and collateral

**Goal.** Establish that the property is one identified asset, owned by the applicants, free of undisclosed charges, and valued consistently; and compute its LTV.

**Depends on.** L-04, L-07; R2 vendor reports via L-15.

#### L-22.1 Property identity (R1)

- Every property document is linked to a property record. Linking uses normalised address (house or flat number, building, street, locality, city, PIN), survey, CTS or plot number, and owner names.
- For each attribute, the value from each document is shown side by side:

  | Attribute | Sale deed | Tax receipt | OC | Plan | Valuation 1 | Valuation 2 | Status |
  |---|---|---|---|---|---|---|---|
  | Flat and building | 402, Wing C, Shanti Heights | 402-C, Shanti Heights | Wing C | Wing C | 402, C | 402, C | Consistent |
  | CTS number | 1123/4 | 1123/4 | 1123 | 1123/4 | 1123/4 | 1123/4 | OC partial |
  | Carpet area (sq ft) | 980 | n/a | n/a | 1,010 | 975 | 990 | Within 3% |
  | Owners | Meera, Anil | Meera Joshi | n/a | n/a | Meera, Anil | Meera, Anil | Tax receipt one owner |

- A difference beyond tolerance (`config/tolerances.yaml`, for example area 5%) is a finding.

#### L-22.2 Ownership and title chain

- R1: the current owners and their shares are read from the title document and matched to applicants (L-03.4).
- R2: the title chain is built from chain deeds, the EC and the title search report. Each transfer becomes a title event (§6) linked to its page. The chain is shown as a timeline, oldest first, and checked for: gaps in years against the configured search period (for example 13 or 30 years), a transferee who is not the next transferor, unregistered instruments, mortgage entries without a release, and owners in the chain who are minors or deceased without succession documents.

```mermaid
flowchart LR
  T1["1994 · Allotment<br/>Builder to R. Kale<br/>Reg. 2201/1994"] --> T2["2009 · Sale<br/>R. Kale to S. Patil<br/>Reg. 5532/2009"]
  T2 --> T3["2016 · Sale<br/>S. Patil to Meera and Anil Joshi<br/>Reg. 8841/2016"]
  T3 --> M1["2016 · Mortgage<br/>HDFC Bank<br/>EC entry 2016"]
  M1 -.->|"to be released on BT"| R["Release on takeover"]
```

- The title search report's opinion (clear, clear with conditions, not clear) and its conditions are read and shown beside the chain built from the documents. A difference between the two is a finding for the analyst, not a conclusion.

#### L-22.3 Encumbrances (R2)

- Charges from the EC, the CERSAI search and the title search report are listed. Each is matched to an obligation (L-21) or to the BT lender. An unmatched charge is a blocking finding.
- The property's identity (normalised address and survey number) is checked against other cases in the store for a second open or sanctioned case on the same property.

#### L-22.4 Valuation reconciliation (R2)

- Each valuation report's market value, distress value, land rate, areas, age, residual life and remarks are read.
- Number of reports required by amount or value band (configuration).
- Variance between valuers on market value, area and land rate against tolerance; above tolerance is a finding and a query to the technical team.
- The value used for LTV is the lower of the valuations, or as configured.
- Valuer remarks on deviations (unauthorised construction, plan deviations, demolition risk, negative area) are findings.

#### L-22.5 LTV

- LTV = proposed loan / value used. The LTV cap is read from a grid by property type, occupancy and program (`config/lap_grids.yaml`). Before valuation reports arrive, the declared value is used and the result is labelled "on declared value".

**Screen mock: Property tab**

```text
┌ Property 1 · Residential flat · self-occupied · 402 C, Shanti Heights, Pune 411038 ───────────────┐
│ Owners        Meera Joshi 50% · Anil Joshi 50%   (sale deed 8841/2016, p.2)      both applicants ✓ │
│ Identity      6 documents linked · 1 finding: tax receipt names one owner         → finding XL-14 │
│ Title chain   3 transfers from 1994 · no gap · opinion: clear subject to release by HDFC Bank     │
│ Encumbrances  HDFC Bank mortgage 2016 (EC, CERSAI) · matched to BT obligation ✓                    │
│ Valuation     V1 ₹ 1.34 Cr (14 Nov) · V2 ₹ 1.28 Cr (16 Nov) · variance 4.6% (tolerance 10%) ✓     │
│               Value used ₹ 1.28 Cr (lower) · distress ₹ 1.02 Cr · residual life 38 y              │
│ LTV           Cap 60% (residential, self-occupied, normal income) · max loan ₹ 76.8 L              │
└────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

**Output.** CAM sections 8 and 9 (Property and legal; Valuation and LTV); workbook sheet "Property".

### L-23. Eligibility computation

**Goal.** Compute the loan each constraint allows, show which one binds, and let the analyst test alternatives.

**Depends on.** L-20, L-21, L-22, L-17.

**Requirements**

- **L-23.1** Constraints, each from configuration:

  | Constraint | Limit computed as |
  |---|---|
  | Requested | Amount requested (BT plus top-up) |
  | FOIR | (FOIR cap × combined eligible income − continuing obligations) converted to a loan at the configured ROI and tenor |
  | LTV | LTV cap × value used, summed over properties |
  | Loan to income | Configured multiple × annual combined eligible income |
  | Tenor by age | Tenor capped so that the oldest income-considered applicant's age at maturity is within the limit for their profile; FOIR limit recomputed at that tenor |
  | Program cap | Configured maximum for the program (for example banking surrogate cap) |
  | Product cap | Product minimum and maximum |
  | BT rule | BT component not above the payoff amount on the foreclosure letter; top-up limited by configured % of BT or of value |

- **L-23.2** Eligible loan = the lowest of the limits. The binding constraint and the shortfall or headroom against the request are shown.
- **L-23.3** EMI is computed with the standard reducing-balance formula at the configured ROI for computation (not a pricing decision). The ROI and its source are shown.
- **L-23.4** **What-if:** the analyst can change tenor, ROI for computation, program per applicant, inclusion of an applicant's income, closure of an obligation, or the loan amount, and see every limit recomputed. A what-if is not saved into the CAM unless the analyst applies it with a reason; then it becomes the eligibility run of record.
- **L-23.5** Each eligibility run is stored (§6) with its inputs and configuration version.

**Worked example**

| Constraint | Working | Limit |
|---|---|---|
| Requested | BT 40.0 L + top-up 45.0 L | ₹ 85.0 L |
| FOIR | Cap 65% (income above ₹ 1.5 L per month) × 2,03,333 = 1,32,167; less obligations 21,400 = EMI capacity 1,10,767; at 10.5% for 180 months (EMI ₹ 1,105 per lakh) | ₹ 100.2 L |
| LTV | 60% × ₹ 1.28 Cr | **₹ 76.8 L (binding)** |
| Loan to income | 5 × 24.4 L annual | ₹ 122.0 L |
| Tenor by age | Oldest income applicant Anil, 64 at maturity; limit 65 (salaried) | 180 months allowed |
| BT rule | BT within payoff ₹ 38.9 L; top-up within 100% of BT | BT ₹ 38.9 L |
| **Eligible** | | **₹ 76.8 L** (BT 38.9 L + top-up 37.9 L) · shortfall ₹ 8.2 L |
| Proposed EMI and FOIR | 76.8 × 1,105 = 84,864; (84,864 + 21,400) / 2,03,333 | FOIR 52.3% |

**Output.** CAM section 10 (Eligibility summary); workbook sheet "Eligibility".

### L-24. Cross-verification for LAP

**Goal.** Test that the documents agree with each other on identity, income, obligations and property.

**Depends on.** FRD v3 F-18, F-19 engine and decisions; L-17 to L-22.

**Requirements**

- **L-24.1** LAP rules, added to `config/crosschecks.yaml` (provisional ids):

  | Id | Area | Rule |
  |---|---|---|
  | XL-01 | Identity | Name across PAN, Aadhaar, bureau, ITR, bank, deed: within name tolerance |
  | XL-02 | Identity | DOB across PAN, Aadhaar, bureau, passport: equal |
  | XL-03 | Identity | Residence address across KYC, utility bill, bank, bureau, FI: same locality and PIN |
  | XL-04 | Income | Salary slip net pay against salary credit, per month: within tolerance |
  | XL-05 | Income | Form 16 annual gross against 12 months of slips: within tolerance |
  | XL-06 | Income | Employer name across slip, Form 16, bank credit narration, bureau: match |
  | XL-07 | Income | ITR business turnover against bank credit summation: within tolerance |
  | XL-08 | Income | GST turnover against ITR turnover and bank credits (FRD v3 turnover rules, applied per applicant) |
  | XL-09 | Income | Rent agreement rent against rent credits and ITR house property income |
  | XL-10 | Obligations | Every bureau live loan seen in bank EMI debits or explained, and the reverse |
  | XL-11 | Obligations | Declared obligations against bureau |
  | XL-12 | Obligations | BT outstanding: SOA, foreclosure letter, bureau: within tolerance |
  | XL-13 | Property | Owners on title document are applicants (L-03.4) |
  | XL-14 | Property | Owner names across deed, tax receipt, society share certificate, valuation |
  | XL-15 | Property | Property identity attributes across documents (L-22.1) |
  | XL-16 | Property | Charges on EC, CERSAI, title report against obligations and BT lender (R2) |
  | XL-17 | Property | Valuation variance (R2) |
  | XL-18 | Property | Same property on another case in the store |
  | XL-19 | Verification | FI address and occupation against declared and documents |
  | XL-20 | Identity | PAN of each applicant on the form against every document of theirs that prints a PAN: equal |
  | XL-21 | Identity | Aadhaar last four digits of each applicant on the form against their identity documents: equal |
  | XL-22 | Identity | Every identity document on file names someone on the application (L-03.8) |
  | XL-23 | Income | Declared annual income against the latest income tax return: within tolerance |
  | XL-24 | Accounts | Every bank statement is in the name of an applicant (L-11.2) |

- **L-24.2** Each finding shows both sides with evidence, the tolerance, the outcome, and the decision (accept, dismiss, escalate) as in FRD v3.
- **L-24.3** Findings that need the customer feed the query list (L-13) and PD (L-26).

**Output.** CAM section 11 (Cross-verification results).

### L-25. Norms, deviations and approving authority

**Goal.** Test the case against RBL's LAP policy norms and route deviations to the right authority.

**Depends on.** FRD v3 F-20, F-21 engine; L-17 to L-24.

**Requirements**

- **L-25.1** LAP norms in `config/policy.yaml` under `product: lap` (provisional):

  | Id | Norm | Expression (inputs) | Kind |
  |---|---|---|---|
  | LN-01 | Minimum age at application | age_at_application | min, per profile |
  | LN-02 | Maximum age at maturity | age_at_maturity | max, per profile |
  | LN-03 | Minimum bureau score | bureau_score, per income applicant | min |
  | LN-04 | DPD in 12 months | max_dpd_12m | max |
  | LN-05 | Written-off or settled in 36 months | count | max 0 |
  | LN-06 | Unsecured enquiries in 3 months | count | max |
  | LN-07 | FOIR | foir | max, by income band |
  | LN-08 | LTV | ltv | max, by property type and occupancy |
  | LN-09 | Loan to income | loan / annual income | max |
  | LN-10 | Employment or business vintage | years | min, per profile |
  | LN-11 | Residual life of property | years beyond maturity | min |
  | LN-12 | Property type and location | in approved list and negative areas list | rule |
  | LN-13 | Title opinion | clear, or clear with conditions | rule (R2) |
  | LN-14 | Valuation count and variance | by band | rule (R2) |
  | LN-15 | Minimum and maximum loan | amount | range |
  | LN-16 | Top-up as % of BT or value | % | max |
  | LN-17 | End use | not on restricted list | rule |

- **L-25.2** Each norm shows norm, actual, source, result (met, deviation, cannot evaluate), as F-20. An input not on file is "cannot evaluate", never met.
- **L-25.3** Deviations are categorised (eligibility, income, property, legal, documentation) and routed by the approval matrix (`lap` product) to the approving authority, as F-21. The authority advises; it does not route the case.
- **L-25.4** Deferrals and waivers approved in L-09 appear here as documentation deviations with their approver.

**Output.** CAM section 12 (Policy compliance and deviations).

### L-26. Personal discussion

**Goal.** Prepare the PD from the findings, record it, and use the answers.

**Depends on.** FRD v3 F-24; L-17 to L-25.

**Requirements**

- **L-26.1** PD questions are generated from open findings, deviations, "cannot evaluate" norms and configured LAP question families, each linked to its source:

  | Family | Example |
  |---|---|
  | Income source and stability | "ITR income for AY 2025-26 is ₹ 14.4 lakh against bank credits of ₹ 1.62 crore. What share of receipts is from the three largest customers, and how stable are they?" |
  | Cash component | "28% of credits in the HDFC account are cash deposits. What part of the business is cash, and how is it recorded?" |
  | Obligations | "The Bajaj Finance auto loan shows 30 days past due in June 2025. What caused the delay?" |
  | Property and occupancy | "The tax receipt is in Meera Joshi's name only. Has the society record been updated for joint ownership?" |
  | Co-applicant roles | "Does Anil Joshi have any role or income from the printing business?" |
  | End use | "How will the top-up of ₹ 37.9 lakh be used in the business, and over what period?" |
  | Title | "The title report mentions a release from HDFC Bank. Has the payoff been confirmed?" |

- **L-26.2** The analyst records the PD: date, mode (in person, video, phone), place, who attended, and answers per question, typed or uploaded as a note. Free observations can be added (premises, stock, staff, family).
- **L-26.3** R2: answers are read back against the findings they address. The analyst confirms whether each finding is resolved, still open, or worsened. Nothing changes without that confirmation.

**Output.** PD question note (L-31); CAM section 13 (PD observations).

### L-27. Risks and mitigants

**Goal.** Draft a short, evidence-based risk section for the analyst to edit.

**Depends on.** L-17 to L-26.

**Requirements**

- **L-27.1** Draft risks are taken only from: deviations, escalated or accepted findings, negative or refer verification outcomes, bureau flags, and integrity flags. Each risk cites its source.
- **L-27.2** Draft mitigants are taken only from case facts: LTV headroom, FOIR headroom, vintage, residence stability, repayment track, co-applicant income, property marketability remarks from valuers. Each cites its source.
- **L-27.3** The model may phrase risks and mitigants; it may not introduce a figure, fact or entity not present in the cited sources (FRD v3 CAM rewrite safeguard). A draft that does is rejected and the unphrased list is shown.

**Output.** CAM section 14 (Risks and mitigants).

### L-28. CAM drafting, review and sign-off

**Goal.** Take the CAM from draft to a version signed off for the approving authority, with every change recorded.

**Depends on.** FRD v3 F-23; L-17 to L-27.

```mermaid
stateDiagram-v2
  [*] --> Draft: analyst generates
  Draft --> Draft: section edited or regenerated
  Draft --> InReview: analyst submits to Credit Manager
  InReview --> Draft: returned with comments
  InReview --> SignedOff: Credit Manager signs off
  SignedOff --> Superseded: new version after a late document
  SignedOff --> [*]: exported for approving authority
```

**Requirements**

- **L-28.1** The CAM is generated from the current inputs. Each section shows its inputs' status; a section whose inputs are incomplete says what it is waiting for.
- **L-28.2** The analyst edits any section in place. Edits keep their citations where the cited text is unchanged; new text without a citation is marked "analyst text".
- **L-28.3** Regenerating a section shows the difference against the current text and requires confirmation; analyst text is never overwritten without confirmation.
- **L-28.4** Recommendation, terms and conditions, and deviations recommended are written by the analyst. CreditIQ pre-fills only the list of deviations (L-25) and proposed conditions (L-32) for the analyst to accept or edit; it writes no recommendation.
- **L-28.5** Comments: the Credit Manager comments per section; the analyst resolves each comment.
- **L-28.6** Sign-off freezes the CAM version with its configuration version, eligibility run, and the documents and decisions it used. Later changes create a new version; the signed-off version stays readable.
- **L-28.7** Reviewer time: time spent by each user in the CAM and in each credit tab is recorded (scope §5, reviewer time against the manual baseline).

---

## Stage 7: Outputs

```mermaid
flowchart LR
  subgraph SRC["Case of record"]
    D["Documents and evidence"]
    DEC["Decisions and overrides"]
    ER["Eligibility run"]
    CFG["Configuration version"]
  end
  SRC --> CAM["LAP CAM<br/>Word, PDF, on screen (L-29)"]
  SRC --> WB["Financial spread and eligibility<br/>workbook, Excel (L-30)"]
  SRC --> PDN["PD question note (L-31)"]
  SRC --> CON["Conditions and PDD list (L-32)"]
  SRC --> QL["Query list and request rounds (L-13, L-08)"]
  SRC --> RM["Reuse matrix (L-33)"]
  CAM --> AA["Approving authority<br/>(outside CreditIQ)"]
  WB --> AA
  CON --> LOS["LOS sanction letter<br/>(outside CreditIQ)"]
```

### L-29. LAP CAM

**Goal.** One consolidated, editable CAM in RBL's LAP format, every statement and figure source-linked, recommendation left to credit.

**Depends on.** L-17 to L-28; FRD v3 F-23 framework (`config/cam.yaml`, `engine/cam.py`).

**Requirements**

- **L-29.1** The LAP template is a separate template in `config/cam.yaml` keyed by product. Until RBL's LAP CAM format arrives, the layout below is used and marked as the interim layout on its face (as FRD v3 does for BBG). When RBL's format arrives, sections map to it without code change; a section RBL does not use is dropped, and a section RBL adds is configured with an existing or new `kind`.
- **L-29.2** Every figure carries a citation to its document and page, or to the eligibility run, or to a recorded decision. Every derived figure shows its formula on hover and in the Excel workbook.
- **L-29.3** Exports: Word (editable), PDF, and the workbook (L-30). The on-screen CAM, the Word file and the PDF have the same content and version number.
- **L-29.4** Header on every page: bank, product, case ID, application ID, applicant, version, configuration version, "Drafted from data on file as of", status (draft, in review, signed off).

**Section structure (interim layout)**

| # | Section | Content | Drafted from |
|---|---|---|---|
| 1 | Proposal at a glance | Product, case type, amount (BT and top-up), tenor, ROI for computation, EMI, end use, branch, RM, sourcing; eligible amount and binding constraint; FOIR and LTV against caps; deviations count; recommendation (blank) | L-01, L-23, L-25 |
| 2 | Applicant profiles | Per applicant: role, profile, age at application and maturity, relationship, residence and stability, occupation, employer or business, vintage, KYC status, income considered | L-17 |
| 3 | Business or employment details | SENP and SEP: activity, premises, vintage, registrations (GST, Udyam, Shop Act), key customers and suppliers as stated; salaried: employer, designation, tenure, employer category | L-17, L-26 |
| 4 | Bureau summary | Per applicant: score, live and closed accounts, worst DPD by window, enquiries, adverse flags with explanations | L-18 |
| 5 | Banking | Per account: period, average monthly credits and debits, ABB, bounces, cash share, EMI debits, salary and rent credits, observations | L-19 |
| 6 | Financial performance and income assessment | For self-employed and non-individual applicants: spread summary by year (revenue, PAT, depreciation, net worth, borrowings) and key ratios with comment (L-30); per applicant: every program computed, the selected program and reason, other income included or excluded, eligible monthly income with working; combined eligible income; income-consistency results | L-20, L-30 |
| 7 | Obligations, exposure and FOIR | Obligation table with sources, status and repayment conduct; total exposure (RBL, other lenders, proposed, taken over); continuing obligations; proposed EMI; FOIR against cap | L-21 |
| 8 | Property and legal | Property identity, owners and shares, approvals (plan, OC or CC), title chain summary, legal opinion and conditions, encumbrances and their treatment | L-22.1 to L-22.3 |
| 9 | Valuation and LTV | Valuers, dates, market and distress values, variance, value used, residual life, valuer remarks; LTV against cap | L-22.4, L-22.5 |
| 10 | Eligibility summary | Each constraint's limit, binding constraint, eligible amount, shortfall or headroom; what-if applied (if any) with reason | L-23 |
| 11 | Cross-verification results | Findings by area with decisions and evidence | L-24 |
| 12 | Policy compliance and deviations | Norm table (norm, actual, result); deviations by category with approving authority; deferrals and waivers | L-25, L-09 |
| 13 | Verification and PD observations | FI, RCU, legal and technical outcomes; PD date, attendees, key answers, findings resolved by PD | L-15, L-26 |
| 14 | Risks and mitigants | Analyst-edited list, each with its source | L-27 |
| 15 | Documentation status | Checklist by stage: satisfied, deferred (with approver and due stage), waived, open | L-11, L-09 |
| 16 | Proposed conditions | Pre-disbursal conditions, PDD, covenants (accepted from L-32 by the analyst) | L-32 |
| 17 | Recommendation | Blank prompts: recommendation, terms and conditions, deviations recommended for approval, decision of the approving authority | Analyst |
| | Sign-off | Prepared by, recommended by, approved by: name, designation, date | Users |

**Sample page: sections 1 and 10 as rendered (synthetic figures)**

```text
┌──────────────────────────────────────────────────────────────────────────────────────────────┐
│ RBL Bank · Loan Against Property · Credit Appraisal Memo                     Interim layout   │
│ LAP-2026-000052 · Application LA0012345 · Meera Joshi and Anil Joshi · v3 · config 2026.11.4 │
│ Drafted from the data on file as of 27 Nov 2026 · Status: In review                          │
├──────────────────────────────────────────────────────────────────────────────────────────────┤
│ 1. PROPOSAL AT A GLANCE                                                                       │
│ Case type      BT + top-up             Requested      ₹ 85.0 L (BT 40.0 L, top-up 45.0 L)     │
│ Tenor          180 months              ROI for calc.  10.5% (configuration)                   │
│ End use        Business expansion      Branch / RM    Pune Camp / R. Deshpande                │
│ Eligible       ₹ 76.8 L  (BT 38.9 L, top-up 37.9 L) · binding: LTV                     [10]   │
│ EMI            ₹ 84,864                FOIR           52.3% (cap 65%)                  [7]    │
│ LTV            60.0% (cap 60%)         Value used     ₹ 1.28 Cr (lower of two)         [9]    │
│ Deviations     1 (documentation: OC deferred to PDD, approved by Credit Manager)      [12]   │
│ Recommendation ______________________________________________ (for credit)                   │
├──────────────────────────────────────────────────────────────────────────────────────────────┤
│ 10. ELIGIBILITY SUMMARY                                                                       │
│ Constraint        Basis                                              Limit                    │
│ Requested         BT 40.0 L + top-up 45.0 L                          ₹ 85.0 L                 │
│ FOIR              65% × 2,03,333 − 21,400 = EMI 1,10,767 at 10.5%    ₹ 100.2 L                │
│ LTV               60% × ₹ 1.28 Cr                                    ₹ 76.8 L  ◄ binding      │
│ Loan to income    5 × ₹ 24.4 L                                       ₹ 122.0 L                │
│ Tenor by age      Anil Joshi 64 at maturity (limit 65)               180 m allowed            │
│ BT rule           Payoff ₹ 38.9 L (HDFC Bank letter, 20 Nov 2026, p.1)  BT ₹ 38.9 L           │
│ Shortfall against request: ₹ 8.2 L                                                            │
│ Sources: eligibility run E-0007; valuation reports doc 31 p.4, doc 32 p.3; ITR doc 12, 13     │
└──────────────────────────────────────────────────────────────────────────────────────────────┘
```

**Sample: section 6 as rendered**

```text
6. INCOME ASSESSMENT
Meera Joshi, SENP (proprietor, printing). Programs computed: normal income ₹ 1,03,333 per month;
banking surrogate EMI capacity ₹ 88,000; GST surrogate not available (4 of 12 months on file).
Selected: normal income. Reason (analyst): ITRs filed on time for both years; ITR turnover within
12% of bank credits net of internal transfers.            [ITR AY25-26 doc 12 p.3; AY24-25 doc 13 p.3]

                     AY 2024-25    AY 2025-26    Average
Profit after tax      10,20,000     12,60,000    11,40,000      [doc 13 p.3; doc 12 p.3]
Depreciation             90,000      1,10,000     1,00,000      [doc 13 p.5; doc 12 p.5]
Eligible annual                                  12,40,000
Eligible monthly                                  1,03,333

Anil Joshi, salaried (Kestrel Systems Pvt Ltd, 7 years). Normal income: gross ₹ 1,20,000 less PF
₹ 7,200, professional tax ₹ 200 and TDS ₹ 12,600 = ₹ 1,00,000 per month. Net pay agrees with
salary credits for August to October 2026.          [slips doc 21 to 23; HDFC ****7710 doc 9 p.2 to 4]

Combined eligible monthly income: ₹ 2,03,333.
```

**Acceptance**
- Every mandatory section is complete or states what it is waiting for. Every figure has a citation. Measured against RBL's historical LAP CAMs: accuracy of key facts and figures, completion of mandatory sections, unsupported statements, and reviewer corrections (scope §5 B).

### L-30. Financial spread and eligibility workbook

**Goal.** An editable Excel workbook in RBL's format with live formulas: the financial spread for every self-employed and non-individual applicant (scope §3B), plus the LAP income and eligibility sheets.

**Depends on.** L-20 to L-23; FRD v3 F-22 (spread in RBL's format) and Excel export (`engine/xlsx.py`).

**Requirements**

- **L-30.1** Sheets (interim layout, replaced by RBL's template when it arrives):

  | Sheet | Content |
  |---|---|
  | Summary | Proposal, eligible amount, binding constraint, FOIR, LTV, deviations |
  | Applicants | One row per applicant: role, profile, ages, bureau score, income considered, program |
  | Spread, per self-employed or non-individual applicant | FRD v3 F-22 spread in RBL's spread template: P&L and balance sheet by year (audited, and provisional for the current year), schedules, every line item source-linked; produced for each SEP, SENP and non-individual applicant whose financials are on file |
  | Ratios, per spread | Growth in revenue and profit, PAT margin, current ratio, TOL/TNW, debt to equity, DSCR (existing and proposed obligations), interest cover, working-capital days, each as a formula over the spread |
  | Income | One block per applicant and program: inputs with source cell comments, haircuts as named cells, eligible income as formulas; the normal-income calculation for self-employed applicants refers to the Spread sheet cells, not to copied values |
  | Banking | Per account and month: credits, debits, ABB on each configured day, bounces, EMI debits, salary and rent credits |
  | Obligations | Obligation table with sources, status and FOIR inclusion |
  | Property | Property attributes by document, valuations, value used, LTV |
  | Eligibility | Each constraint as a formula over the other sheets; binding constraint; EMI formula (`PMT`) |
  | Norms | Norm, threshold, actual, result |
  | Sources | Every cited value: sheet and cell, document, page |

- **L-30.2** Every derived cell is a formula, not a pasted value. Inputs carry a cell comment with document and page. Changing a haircut or ROI cell recomputes the workbook.
- **L-30.3** Grid values (FOIR caps, LTV caps, haircuts) are written as named cells from the configuration version, labelled with the version.
- **L-30.4** The spread follows RBL's spread template when it arrives (FRD v3 C.3), the same template as BBG where RBL uses one template for both. Until then the FRD v3 interim spread is used. The spread is also shown on screen in the Income and Eligibility tab for each applicant with financials, with the same edit-with-reason rules as FRD v3.
- **L-30.5** Salaried-only cases have no Spread or Ratios sheet; the workbook says so on the Summary sheet.

**Acceptance**
- The workbook opens in Excel with no broken formulas; changing an input changes eligibility; every input has a source comment; figures equal the on-screen CAM.
- Measured against RBL's historical spreads for the self-employed test cases: accuracy of financial line items, formulas and ratios (scope §5 B).

### L-31. PD question note

**Goal.** A note the analyst takes into the PD and completes afterwards.

**Depends on.** L-26; FRD v3 F-24.

**Requirements**

- **L-31.1** Grouped by family (L-26.1), each question with why it is asked, the finding or norm it comes from, and the evidence.
- **L-31.2** Space for the answer and the analyst's assessment (satisfactory, not satisfactory, further evidence needed).
- **L-31.3** Exports to Word and PDF. The completed note can be uploaded back and is read as the PD record (L-26.2).

**Acceptance**
- Every question links to a finding, deviation, unevaluated norm or configured family, and to its evidence.
- Relevance and completeness (scope §5 B): the RBL reviewer rates each question relevant or not; at least 80% of the PD points in RBL's historical PD record for the case are covered by a question.

**Sample**

```text
PD QUESTION NOTE · LAP-2026-000052 · prepared 27 Nov 2026
A. Income source and stability
 A1. ITR turnover AY 2025-26 is ₹ 1.48 Cr; bank credits net of internal transfers are ₹ 1.62 Cr.
     What explains the difference of ₹ 14 lakh?
     Why asked: XL-07, within tolerance but material to the program choice.  [doc 12 p.2; doc 8]
     Answer: ____________________________   Assessment: ( ) satisfactory ( ) not ( ) evidence
B. Obligations
 B1. The Bajaj Finance auto loan was 30 days past due in June 2025. What caused the delay?
     Why asked: bureau flag LN-04 input.                                    [doc 4 p.3]
C. Property
 C1. The 2026-27 property tax receipt names Meera Joshi only. Has the society and municipal
     record been updated for joint ownership?
     Why asked: XL-14.                                                      [doc 27 p.1; doc 25 p.2]
D. End use
 D1. How will the top-up of ₹ 37.9 lakh be used, and over what period?
```

### L-32. Conditions and post-disbursal documents

**Goal.** A draft list of conditions for the analyst to accept into the CAM and pass to the sanction letter.

**Depends on.** L-09, L-21, L-22, L-25.

**Requirements**

- **L-32.1** Conditions are proposed from configuration rules, each with its source:
  - deferred checklist items (L-09), with the due stage;
  - BT: closure of the existing loan, release of charge, collection of original title documents from the existing lender (R2: from its document list);
  - obligations marked "closing before disbursal": closure evidence;
  - legal opinion conditions (R2);
  - valuer remarks requiring rectification (R2);
  - insurance of the property, if configured;
  - creation of mortgage and CERSAI registration;
  - end-use certificate, if configured for the end use.
- **L-32.2** Each condition has a category (pre-disbursal, PDD, covenant), due stage, and owner. The analyst accepts, edits or removes each; accepted ones appear in CAM section 16.
- **L-32.3** A PDD list is exported for the operations team with each item's due date (configured days from disbursal).

**Acceptance**
- Every deferred item, BT step and obligation closing before disbursal appears as a proposed condition with its source.
- Compared with the conditions in RBL's historical sanction for the case: the share of RBL's conditions proposed, and the number of proposed conditions the reviewer removes.

**Sample**

```text
Proposed conditions · LAP-2026-000052
Pre-disbursal
 1. Payoff of HDFC Bank LAP ****3310 (₹ 38.9 L) directly to HDFC Bank; release letter.  [L-21, doc 18]
 2. Collection of original title documents listed by HDFC Bank (6 documents).          [doc 19]
 3. Society NOC for mortgage of flat 402-C.                                               [L-11]
PDD
 4. Occupancy certificate for Wing C, within 90 days of disbursal (deferred, CM, 25 Nov). [L-09]
 5. Registration of the charge with CERSAI within 30 days.                                 [policy]
 6. Updated property tax record in joint names.                                            [XL-14]
```

### L-33. Reuse matrix

**Goal.** Answer the scope's reuse outcome: which LAP and BBG documents and checks apply to other retail products.

**Depends on.** L-06, L-07, L-24, L-25; FRD v3 equivalents.

**Requirements**

- **L-33.1** A generated table of every document type, checklist item, cross-check rule and norm, with a column per product (LAP, BBG, and the retail products RBL names, for example home loan, business loan, personal loan) marked used, used with change, or not used.
- **L-33.2** Generated from configuration; the "used with change" note is entered by the Administrator.
- **L-33.3** Exported as Excel and shown under Administration.

**Acceptance**
- Every LAP and BBG document type, checklist item, cross-check rule and norm in the published configuration appears in the matrix with a mark for each product.

### L-34. Evaluation for LAP

**Goal.** Measure LAP on the scope's success parameters.

**Depends on.** FRD v3 F-25 to F-27.

**Requirements**

- **L-34.1** The reference record for a LAP case adds: income per applicant, program, obligations, FOIR, property value used, LTV, eligible amount, deviations, conditions.
- **L-34.2** The comparison shows each beside CreditIQ's value with adjudication by the RBL reviewer (F-25).
- **L-34.3** The scorecard adds LAP critical fields (income figures, obligations, FOIR, LTV, property owners, property identity fields) and reports regional-language documents separately.
- **L-34.4** Reviewer time per case (L-28.7) and turnaround split (L-14.5) are reported against the manual baseline.
- **L-34.5** The LAP test set includes at least one unseen case for the live run (F-27) and the controlled variants of scope §5.1 (missing, incomplete, poor-quality, mislabelled and merged documents), whose results are reported separately from the clean cases.
- **L-34.6** The scorecard reports every measure of scope §5, for LAP cases, each with its definition and the RBL reference it is scored against:

  | Track | Measure | Scored from |
  |---|---|---|
  | A | Document-classification accuracy | Type per document against the reference inventory |
  | A | Critical-field and overall field-extraction accuracy | Field values against the reference, critical fields as defined in L-07.1 and L-34.3 |
  | A | Table-extraction accuracy | Cell-level match of extracted tables (bank transactions, salary slip earnings and deductions, bureau accounts, ITR schedules, EC entries) against reference tables |
  | A | Accuracy of checklist status and missing-document identification | Item status per applicant and property against the reference checklist |
  | A | Accuracy of cross-document mismatch alerts | Findings raised against the reference list of mismatches (precision and recall) |
  | A | Percentage of material fields with valid source references | Fields whose cited page holds the value, checked by sampling |
  | A | Critical documents or fields incorrectly accepted | Count of documents marked satisfied or fields accepted (automatically or without review) that the reference shows as wrong |
  | B | Accuracy of financial line items, formulas, ratios and key facts | Spread, income working, FOIR, LTV and eligibility against RBL's historical working |
  | B | Accuracy and coverage of triangulation findings and policy checks | Findings and norm results against the reference |
  | B | Completion of mandatory CAM sections and source-reference coverage | L-29 acceptance |
  | B | Material errors, unsupported statements, reviewer corrections | Reviewer edits and flags on the CAM (L-28) |
  | B | Relevance and completeness of PD questions | L-31 acceptance |
  | Both | System processing time and RBL reviewer time against the manual baseline | Stage timings (F-02.4), L-14.5, L-28.7 |

- **L-34.7** Results are reported by track, by borrower profile (salaried, SEP, SENP, non-individual), by document language, and for clean cases and controlled variants separately.

---

# Part C: Reference

## C.1 Configuration added or changed

| File | Change |
|---|---|
| `config/app.yaml` | `products` gains `lap`; per-product case ID format; LAP case types; LAP attributes (end use, tenor, BT and top-up amounts); applicant profiles and roles; property types and occupancies; LOS handoff schema reference; LAP `label_keywords` |
| `config/checklist_taxonomy.yaml` | LAP items with `product`, `scope`, `applies_to`, `stage`; LAP sections and weights; four gates |
| `config/document_types.yaml`, `config/ingestion/document_types.json`, `config/ingestion/fields.yaml` | L-07 types and fields |
| `config/document_ages.yaml` | Permitted ages for L-07 types |
| `config/lap_income_programs.yaml` (new) | Programs, inputs, formulas, haircuts, year-selection rules; other-income lines (rental, agricultural, commission) and their caps |
| `config/duplicates.yaml` (new) | Key fields per type that identify the same document re-scanned or re-exported (L-11.6) |
| `config/reference_inputs.yaml` (new) | Reference input types (L-02.6) |
| `config/lap_grids.yaml` (new) | FOIR caps by income band and profile; LTV caps by property type, occupancy and program; loan-to-income multiple; age limits; ROI for computation |
| `config/tolerances.yaml` | Name, DOB, address, salary, area, valuation variance tolerances |
| `config/crosschecks.yaml` | XL-01 to XL-19 |
| `config/policy.yaml` | LN-01 to LN-17 under `product: lap` |
| `config/approval_matrix.yaml` | `lap` bands and deviation authorities; deferral and waiver delegation (L-09.3) |
| `config/verification.yaml` (new) | Verification task rules, RCU sampling rules, valuer count by band |
| `config/conditions.yaml` (new) | Condition rules (L-32) |
| `config/cam.yaml` | LAP template and section kinds |
| `config/holidays.yaml` (new) | Working-day calendar for ageing (L-08.3) |
| `terminology/rbl.yaml` | `lap` labels |
| `contracts/` | Applicant, Property, Ownership, TitleEvent, Valuation, IncomeSource, Obligation, BureauSummary, RequestRound, VerificationTask, EligibilityRun, Condition; `npm run gen:api` |

## C.2 Non-functional requirements

| Area | Requirement |
|---|---|
| Processing time | A LAP case of up to 300 pages processed to completeness within 15 minutes on the PoC environment; a single late document within 2 minutes |
| Eligibility | Recomputation and what-if within 2 seconds |
| Languages | R1: English and Hindi; R2: Marathi, Gujarati, Tamil, Kannada, Telugu. Accuracy reported per language |
| Determinism | Same documents and configuration give the same outputs (FRD v3 §3.6) |
| Audit | Every decision, override, program selection, what-if applied, deferral, waiver, condition and sign-off in the append-only audit trail with user and time |
| Masking | Aadhaar shown and stored masked except the last four digits; mobile and email masked on screen |
| Access | Role gating on the server; RM sees only cases of their branch or assigned to them |
| Data | FRD v3 §3.10 applies: agreed environment, no training, deletion with a record |
| Deployment visibility | Any model, OCR language pack or service added for LAP (regional-language OCR, table extraction, image comparison for duplicates) runs in the disclosed environment and is added to the architecture and data-flow disclosure (scope §6): hosting, region, processing location, external APIs and sub-processors. No LAP feature calls an external service not in that disclosure |

## C.3 Inputs required from RBL

| Input | Needed for | Needed by |
|---|---|---|
| LAP checklist by program, profile, property type and stage | L-06, L-11 | Before R1 scoring |
| LAP credit policy: programs, haircuts, FOIR and LTV grids, age, vintage, bureau, tenor, loan limits | L-20, L-21, L-23, L-25 | Before R1 scoring |
| Deferral and waiver delegation | L-09 | R1 |
| LAP CAM format and workbook format | L-29, L-30 | R1 |
| 4 to 6 masked historical LAP cases with documents, CAM, eligibility working and credit queries (salaried, SENP, BT at minimum) | L-34 | R1 |
| Samples of FI, RCU, legal and valuation reports from empanelled vendors | L-15, L-22 | R2 |
| Approved property types, negative areas list, restricted end uses | LN-12, LN-17 | R1 |
| LOS handoff fields, if a file can be provided | L-02 | R1 (optional) |

## C.4 Releases

| Release | Features | Outcome |
|---|---|---|
| R1 (PoC-limited) | L-01 to L-21 (all R1 document types of L-07, including every §2.2 category); L-22.1, L-22.2 (ownership), L-22.5 on declared or available value; L-23 to L-25; L-26.1, L-26.2; L-27 to L-34 | A LAP case from inbound request to signed-off CAM for normal income and banking surrogate with rental, agricultural and commission income, residential and commercial property, ownership-level property checks, financial spread for self-employed applicants |
| R2 | L-07 R2 types; L-15.5 full report reading; L-20 R2 programs; L-22.2 title chain, L-22.3, L-22.4; LN-13, LN-14; L-26.3; R2 languages | Legal and technical depth, all programs, regional languages |

```mermaid
gantt
  dateFormat  YYYY-MM-DD
  title LAP build (indicative, team of three)
  section R1
  Product, applicants, property, intake (L-01 to L-05)   :a1, 2026-12-01, 10d
  Checklist and document types P1 (L-06, L-07)          :a2, after a1, 12d
  Collection, completeness, case review (L-08 to L-16)  :a3, 2026-12-08, 12d
  Bureau, banking, income, obligations (L-17 to L-21)   :a4, after a2, 10d
  Property R1, eligibility, norms, XV (L-22 to L-25)    :a5, after a4, 8d
  PD, CAM, workbook, conditions, evaluation (L-26 to L-34) :a6, after a5, 10d
  section R2
  Legal and technical, programs, languages              :b1, after a6, 25d
```

## C.5 Traceability to the RBL scope

| RBL scope | Requirement |
|---|---|
| §1 LAP product coverage | L-01 |
| §1.2 AI prepares, does not decide; evidence; human review; RBL owns rules | Part A §3; L-20.4, L-23.4, L-28.4; FRD v3 §3 |
| §2.1 Case details (application and customer ID, product, case type, amount, branch, RM, stage) | L-01, L-02 |
| §2.1 Customer details (name, constitution, PAN, GSTIN, Udyam, addresses, all parties) | L-03.3, L-03.3a |
| §2.1 Facility and security details (existing and proposed, purpose, repayment, takeover or enhancement, collateral) | L-01.3, L-01.4, L-04, L-21 |
| §2.1 Credit details (bureau, obligations, repayment conduct, sanction letters, total exposure) | L-18, L-21.6, L-21.7, L-07 `existing_loan_sanction_letter` |
| §2.1 RBL rules and templates | C.1, C.3 |
| §2.1 Reference and review inputs (RM summary, historical CAM and spread, prior queries, customer clarifications, reviewer comments) | L-02.6, L-08.8, L-28.5, L-34 |
| §2.2 Application documents | L-07 `lap_application_form`, `consent_form`, `photograph`, `affidavit_declaration` |
| §2.2 KYC and identity, including Form 60, signature proof, OSV, authorised-person documents | L-07, L-11.2 |
| §2.2 Address and residence | L-07 `utility_bill`, `rent_agreement`, `residence_ownership_proof`; L-03.3 |
| §2.2 Business and constitution, including partnership or LLP deed | L-07 |
| §2.2 Financial documents, including registers and TDS certificates | L-07, L-30 |
| §2.2 Banking | L-07.2, L-19 |
| §2.2 Bureau and loan documents | L-07 |
| §2.2 Property and security | L-07, L-22 |
| §2.2 Professional and qualification | L-07 `professional_registration`, `qualification_certificate` |
| §2.2 Other income (rent, agricultural, commission) | L-07, L-20.1, L-20.1a |
| §2.2 Supporting and exception documents | L-07 `affidavit_declaration`, `customer_explanation`, `approval_waiver_document`; L-09 |
| §2.2 LAP checklist rule | L-06 |
| §3A Classify and split | F-08, F-09, L-07.4 |
| §3A Quality, duplicates, completeness, applicability | F-07, L-06.5, L-11, L-11.6, L-12 |
| §3A Document status: available, missing, incomplete, poor quality, duplicate, unrecognised, not applicable | L-11.1, L-11.5 |
| §3A Extraction with evidence and confidence | F-15 to F-17, L-07 |
| §3A Cross-document comparison and consolidated queries | L-24, L-13, L-08 |
| §3A Document set ready for credit review | L-12, L-14 |
| §3B Spread in RBL format with source-linked values, formulas and ratios | L-30 (Spread and Ratios sheets), L-29 section 6 |
| §3B Triangulation of financials, GST, banking, bureau | L-19, L-20.6, L-21, L-24 |
| §3B Policy rules: norm, actual, result, not evaluated | L-25 |
| §3B Consolidated editable CAM; recommendation with credit | L-28, L-29 |
| §3B Case-specific PD questions with evidence | L-26, L-31 |
| §3B Missing documents, open queries, exceptions, review items | L-13, L-16, L-29 sections 12 and 15 |
| §4 Reuse across products | L-33 |
| §5 Success parameters (every measure, both tracks) | L-34.6, L-29, L-30, L-31 acceptance |
| §5.1 Reviewer time, unseen case, controlled variants reported separately, freeze, historical references | L-28.7, L-14.5, L-34.4, L-34.5, L-34.7, FRD v3 §3.3, L-02.6 |
| §6 Data protection, model use, audit trail, human oversight, ownership, integration | C.2; FRD v3 §3 |
| §6 Deployment visibility | C.2 deployment visibility |

### C.5.1 Additions beyond the scope

These features are not asked for in the RBL scope. They support its outcomes (efficiency, control, faster CAM preparation) and keep to its principle that AI prepares and credit decides.

| Feature | What it adds | Scope outcome it supports |
|---|---|---|
| L-05 Indicative eligibility at login | Early view of whether the request is in range, labelled indicative | Less case rework |
| L-08 to L-10 Request rounds, ageing, RM collection view | What was asked, when, and what is still open, per applicant | Faster document review; fewer rounds |
| L-09 Deferral and waiver workflow with delegation | Authority checked before an item moves stage | Control: approvals recorded |
| L-15 Verification initiation and RCU sampling | FI, RCU, legal and technical packs, tracked to their reports | Complete case file for credit |
| L-22.2 Title chain and L-22.3 encumbrances (R2) | Ownership timeline and charges linked to obligations | Security documents analysed with evidence |
| L-23.4 Eligibility what-if | Limits recomputed for alternative structures | Faster CAM preparation |
| L-27 Drafted risks and mitigants | Evidence-only drafts for the analyst to edit | Faster CAM preparation |
| L-32 Conditions and PDD list | Proposed conditions from deferrals, BT steps and findings | Clear list of open items and exceptions |
| Integrity checks on LAP documents (L-07.6) | Template and edit detection on slips, agreements, receipts | Fewer critical documents incorrectly accepted |

## C.6 Decisions required

| # | Decision | Options | Proposed |
|---|---|---|---|
| D-1 | Credit Operations as a separate role | Separate role; permissions given to the Credit Analyst | Separate role, switchable in configuration |
| D-2 | Property stage boundary for the PoC | Ownership only (R1); legal and valuation (R2) | R1 for the first scored run; R2 if RBL provides vendor report samples |
| D-3 | Programs in R1 | Normal income and banking surrogate; add GST surrogate | Normal income and banking surrogate |
| D-4 | Value used for LTV | Lower of valuations; average; per RBL policy | Lower of valuations until RBL policy states otherwise |
| D-5 | Indicative eligibility visible to the RM | Visible; visible to credit only | Visible, labelled indicative |
| D-6 | Same-property check across cases | Within CreditIQ's store only; via LOS | Within the store for the PoC |
