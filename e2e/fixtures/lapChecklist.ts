// A loan against property case after creation, as the engine serves it (engine/lap/checklist.py):
// the case, the record of its form, two documents and its checklist grouped by applicant, property
// and case, each requirement with its stage, and the requirements that do not apply with why.
// Every name here is fictional.
import type {
  CaseSummary,
  ChecklistItemState,
  ChecklistTaxonomy,
  LapCaseDetail,
  NotApplicableItem,
  Readiness,
} from "../../src/api/types";
import type { MockApi } from "../support/api";
import { DOCUMENTS, TAXONOMY, detail } from "./data";

export const LAP_CASE = "LAP-2026-000007";
export const LAP_GROUPS = [
  "Nisha Kale · Applicant",
  "Vikram Kale · Co-applicant",
  "Property 1 · Pune 411038",
  "Case documents",
];
const [NISHA, VIKRAM, PROPERTY, CASE] = LAP_GROUPS as [string, string, string, string];

const SUMMARY: CaseSummary = {
  id: LAP_CASE,
  borrower: "Nisha Kale",
  constitution: "unknown",
  facilities: [],
  amount_inr: 8_500_000,
  stage: "Completeness",
  rm: "Arjun Deshpande",
  created_at: "2026-11-30T09:00:00Z",
  open_review_items: 0,
  files_attention: 0,
  files_altered: 0,
  product: "lap",
  case_type: "bt_top_up",
  bank_stage: "login",
};

const LAP_RECORD: LapCaseDetail = {
  case_id: LAP_CASE,
  loan: { case_type: "bt_top_up", loan_amount_inr: 8_500_000 },
  applicants: [
    {
      key: "a1",
      seq: 1,
      name: "Nisha Kale",
      role: "applicant",
      profile: "senp",
      values: { name: "Nisha Kale", role: "applicant", profile: "senp" },
      role_label: "Applicant",
      profile_label: "Self-employed non-professional",
    },
    {
      key: "a2",
      seq: 2,
      name: "Vikram Kale",
      role: "co_applicant",
      profile: "salaried",
      values: { name: "Vikram Kale", role: "co_applicant", profile: "salaried" },
      role_label: "Co-applicant",
      profile_label: "Salaried",
    },
  ],
  properties: [
    {
      key: "p1",
      seq: 1,
      values: { city: "Pune", pin: "411038", property_type: "residential_flat" },
    },
  ],
};

function req(
  item_id: string,
  name: string,
  section: string,
  stage: string,
  status: ChecklistItemState["status"],
  request: string,
  extra: Partial<ChecklistItemState> = {},
): ChecklistItemState {
  return {
    item_id,
    name,
    section,
    status,
    stage,
    request,
    blocking: stage === "login",
    weight: 3,
    why: `${name.split(":")[0]} is part of the loan against property checklist.`,
    basis: "RBL loan against property policy.",
    document_ids: [],
    deficiency: status === "missing" ? `Not received: ${request}` : null,
    ...extra,
  };
}

const ITR_REQUEST =
  "Income tax returns of Nisha Kale with computation of income for AY 2026-27 and AY 2025-26";

// In the engine's order: group by group, and within a group by the LAP sections.
const ITEMS: ChecklistItemState[] = [
  req(
    "lap_pan_individual:a1",
    "PAN card or Form 60: Nisha Kale",
    NISHA,
    "login",
    "satisfied",
    "PAN card of Nisha Kale, or Form 60 where there is no PAN",
    { document_ids: ["lap-doc-pan"] },
  ),
  req(
    "lap_address_proof:a1",
    "Current address proof: Nisha Kale",
    NISHA,
    "login",
    "missing",
    "Current address proof of Nisha Kale",
  ),
  req(
    "lap_itr:a1",
    "Income tax returns with computation of income, latest two assessment years: Nisha Kale",
    NISHA,
    "login",
    "missing",
    ITR_REQUEST,
    { weight: 5 },
  ),
  req(
    "lap_provisional_financials:a1",
    "Provisional financial statements, current year: Nisha Kale",
    NISHA,
    "pre_sanction",
    "missing",
    "Provisional financial statements of Nisha Kale for the current year",
    { weight: 1 },
  ),
  req(
    "lap_business_bank_statements:a1",
    "Bank statements of all business accounts, latest twelve months: Nisha Kale",
    NISHA,
    "login",
    "in_review",
    "Bank statements of Nisha Kale for Nov 2025 to Oct 2026 for every operative account",
    {
      weight: 5,
      document_ids: ["lap-doc-bank"],
      deficiency: "Awaiting review of extracted values",
    },
  ),
  req(
    "lap_salary_slips:a2",
    "Salary slips, latest three months: Vikram Kale",
    VIKRAM,
    "login",
    "missing",
    "Salary slips of Vikram Kale for the latest three months",
    { weight: 5 },
  ),
  req(
    "lap_salary_certificate:a2",
    "Salary certificate from the employer: Vikram Kale",
    VIKRAM,
    "pre_sanction",
    "missing",
    "Salary certificate of Vikram Kale from the employer",
    { weight: 2 },
  ),
  req(
    "lap_title_deed:p1",
    "Title deed (registered sale or conveyance deed): Property 1, Pune 411038",
    PROPERTY,
    "login",
    "missing",
    "Registered sale or conveyance deed of Property 1 (Pune 411038)",
    { weight: 5 },
  ),
  req(
    "lap_society_noc:p1",
    "Society NOC and share certificate: Property 1, Pune 411038",
    PROPERTY,
    "pre_disbursal",
    "missing",
    "No-objection certificate of the housing society and the share certificate for Property 1 (Pune 411038)",
    { weight: 1 },
  ),
  req(
    "lap_application_form",
    "Loan application form, signed, with declarations and photographs",
    CASE,
    "login",
    "missing",
    "Loan application form signed by every applicant, with the declarations, the consent and a photograph of each applicant",
  ),
  req(
    "lap_bt_foreclosure_letter",
    "Foreclosure letter from the existing lender",
    CASE,
    "pre_disbursal",
    "missing",
    "Foreclosure letter from the existing lender, stating the amount payable to close the loan",
    { weight: 2 },
  ),
];

const NOT_APPLICABLE: NotApplicableItem[] = [
  {
    item_id: "lap_salary_slips:a1",
    name: "Salary slips, latest three months",
    group: NISHA,
    reason: "Nisha Kale is self-employed non-professional",
  },
  {
    item_id: "lap_gst_returns:a1",
    name: "GST returns (GSTR-3B), latest twelve months",
    group: NISHA,
    reason: "Nisha Kale has no GSTIN on the application",
  },
  {
    item_id: "lap_itr:a2",
    name: "Income tax returns with computation of income, latest two assessment years",
    group: VIKRAM,
    reason: "Vikram Kale is salaried",
  },
];

const gated = ITEMS.filter((i) => i.stage === "login");
const weight = (items: ChecklistItemState[]) => items.reduce((n, i) => n + i.weight, 0);
const done = gated.filter((i) => i.status === "satisfied" || i.status === "waived");

export const LAP_READINESS: Readiness = {
  score_pct: Math.round((1000 * weight(done)) / weight(gated)) / 10,
  gate_pct: 85,
  gate_met: false,
  blocking_open: gated.filter((i) => i.blocking && !done.includes(i)).length,
  provisional: false,
  ready_for_credit: false,
  items: ITEMS,
  groups: LAP_GROUPS,
  not_applicable: NOT_APPLICABLE,
};

/** The published taxonomy with the LAP checklist beside business banking's: one LAP item, so its
 * coverage shows on the requirement it repeats for each applicant. */
export const TAXONOMY_WITH_LAP: ChecklistTaxonomy = {
  ...TAXONOMY,
  lap: {
    review_gate_threshold: 85,
    review_gate_stages: ["login"],
    stages: [
      { id: "login", label: "Login" },
      { id: "pre_sanction", label: "Pre-sanction" },
      { id: "pre_disbursal", label: "Pre-disbursal" },
      { id: "post_disbursal", label: "Post-disbursal" },
    ],
    sections: ["KYC", "Income", "Banking", "Property"],
    pending_document_types: [],
    items: [
      {
        id: "lap_itr",
        name: "Income tax returns with computation of income, latest two assessment years",
        section: "Income",
        scope: "applicant",
        applies_to: { profiles: ["sep", "senp", "non_individual"] },
        stage: "login",
        satisfied_by: ["income_tax_return"],
        coverage: { kind: "assessment_years", count: 2, offset: 0, months: 0, audited_year: false },
        blocking: true,
        weight: 5,
        why: "Independent evidence of the income the loan is assessed on.",
        basis: "RBL loan against property policy.",
        request: "Income tax returns of {applicant} with computation of income",
        source: "provisional",
      },
    ],
  },
};

/** Add the LAP case to the mock engine: listed, with its form record, documents and checklist. */
export function withLapCase(api: MockApi): MockApi {
  api.cases.unshift(SUMMARY);
  api.details.set(
    LAP_CASE,
    detail(SUMMARY, {
      pan: null,
      gstin: null,
      channel: "other",
      as_of: "2026-11-30",
      branch: "mumbai_hub",
      header: {},
    }),
  );
  api.lapCases.set(LAP_CASE, LAP_RECORD);
  api.documents.set(LAP_CASE, [
    { ...DOCUMENTS[0]!, id: "lap-doc-pan", case_id: LAP_CASE },
    { ...DOCUMENTS[3]!, id: "lap-doc-bank", case_id: LAP_CASE, status: "accepted" },
  ]);
  api.checklists.set(LAP_CASE, LAP_READINESS);
  api.on("GET", /^\/api\/config\/checklist-taxonomy$/, () => ({ json: TAXONOMY_WITH_LAP }));
  return api;
}
