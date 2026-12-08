// The loan against property form as the engine serves it (GET /api/lap/form, from
// config/lap_intake.yaml), and the case types /api/meta lists for the product.
import type { LapField, LapForm, LapOption } from "../../src/api/types";

const opts = (pairs: [string, string][]): LapOption[] =>
  pairs.map(([id, label]) => ({ id, label }));

export const LAP_CASE_TYPES: LapOption[] = opts([
  ["fresh", "Fresh"],
  ["balance_transfer", "Balance transfer"],
  ["top_up", "Top-up"],
  ["bt_top_up", "BT plus top-up"],
]);

const field = (id: string, kind: LapField["kind"], extra: Partial<LapField> = {}): LapField => ({
  id,
  kind,
  options: null,
  required: null,
  zero_allowed: false,
  ...extra,
});

export const LAP_FORM: LapForm = {
  branch_default: "mumbai_hub",
  options: {
    case_types: LAP_CASE_TYPES,
    profiles: opts([
      ["salaried", "Salaried"],
      ["sep", "Self-employed professional"],
      ["senp", "Self-employed non-professional"],
      ["non_individual", "Non-individual"],
      ["non_earning", "Non-earning"],
    ]),
    roles: opts([
      ["applicant", "Applicant"],
      ["co_applicant", "Co-applicant"],
      ["guarantor", "Guarantor"],
      ["owner_only", "Property owner only"],
    ]),
    constitutions: opts([
      ["private_limited", "Private limited"],
      ["partnership", "Partnership"],
      ["llp", "Limited liability partnership"],
      ["proprietorship", "Proprietorship"],
    ]),
    end_uses: opts([
      ["business_expansion", "Business expansion"],
      ["working_capital", "Working capital"],
      ["debt_consolidation", "Debt consolidation"],
      ["education", "Education"],
      ["medical", "Medical"],
      ["marriage", "Marriage"],
      ["property_purchase", "Purchase of property"],
      ["other", "Other"],
    ]),
    property_types: opts([
      ["residential_flat", "Residential flat"],
      ["residential_house", "Residential independent house"],
      ["commercial_office", "Commercial office"],
      ["commercial_shop", "Commercial shop"],
      ["industrial", "Industrial"],
      ["mixed_use", "Mixed use"],
      ["plot", "Plot"],
    ]),
    occupancies: opts([
      ["self_occupied_residence", "Self-occupied residence"],
      ["self_occupied_business", "Self-occupied business"],
      ["rented", "Rented"],
      ["vacant", "Vacant"],
    ]),
    other_income: opts([
      ["rental", "Rental"],
      ["agricultural", "Agricultural"],
      ["commission", "Commission"],
    ]),
    relationships: opts([
      ["spouse", "Spouse"],
      ["parent", "Parent"],
      ["child", "Child"],
      ["sibling", "Sibling"],
      ["business_partner", "Business partner"],
      ["other", "Other"],
    ]),
    branches: opts([
      ["mumbai_hub", "Mumbai hub"],
      ["head_office", "Head office"],
    ]),
  },
  sections: [
    {
      id: "loan",
      repeating: false,
      min_rows: 1,
      max_rows: 1,
      required_any: [],
      required_any_rows: "first",
      fields: [
        field("case_type", "select", { options: "case_types", required: "all" }),
        field("loan_amount_inr", "amount", { required: "all" }),
        field("bt_amount_inr", "amount", { show_when: { case_type: ["bt_top_up"] } }),
        field("topup_amount_inr", "amount", { show_when: { case_type: ["bt_top_up"] } }),
        field("existing_lender", "text", {
          show_when: { case_type: ["balance_transfer", "top_up", "bt_top_up"] },
        }),
        field("existing_outstanding_inr", "amount", {
          show_when: { case_type: ["balance_transfer", "top_up", "bt_top_up"] },
        }),
        field("tenor_months", "months", { required: "all" }),
        field("end_use", "select", { options: "end_uses", required: "all" }),
        field("branch", "select", { options: "branches" }),
        field("application_id", "text"),
        field("customer_id", "text"),
      ],
    },
    {
      id: "applicants",
      repeating: true,
      min_rows: 1,
      max_rows: 6,
      required_any: ["pan", "form60"],
      required_any_rows: "all",
      fields: [
        field("name", "text", { required: "all" }),
        field("role", "select", { options: "roles", required: "all" }),
        field("profile", "select", { options: "profiles", required: "first" }),
        field("pan", "pan", { show_when: { form60: [false] } }),
        field("form60", "checkbox"),
        field("aadhaar_last4", "aadhaar_last4"),
        field("constitution", "select", {
          options: "constitutions",
          show_when: { profile: ["non_individual"] },
        }),
        field("gstin", "gstin", { show_when: { profile: ["sep", "senp", "non_individual"] } }),
        field("udyam", "udyam", { show_when: { profile: ["sep", "senp", "non_individual"] } }),
        field("other_income", "checks", {
          options: "other_income",
          show_when: { profile: ["salaried", "sep", "senp", "non_individual"] },
        }),
        field("relationship", "select", {
          options: "relationships",
          show_when: { row: ["others"] },
        }),
      ],
    },
    {
      id: "properties",
      repeating: true,
      min_rows: 1,
      max_rows: 3,
      required_any: ["city", "pin"],
      required_any_rows: "all",
      fields: [
        field("city", "text"),
        field("pin", "pin"),
        field("property_type", "select", { options: "property_types", required: "all" }),
        field("occupancy", "select", { options: "occupancies" }),
        field("declared_value_inr", "amount"),
        field("owners", "owners", { required: "all" }),
        field("other_owners", "names"),
      ],
    },
  ],
};

/** An option's label in the form's lists, as the engine labels the LAP record (engine/lap/labels.py). */
export function lapLabel(list: string, id: string | null): string | null {
  return LAP_FORM.options[list]?.find((o) => o.id === id)?.label ?? null;
}
