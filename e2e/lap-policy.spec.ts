// The Policy tab of a loan against property case (engine/lap/norms.py; L-25): the case's own families of norms,
// a part for each applicant or property, a loan-to-value headline, and the approving authority from the loan
// against property band. No business banking ratios, no financials and no working-capital headline.
// Selecting a norm opens how it is worked out: the formula, the appraisal's own sum, the value it is held to and the
// steps, every figure with the document, page and printed line it was read from (L-25).
// Test ids: lap-headline, policy-group-<family>, norm-parts, norm-part, norm-steps, norm-step, norm-figure.
import { expect, test } from "@playwright/test";
import type { ApprovingAuthority, NormResult, PolicyAssessment } from "../src/api/types";
import { norm } from "./fixtures/data";
import { LAP_CASE, withLapCase } from "./fixtures/lapChecklist";
import { MockApi, signedIn } from "./support/api";

const counts = (
  deviations: number,
  cannot_evaluate: number,
  passed: number,
  not_applicable = 0,
) => ({
  deviations,
  cannot_evaluate,
  passed,
  not_applicable,
});
const lapNorm = (
  n: Partial<NormResult> & Pick<NormResult, "id" | "family" | "label" | "outcome">,
): NormResult => ({ ...norm(n), category: "eligibility", category_label: "Eligibility", ...n });

/** A figure of a working as the engine sends it: neither awaiting review nor entered by a person. */
const fig = <T extends object>(f: T) => ({ awaiting_review: false, relies_on_manual: false, ...f });

const NORMS: NormResult[] = [
  lapNorm({
    id: "LN-07",
    family: "eligibility",
    label: "FOIR",
    outcome: "pass",
    actual: 25.4,
    actual_text: "25.4%",
    required: "at most 65%",
    threshold_text: "65%",
    comparator: "max",
    unit: "%",
    formula:
      "(Continuing obligations + Proposed instalment) ÷ Combined eligible monthly income × 100",
    sum_text: "(INR 18,500 + INR 56,400) ÷ INR 2,95,000 × 100",
    threshold_basis: "The FOIR grid gives 65% from a combined monthly income of INR 1.50 lakh",
    steps: [
      {
        label: "Combined eligible monthly income",
        text: "INR 2.95 lakh",
        how: "INR 1,70,000 + INR 1,25,000",
        steps: [
          {
            label: "Asha Verma · Normal income, salaried",
            text: "INR 1.70 lakh",
            how: "Fixed pay less statutory deductions (average of the slips)",
            figures: [
              fig({
                label: "Gross pay, Sep 2026",
                text: "INR 1.92 lakh",
                document: "Salary slip (slips-asha.pdf)",
                evidence: [
                  { document_id: "lap-doc-slip", page: 1, line: "Total Earnings 1,92,000.00" },
                ],
                basis: "document",
              }),
              fig({
                label: "Share of variable pay counted",
                text: "50%",
                basis: "configuration",
                key: "lap_income_programs.programs.salaried.variable_pay_share_pct",
              }),
            ],
          },
          { label: "Rohan Verma", text: "Not counted", how: "Non-earning: no income to count" },
        ],
      },
      {
        label: "Continuing obligations a month",
        text: "INR 18,500",
        figures: [
          fig({
            label: "Asha Verma: NORTHFIELD BANK LTD",
            text: "INR 18,500",
            document: "Consumer bureau report (bureau-asha.pdf)",
            evidence: [
              {
                document_id: "lap-doc-bureau",
                page: 2,
                line: "account_type AUTO LOAN | lender NORTHFIELD BANK LTD | emi 18,500",
              },
            ],
            basis: "document",
          }),
        ],
      },
      {
        label: "Proposed instalment a month",
        text: "INR 56,400",
        how: "The equated monthly instalment on INR 55,00,000 at 10.5% a year over 180 months",
        figures: [
          fig({ label: "Loan amount", text: "INR 55.00 lakh", basis: "form" }),
          fig({
            label: "Rate of interest a year",
            text: "10.5%",
            basis: "configuration",
            key: "lap_grids.roi.annual_pct",
          }),
        ],
      },
    ],
  }),
  lapNorm({
    id: "LN-01",
    family: "applicant",
    label: "Age at application",
    outcome: "deviation",
    scope: "applicant",
    actual_text: "19 years 2 months",
    required: "at least 21 years",
    parts: [
      {
        key: "a1",
        label: "Asha Verma",
        outcome: "pass",
        required: "at least 21 years",
        actual_text: "41 years 8 months",
        sum_text: "14 Mar 1985 to 29 Nov 2026",
        steps: [
          {
            label: "Date of birth",
            text: "14 Mar 1985",
            figures: [
              fig({
                label: "Date of birth",
                text: "14 Mar 1985",
                document: "PAN card (pan-asha.pdf)",
                evidence: [
                  { document_id: "lap-doc-pan", page: 1, line: "Date of Birth 14/03/1985" },
                ],
                basis: "document",
              }),
            ],
          },
        ],
      },
      {
        key: "a2",
        label: "Rohan Verma",
        outcome: "deviation",
        required: "at least 21 years",
        actual_text: "19 years 2 months",
      },
    ],
  }),
  lapNorm({
    id: "LN-03",
    family: "bureau",
    label: "Bureau score",
    outcome: "cannot_evaluate",
    scope: "applicant",
    missing: ["Bureau score"],
    required: "at least 700",
    category: "eligibility",
  }),
  lapNorm({
    id: "LN-08",
    family: "property",
    label: "Loan to value",
    outcome: "pass",
    scope: "property",
    actual: 50.7,
    actual_text: "50.7%",
    required: "at most 60.0%",
    threshold_text: "60.0%",
    comparator: "max",
    unit: "%",
    category: "property",
    category_label: "Property",
    parts: [
      {
        key: "p1",
        label: "Property 1 (Pune 411038)",
        outcome: "pass",
        required: "at most 60%",
        actual_text: "50.7%",
        basis_note: "on declared value",
      },
    ],
  }),
  lapNorm({
    id: "LN-12",
    family: "property",
    label: "Property type and location",
    outcome: "cannot_evaluate",
    scope: "property",
    reason: "list_not_supplied",
    reason_inputs: ["Negative areas (PIN codes)"],
    required: "in approved property types",
    category: "property",
    category_label: "Property",
  }),
  lapNorm({
    id: "LN-13",
    family: "legal",
    label: "Title opinion",
    outcome: "cannot_evaluate",
    scope: "property",
    missing: ["Title search report with the advocate's opinion"],
    required: "clear or clear with conditions",
    category: "legal",
    category_label: "Legal",
  }),
  lapNorm({
    id: "LDOC-01",
    family: "documentation",
    label: "Blocking checklist items open",
    outcome: "pass",
    actual: 0,
    actual_text: "0",
    required: "none",
    unit: "count",
    category: "documentation",
    category_label: "Documentation",
  }),
];
const FAMILIES = [
  "eligibility",
  "applicant",
  "bureau",
  "property",
  "legal",
  "documentation",
] as const;
const LAP_POLICY: PolicyAssessment = {
  case_id: LAP_CASE,
  product: "lap",
  period: null,
  config_version: "v7",
  norms: NORMS,
  counts: counts(1, 3, 3),
  groups: FAMILIES.map((family) => {
    const norms = NORMS.filter((n) => n.family === family);
    const dev = norms.filter((n) => n.outcome === "deviation").length;
    const open = norms.filter((n) => n.outcome === "cannot_evaluate").length;
    return {
      family,
      norms: norms.length,
      counts: counts(dev, open, norms.length - dev - open),
      status: dev ? "deviation" : open ? "cannot_evaluate" : "clear",
      highlights: norms.map((n) => n.id),
    };
  }),
};
const REGIONAL = { key: "regional_credit_head", label: "Regional Credit Head", level: 2 };
const LAP_AUTHORITY: ApprovingAuthority = {
  case_id: LAP_CASE,
  outcome: "determined",
  required: REGIONAL,
  reason: null,
  unmapped_facilities: [],
  amount_inr: 8_500_000,
  amount_basis: "amount_requested",
  products: ["lap"],
  product_labels: ["Loan against property"],
  steps: [
    {
      kind: "amount",
      rule: "bands.lap[1]",
      product: "lap",
      product_label: "Loan against property",
      band_from_inr: 5_000_000,
      band_to_inr: 10_000_000,
      capped: false,
      authority: REGIONAL,
      governs: true,
    },
  ],
  lower_bound: true,
  unevaluated: ["LN-03"],
  unevaluated_labels: ["Bureau score"],
  could_rise_to: null,
  provisional: true,
  source: "provisional",
  config_version: "v7",
} as unknown as ApprovingAuthority;

async function open(page: import("@playwright/test").Page) {
  const api = withLapCase(new MockApi());
  api.policy.set(LAP_CASE, LAP_POLICY);
  api.authority.set(LAP_CASE, LAP_AUTHORITY);
  await signedIn(page, api);
  await page.goto(`/appraisals/${LAP_CASE}/policy`);
  await expect(page.getByTestId("policy-overview")).toBeVisible();
}

test("a loan against property case shows its own families and no financials", async ({ page }) => {
  await open(page);
  for (const family of FAMILIES)
    await expect(page.getByTestId(`policy-group-${family}`)).toBeVisible();
  await expect(page.getByTestId("policy-group-ratios")).toHaveCount(0);
  await expect(page.getByTestId("financials")).toHaveCount(0);
  await expect(page.getByTestId("lending-headline")).toHaveCount(0);
  await expect(page.locator('[data-norm^="FR-"]')).toHaveCount(0);
});

test("the headline gives the loan to value against its cap, and who approves", async ({ page }) => {
  await open(page);
  const headline = page.getByTestId("lap-headline");
  await expect(headline.getByTestId("lap-headline-ltv")).toContainText("50.7%");
  await expect(headline.getByTestId("lap-headline-ltv")).toContainText("60.0%");
  await expect(headline.getByTestId("lap-headline-foir")).toContainText("25.4%");
  await expect(headline.getByTestId("lending-approver")).toHaveText("Regional Credit Head");
  await expect(page.getByTestId("policy-authority-card")).toHaveAttribute(
    "data-status",
    "determined",
  );
});

test("a norm tested on several applicants lists each, and a norm on a list not supplied says so", async ({
  page,
}) => {
  await open(page);
  await page.locator('[data-testid="norm"][data-norm="LN-01"]').getByTestId("norm-select").click();
  const parts = page.getByTestId("norm-parts");
  await expect(parts.getByTestId("norm-part")).toHaveCount(2);
  await expect(parts.locator('[data-part="a2"]')).toHaveAttribute("data-outcome", "deviation");
  await page.locator('[data-testid="norm"][data-norm="LN-08"]').getByTestId("norm-select").click();
  await expect(page.getByTestId("norm-part-basis")).toHaveText("on declared value");
  await expect(
    page.locator('[data-testid="norm"][data-norm="LN-12"]').getByTestId("norm-reason"),
  ).toContainText("has not been supplied");
});

test("selecting FOIR shows how it is worked out, each figure with its document, page and printed line", async ({
  page,
}) => {
  await open(page);
  await page.locator('[data-testid="norm"][data-norm="LN-07"]').getByTestId("norm-select").click();
  const working = page.getByTestId("norm-steps");
  // the formula, the appraisal's own sum with its result, and what it is held to
  await expect(working.getByTestId("norm-steps-formula")).toContainText(
    "Combined eligible monthly income",
  );
  await expect(working.getByTestId("norm-steps-sum")).toContainText(
    "(INR 18,500 + INR 56,400) ÷ INR 2,95,000 × 100 = 25.4%",
  );
  await expect(working.getByTestId("norm-steps-held")).toContainText("at most 65%");
  await expect(working.getByTestId("norm-steps-held")).toContainText("FOIR grid");
  // three numbered steps, the applicants' incomes under the first
  await expect(working.locator('[data-testid="norm-step"][data-depth="0"]')).toHaveCount(3);
  await expect(working.locator('[data-testid="norm-step"][data-depth="1"]')).toHaveCount(2);
  await expect(working.getByTestId("norm-step-how").first()).toHaveText(
    "INR 1,70,000 + INR 1,25,000",
  );
  // a figure read from a document: the document, the page and the printed line; the page opens it
  const slip = working.getByTestId("norm-figure").filter({ hasText: "Gross pay, Sep 2026" });
  await expect(slip.getByTestId("norm-figure-source")).toContainText(
    "Salary slip (slips-asha.pdf)",
  );
  await expect(slip.getByTestId("norm-figure-line")).toContainText("Total Earnings 1,92,000.00");
  // a figure of the form or of the configuration says so
  const rate = working.getByTestId("norm-figure").filter({ hasText: "Rate of interest a year" });
  await expect(rate).toHaveAttribute("data-basis", "configuration");
  await expect(rate.getByTestId("norm-figure-source")).toContainText("lap_grids.roi.annual_pct");
  await expect(
    working
      .getByTestId("norm-figure")
      .filter({ hasText: "Loan amount" })
      .getByTestId("norm-figure-source"),
  ).toHaveText("Application form");
  // the list of figures and the one-line working give way to the steps
  await expect(page.getByTestId("norm-working")).toHaveCount(0);
  await slip.getByTestId("norm-figure-open").click();
  await expect(page.getByTestId("evidence-viewer")).toBeVisible();
});

test("a norm on each applicant shows that applicant's own working", async ({ page }) => {
  await open(page);
  await page.locator('[data-testid="norm"][data-norm="LN-01"]').getByTestId("norm-select").click();
  const part = page.locator('[data-testid="norm-steps-part"][data-part="a1"]');
  await expect(part).toContainText("Asha Verma: 41 years 8 months");
  await expect(part.getByTestId("norm-steps-sum")).toContainText("14 Mar 1985 to 29 Nov 2026");
  await expect(part.getByTestId("norm-figure-source")).toContainText("PAN card (pan-asha.pdf)");
  await expect(part.getByTestId("norm-figure-line")).toContainText("Date of Birth 14/03/1985");
});
