// The income by program of the loan against property case (LAP-2026-000007) as the engine serves it
// (engine/lap/income.py, config/lap_income_programs.yaml): Nisha Kale, self-employed, worked out on two
// returns (proposed) and on the banking surrogate; Vikram Kale, salaried, with rent added. The choice the
// mock engine applies is checked as the engine checks it. Every name and figure here is fictional.
import type {
  LapApplicantIncome,
  LapIncomeAssessment,
  LapIncomeChoice,
  LapIncomeFactor,
  LapIncomeProgram,
  SessionUser,
} from "../../src/api/types";
import { LAP_CASE } from "./lapChecklist";

type Reply = { status: number; json: unknown };
const REASON_MIN_CHARS = 3;
const NOT_CONSIDERED = "not_considered";
const refused = (status: number, detail: string): Reply => ({ status, json: { detail } });

const inr = (value: number): string =>
  value >= 1e5
    ? `INR ${(value / 1e5).toFixed(2)} lakh`
    : `INR ${Math.round(value).toLocaleString("en-IN")}`;

const factor = (key: string, label: string, value: number, text: string): LapIncomeFactor => ({
  key: `lap_income_programs.${key}`,
  label,
  value,
  text,
  provisional: true,
});

const program = (p: Partial<LapIncomeProgram> & Pick<LapIncomeProgram, "id" | "label">) =>
  ({
    measure: "income",
    status: "computed",
    formula: "",
    figures: [],
    factors: [],
    steps: [],
    missing: [],
    awaiting: [],
    notes: [],
    ...p,
    monthly_text: p.monthly === undefined || p.monthly === null ? null : inr(p.monthly),
  }) as LapIncomeProgram;

const SELF_EMPLOYED = program({
  id: "self_employed",
  label: "Normal income, self-employed",
  monthly: 103_333.33,
  formula: "(Profit − tax for the year + depreciation) for each year, averaged, ÷ 12",
  figures: [
    {
      label: "Profits and gains of business or profession, AY 2025-26",
      value: 1_260_000,
      text: "INR 12.60 lakh",
      document: "Income tax return (itr-2025.pdf)",
      evidence: [{ document_id: "lap-doc-itr-1", page: 3 }],
      awaiting_review: false,
      relies_on_manual: false,
    },
    {
      label: "Tax for the year, AY 2025-26",
      value: 60_000,
      text: "INR 60,000",
      document: "Income tax return (itr-2025.pdf)",
      evidence: [{ document_id: "lap-doc-itr-1", page: 4 }],
      awaiting_review: false,
      relies_on_manual: false,
    },
    {
      label: "Profits and gains of business or profession, AY 2026-27",
      value: 1_350_000,
      text: "INR 13.50 lakh",
      document: "Income tax return (itr-2026.pdf)",
      evidence: [{ document_id: "lap-doc-itr-2", page: 3 }],
      awaiting_review: false,
      relies_on_manual: false,
    },
    {
      label: "Tax for the year, AY 2026-27",
      value: 70_000,
      text: "INR 70,000",
      document: "Income tax return (itr-2026.pdf)",
      evidence: [{ document_id: "lap-doc-itr-2", page: 4 }],
      awaiting_review: false,
      relies_on_manual: false,
    },
  ],
  factors: [factor("programs.self_employed.years", "Years averaged", 2, "2 years")],
  steps: [
    {
      label: "AY 2025-26: profit less tax (no depreciation printed)",
      value: 1_200_000,
      text: "INR 12.00 lakh",
    },
    {
      label: "AY 2026-27: profit less tax (no depreciation printed)",
      value: 1_280_000,
      text: "INR 12.80 lakh",
    },
    { label: "Average of 2 years", value: 1_240_000, text: "INR 12.40 lakh" },
    { label: "Eligible monthly income (a twelfth)", value: 103_333.33, text: "INR 1.03 lakh" },
  ],
});

const BANKING = program({
  id: "banking",
  label: "Banking surrogate",
  monthly: 88_000,
  formula: "Credits after exclusions, a month's average × the margin",
  factors: [
    factor("programs.banking.months", "Months of statements", 12, "12 months"),
    factor("programs.banking.credit_margin_pct", "Margin on credits", 10, "10%"),
  ],
  steps: [
    { label: "A month's average", value: 880_000, text: "INR 8.80 lakh" },
    { label: "Eligible monthly income (10% of credits)", value: 88_000, text: "INR 88,000" },
  ],
});

const SALARIED = program({
  id: "salaried",
  label: "Normal income, salaried",
  monthly: 100_000,
  formula:
    "Fixed pay less statutory deductions (average of the slips) + variable pay × the share counted",
  figures: [
    {
      label: "Gross pay, Sep 2026",
      value: 120_000,
      text: "INR 1.20 lakh",
      document: "Salary slip (slip-sep.pdf)",
      evidence: [{ document_id: "lap-doc-slip", page: 1 }],
      awaiting_review: false,
      relies_on_manual: false,
    },
  ],
  factors: [
    factor("programs.salaried.variable_pay_share_pct", "Share of variable pay counted", 50, "50%"),
  ],
  steps: [{ label: "Eligible monthly income", value: 100_000, text: "INR 1.00 lakh" }],
});

const RENTAL = program({
  id: "rental",
  label: "Rental income",
  monthly: 21_000,
  formula: "The lower of the rent agreed and the rent credited × the share counted",
  factors: [factor("other_income.rental.share_counted_pct", "Share of rent counted", 60, "60%")],
  steps: [
    { label: "Eligible monthly income (60% of the rent)", value: 21_000, text: "INR 21,000" },
  ],
});

const NISHA: LapApplicantIncome = {
  key: "a1",
  name: "Nisha Kale",
  role_label: "Applicant",
  profile: "senp",
  profile_label: "Self-employed non-professional",
  programs: [SELF_EMPLOYED, BANKING],
  proposed: "self_employed",
  applied: "self_employed",
  chosen: false,
  choice: null,
  other_income: [],
  monthly: 103_333.33,
  monthly_text: inr(103_333.33),
  missing: [],
  notes: [],
};

const VIKRAM: LapApplicantIncome = {
  key: "a2",
  name: "Vikram Kale",
  role_label: "Co-applicant",
  profile: "salaried",
  profile_label: "Salaried",
  programs: [SALARIED],
  proposed: "salaried",
  applied: "salaried",
  chosen: false,
  choice: null,
  other_income: [
    {
      program: RENTAL,
      declared: true,
      included: true,
      proposed: true,
      choice: null,
      counted: 21_000,
      counted_text: inr(21_000),
    },
  ],
  monthly: 121_000,
  monthly_text: inr(121_000),
  missing: [],
  notes: [],
};

export const LAP_INCOME: LapIncomeAssessment = {
  case_id: LAP_CASE,
  config_version: "v7",
  applicants: [NISHA, VIKRAM],
  not_counted: [],
  combined_monthly: 224_333.33,
  combined_text: inr(224_333.33),
  instalment_capacity: null,
  instalment_capacity_text: null,
  missing: [],
  awaiting: [],
  provisional: true,
};

/** The applicant's income as the engine adds it: the program applied plus the lines included. */
function totalled(a: LapApplicantIncome): LapApplicantIncome {
  if (a.applied === NOT_CONSIDERED) return { ...a, monthly: 0, monthly_text: inr(0) };
  const main = a.programs.find((p) => p.id === a.applied)?.monthly ?? 0;
  const lines = a.other_income.map((l) => ({
    ...l,
    counted: l.included ? (l.program.monthly ?? 0) : null,
    counted_text: l.included ? inr(l.program.monthly ?? 0) : null,
  }));
  const total = main + lines.reduce((sum, l) => sum + (l.counted ?? 0), 0);
  return { ...a, other_income: lines, monthly: total, monthly_text: inr(total) };
}

/** engine/lap/income.py choose(): a reason of at least three characters; a program the applicant has
 * and the engine worked out (409 otherwise), or income not considered; for a line, included or left
 * out. What comes back is the whole assessment. */
export function applyIncomeChoice(
  view: LapIncomeAssessment,
  key: string,
  body: LapIncomeChoice,
  user: SessionUser,
): { reply: Reply; view: LapIncomeAssessment } {
  const unchanged = (reply: Reply) => ({ reply, view });
  const applicant = view.applicants.find((a) => a.key === key);
  if (!applicant) return unchanged(refused(404, `no applicant '${key}' whose income counts`));
  if (body.reason.trim().length < REASON_MIN_CHARS)
    return unchanged(refused(422, `give a reason of at least ${REASON_MIN_CHARS} characters`));
  const record = {
    reason: body.reason.trim(),
    by: user.name,
    at: "2026-12-07T10:00:00Z",
  };
  let next: LapApplicantIncome;
  if (body.target === "program") {
    const found = applicant.programs.find((p) => p.id === body.program);
    if (body.program !== NOT_CONSIDERED && found?.status !== "computed")
      return unchanged(refused(409, `${body.program} cannot be applied yet`));
    next = {
      ...applicant,
      applied: body.program,
      chosen: true,
      choice: { ...record, choice: body.program },
    };
  } else {
    const line = applicant.other_income.find((l) => l.program.id === body.program);
    if (!line) return unchanged(refused(422, `no other income '${body.program}'`));
    const included = body.included === true;
    next = {
      ...applicant,
      other_income: applicant.other_income.map((l) =>
        l === line
          ? {
              ...l,
              included,
              proposed: false,
              choice: { ...record, choice: included ? "included" : "excluded" },
            }
          : l,
      ),
    };
  }
  const applicants = view.applicants.map((a) => (a.key === key ? totalled(next) : a));
  const combined = applicants.reduce((sum, a) => sum + (a.monthly ?? 0), 0);
  const updated = { ...view, applicants, combined_monthly: combined, combined_text: inr(combined) };
  return { reply: { status: 200, json: updated }, view: updated };
}
