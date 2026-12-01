# LAP document checklist: parameters and the documents they require

A Loan Against Property (LAP) case's document checklist is not fixed. It is built after the case is
created, from what the LAP form recorded. This document lists every parameter that changes the
checklist and the documents each one requires.

Source: the `lap:` section of `config/checklist_taxonomy.yaml` (derived by `engine/lap/checklist.py`;
LAP FRD L-06). The list is provisional until RBL's own LAP checklist is applied (L-06.8).

## 1. The parameters

| # | Parameter (from the LAP form) | What it changes |
|---|---|---|
| 1 | Number of applicants (applicant, co-applicant, guarantor) | Every person gets their own set of applicant documents |
| 2 | Each person's profile (salaried, SEP, SENP, non-individual, non-earning) | Which KYC, income, financial, banking and bureau documents they need |
| 3 | Each person's role | Signature verification and consumer bureau report apply to applicant, co-applicant and guarantor, not to "property owner only" |
| 4 | Other income declared (rental, agricultural, commission) | Adds the proof of that income |
| 5 | GSTIN given (self-employed or business applicant) | Adds GST returns |
| 6 | Case type (fresh, balance transfer, BT top-up) | Balance transfer and BT top-up add documents about the existing loan |
| 7 | Number of properties | Every property gets its own property documents |
| 8 | Property type | A residential flat adds the society NOC and share certificate |
| 9 | Property owner not on the loan | Adds "Owner to join as co-applicant" |
| 10 | Bank stage (login, pre-sanction, pre-disbursal, post-disbursal) | Does not change the list; only login-stage items count towards the review gate |

## 2. Documents for every case

| Document | Required when |
|---|---|
| Loan application form | Always |

## 3. Documents by case type

| Document | Fresh | Balance transfer / BT top-up |
|---|---|---|
| Sanction letter of the existing loan | — | Required |
| Existing loan account statement, last 12 months | — | Required |
| Repayment schedule of the existing loan | — | Required |
| Foreclosure letter | — | Required |
| List of documents held by the existing lender | — | Required |

## 4. Documents by applicant profile (for each applicant, co-applicant and guarantor)

### Profiles

| Profile | Who it means |
|---|---|
| Non-earning | No income of their own (e.g. homemaker, student, retired), usually a co-applicant or guarantor |
| Salaried | Employed, earning a monthly salary |
| Self-employed professional (SEP) | Doctor, CA, lawyer, architect running their own practice |
| Self-employed non-professional (SENP) | Trader, shop owner, manufacturer, small business owner |
| Non-individual | Company, partnership firm, LLP or trust |

### Documents per profile

| Document | Non-earning | Salaried | SEP | SENP | Non-individual |
|---|---|---|---|---|---|
| PAN card or Form 60 | ✓ | ✓ | ✓ | ✓ | — |
| Identity proof | ✓ | ✓ | ✓ | ✓ | — |
| Signature verification ¹ | ✓ | ✓ | ✓ | ✓ | — |
| Address proof | ✓ | ✓ | ✓ | ✓ | — |
| Consumer bureau report ¹ | ✓ | ✓ | ✓ | ✓ | — |
| Entity PAN | — | — | — | — | ✓ |
| Constitution documents | — | — | — | — | ✓ |
| Board resolution or letter of authority | — | — | — | — | ✓ |
| List of directors, partners or shareholders | — | — | — | — | ✓ |
| Commercial bureau report | — | — | — | — | ✓ |
| Business registration | — | — | ✓ | ✓ | — |
| Professional qualification and registration | — | — | ✓ | — | — |
| TDS certificates | — | — | ✓ | — | — |
| Salary slips, latest 3 months | — | ✓ | — | — | — |
| Form 16, latest year | — | ✓ | — | — | — |
| Salary certificate | — | ✓ | — | — | — |
| Salary account statements, last 6 months | — | ✓ | — | — | — |
| ITR with computation, last 2 assessment years | — | — | ✓ | ✓ | ✓ |
| Financial statements, latest year | — | — | ✓ | ✓ | ✓ |
| Financial statements, second-latest year | — | — | ✓ | ✓ | ✓ |
| Provisional financial statements, current year | — | — | ✓ | ✓ | ✓ |
| Business bank statements, last 12 months | — | — | ✓ | ✓ | ✓ |
| GST returns (GSTR-3B), last 12 months ² | — | — | ✓ | ✓ | ✓ |
| **Count** | **5** | **9** | **14** | **12** | **11** |

¹ Only for the roles applicant, co-applicant and guarantor; not for "property owner only".
² Only when a GSTIN is given on the form (otherwise one fewer).

## 5. Documents by other income declared (any profile)

| Other income declared | Documents added |
|---|---|
| Rental | Rent agreement; rent credit statements, last 12 months |
| Agricultural | Agricultural income proof |
| Commission | Commission statements, last 12 months |

## 6. Documents for each property

| Document | Required when |
|---|---|
| Title deed | Every property |
| Chain of title documents | Every property |
| Property tax receipt | Every property |
| Occupancy or completion certificate | Every property |
| Approved building plan | Every property |
| Society NOC and share certificate | Property type is residential flat |
| Owner to join as co-applicant | An owner of the property is not an applicant on the case |

Property types: residential flat, residential independent house, commercial office, commercial shop,
industrial, mixed use, plot.

## 7. Bank stage

Each item carries the stage by which it is needed (LAP FRD L-06, L-12, L-14):

| Stage | Meaning |
|---|---|
| Login | Needed to submit the application for credit review; only these count towards the review gate (85%) |
| Pre-sanction | Needed before the loan is approved |
| Pre-disbursal | Needed after approval, before the money is released |
| Post-disbursal | Collected after disbursal |

An item that does not apply to the case is listed as not applicable, with the reason.

## 8. Worked examples

| Case | Applicant docs | Property docs | Case docs | Total |
|---|---|---|---|---|
| 1 non-earning applicant, 1 independent house, fresh | 5 | 5 | 1 | **11** |
| + salaried co-applicant, property a residential flat | 5 + 9 | 6 | 1 | **21** |
| 1 salaried applicant, 1 house, fresh | 9 | 5 | 1 | **15** |
| 1 SENP applicant with GSTIN, 1 flat, fresh | 12 | 6 | 1 | **19** |
| Any of the above as balance transfer | | | +5 | **+5** |

The first two rows are live in the LAP app as **LAP-2026-000004** (11 documents) and
**LAP-2026-000005** (21 documents).
