// The Income part of a loan against property case's Financials and Policy step (engine/lap/income.py;
// FRD L-20): the combined eligible monthly income with each applicant's part, a card per applicant with
// every program and how it is worked out, the program proposed until someone chooses, a choice sent with
// its reason, other income left out with a reason, and the phone widths. Every name is fictional.
// Test ids: lap-financials, lap-income-*, see LapFinancialsSection.tsx and LapIncomeCard.tsx.
import { expect, test, type Page } from "@playwright/test";
import type { NormResult, PolicyAssessment } from "../src/api/types";
import { ANALYST, norm } from "./fixtures/data";
import { LAP_INCOME } from "./fixtures/lapIncome";
import { LAP_CASE, withLapCase } from "./fixtures/lapChecklist";
import { MockApi, signedIn } from "./support/api";

const FOIR: NormResult = {
  ...norm({ id: "LN-07", family: "eligibility", label: "FOIR", outcome: "pass" }),
  category: "income",
  category_label: "Income",
};
const LAP_POLICY: PolicyAssessment = {
  case_id: LAP_CASE,
  product: "lap",
  period: null,
  config_version: "v7",
  norms: [FOIR],
  counts: { deviations: 0, cannot_evaluate: 0, passed: 1, not_applicable: 0 },
  groups: [
    {
      family: "eligibility",
      norms: 1,
      counts: { deviations: 0, cannot_evaluate: 0, passed: 1, not_applicable: 0 },
      status: "clear",
      highlights: ["LN-07"],
    },
  ],
};

async function open(page: Page, user = ANALYST) {
  const api = withLapCase(new MockApi());
  api.policy.set(LAP_CASE, LAP_POLICY);
  api.lapIncome.set(LAP_CASE, structuredClone(LAP_INCOME));
  await signedIn(page, api, user);
  await page.goto(`/appraisals/${LAP_CASE}/policy`);
  await expect(page.getByTestId("lap-income-combined")).toBeVisible();
  return api;
}

const card = (page: Page, key: string) =>
  page.locator(`[data-testid="lap-income-applicant"][data-key="${key}"]`);

test("each applicant has a card with every program, and the combined income adds their parts", async ({
  page,
}) => {
  await open(page);
  await expect(page.getByTestId("lap-financials")).toBeVisible();
  await expect(page.getByTestId("financials")).toHaveCount(0);
  await expect(page.getByTestId("lap-income-combined-value")).toHaveText("INR 2.24 lakh");
  await expect(page.getByTestId("lap-income-combined-part")).toHaveCount(2);
  await expect(page.getByTestId("lap-income-applicant")).toHaveCount(2);

  const nisha = card(page, "a1");
  await expect(nisha.getByTestId("lap-income-program")).toHaveCount(2);
  const applied = nisha.locator('[data-testid="lap-income-program"][data-applied="true"]');
  await expect(applied).toHaveAttribute("data-program", "self_employed");
  await expect(applied).toContainText("Proposed");
  await expect(nisha.getByTestId("lap-income-choice-note")).toContainText("No one has chosen yet");
  await expect(card(page, "a2").getByTestId("lap-income-other")).toHaveAttribute(
    "data-included",
    "true",
  );
});

test("the working gives each figure with its page and each factor with its key", async ({
  page,
}) => {
  await open(page);
  const program = card(page, "a1").locator('[data-program="self_employed"]');
  await program.getByText("How it is worked out").click();
  const working = program.getByTestId("lap-income-working");
  // Profit and tax for each of the two years averaged.
  await expect(working.getByTestId("lap-income-figure")).toHaveCount(4);
  await expect(working.getByTestId("lap-income-figure").first()).toContainText(
    "Income tax return (itr-2025.pdf), page 3",
  );
  await expect(working.getByTestId("lap-income-factor")).toHaveAttribute(
    "data-key",
    "lap_income_programs.programs.self_employed.years",
  );
  await expect(working.getByTestId("lap-income-factor")).toContainText("Provisional");
  await expect(working.getByTestId("lap-income-step").last()).toContainText("INR 1.03 lakh");
  await working.getByTestId("lap-income-figure-open").first().click();
  await expect(page.getByTestId("evidence-viewer")).toBeVisible();
});

test("choosing a program sends the reason, and the card says who chose it", async ({ page }) => {
  const api = await open(page);
  await card(page, "a1").getByTestId("lap-income-choose").click();
  const dialog = page.getByTestId("lap-income-dialog");
  await dialog.locator('[data-option="banking"]').click();
  await expect(dialog.getByTestId("lap-income-save")).toBeDisabled();
  await dialog.getByTestId("lap-income-reason").fill("Business credits steadier than the returns");
  await dialog.getByTestId("lap-income-save").click();

  await expect(dialog).toHaveCount(0);
  expect(api.incomeChoices).toEqual([
    {
      caseId: LAP_CASE,
      key: "a1",
      body: {
        target: "program",
        program: "banking",
        reason: "Business credits steadier than the returns",
      },
    },
  ]);
  await expect(card(page, "a1")).toHaveAttribute("data-applied", "banking");
  await expect(card(page, "a1")).toHaveAttribute("data-chosen", "true");
  await expect(card(page, "a1").getByTestId("lap-income-choice-note")).toContainText(
    "Chosen by Ananya Krishnan",
  );
  await expect(page.getByTestId("lap-income-combined-value")).toHaveText("INR 2.09 lakh");
});

test("other income can be left out with a reason", async ({ page }) => {
  const api = await open(page);
  const vikram = card(page, "a2");
  await vikram.getByTestId("lap-income-line-change").click();
  const dialog = page.getByTestId("lap-income-dialog");
  await dialog.locator('[data-option="excluded"]').click();
  await dialog.getByTestId("lap-income-reason").fill("Tenant leaving in March");
  await dialog.getByTestId("lap-income-save").click();

  await expect(vikram.getByTestId("lap-income-other")).toHaveAttribute("data-included", "false");
  await expect(vikram.getByTestId("lap-income-applicant-monthly")).toHaveText("INR 1.00 lakh");
  expect(api.incomeChoices[0]?.body).toMatchObject({
    target: "other_income",
    program: "rental",
    included: false,
  });
});

test("a role that cannot decide sees why it cannot choose", async ({ page }) => {
  const reader = {
    ...ANALYST,
    permissions: ANALYST.permissions.filter((p) => p !== "review.decide"),
  };
  await open(page, reader);
  const choose = card(page, "a1").getByTestId("lap-income-choose");
  await expect(choose).toBeDisabled();
  await expect(choose).toHaveAttribute("title", /Only a credit analyst or a credit manager/);
});

for (const width of [320, 400, 768]) {
  test(`the Income part does not scroll sideways at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await open(page);
    await card(page, "a1")
      .locator('[data-program="self_employed"]')
      .getByText("How it is worked out")
      .click();
    const sideways = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(sideways).toBe(false);
  });
}
