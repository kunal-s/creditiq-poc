// Loan against property: the document checklist made after creation (L-06; plan TC-L15 to TC-L21).
// Document readiness lists each applicant's, each property's and the case's requirements under their
// own headings, each with the bank stage it is needed by, and folds the ones that do not apply with
// why. The case header names the main applicant's profile. Business banking's checklist is held by
// tc15-checklist.spec.ts, unchanged. Every name here is fictional.
import { expect, test, type Page } from "@playwright/test";
import { LAP_CASE, LAP_GROUPS, withLapCase } from "./fixtures/lapChecklist";
import { MockApi, scrollsSideways, signedIn } from "./support/api";

async function openReadiness(page: Page): Promise<MockApi> {
  const api = withLapCase(new MockApi());
  await signedIn(page, api);
  await page.goto(`/appraisals/${LAP_CASE}/completeness`);
  await expect(page.getByTestId("checklist")).toBeVisible();
  return api;
}

const item = (page: Page, id: string) =>
  page.locator(`[data-testid="checklist-item"][data-item="${id}"]`);

test("TC-L15: the checklist is grouped by applicant, then property, then the case", async ({
  page,
}) => {
  await openReadiness(page);
  const headings = await page
    .getByTestId("checklist-section")
    .evaluateAll((els) => els.map((el) => el.querySelector("p")?.textContent ?? ""));
  // In the engine's order, with no section weight: the groups are people and properties.
  expect(headings).toEqual(LAP_GROUPS);
  await expect(page.getByTestId("checklist")).toContainText(
    "11 requirements derived from each applicant's profile, the case type and the properties. " +
      "Blocking requirements at login stop credit review; later stages are listed for tracking.",
  );
  await expect(
    page.getByText(
      "Each document the applicants, the properties and the case type need, where it stands, and the list to send the customer.",
    ),
  ).toBeVisible();
  const nisha = page.getByTestId("checklist-section").first();
  await expect(nisha.getByTestId("checklist-item")).toHaveCount(5);
  await expect(nisha.getByTestId("checklist-item").first()).toContainText(
    "PAN card or Form 60: Nisha Kale",
  );
});

test("TC-L16: each requirement shows the stage it is needed by", async ({ page }) => {
  await openReadiness(page);
  await expect(item(page, "lap_itr:a1").getByTestId("item-stage")).toHaveText("Login");
  await expect(item(page, "lap_provisional_financials:a1").getByTestId("item-stage")).toHaveText(
    "Pre-sanction",
  );
  await expect(item(page, "lap_society_noc:p1").getByTestId("item-stage")).toHaveText(
    "Pre-disbursal",
  );
  await expect(item(page, "lap_itr:a1").getByTestId("item-stage")).toHaveAttribute(
    "data-stage",
    "login",
  );
});

test("TC-L17: an applicant's requirement names them and says what to ask for", async ({ page }) => {
  await openReadiness(page);
  const itr = item(page, "lap_itr:a1");
  await itr.getByRole("button").first().click();
  await expect(itr.getByTestId("request")).toHaveText(
    "Income tax returns of Nisha Kale with computation of income for AY 2026-27 and AY 2025-26",
  );
  // What complete means comes from the LAP item it repeats.
  await itr.getByTestId("coverage-details").locator("summary").click();
  await expect(itr.getByTestId("coverage")).toHaveText("Assessment years: 2");
  await expect(itr.getByTestId("item-blocking")).toBeVisible();
  // A later stage's requirement does not block credit review.
  const certificate = item(page, "lap_salary_certificate:a2");
  await certificate.getByRole("button").first().click();
  await expect(certificate.getByTestId("item-blocking")).toHaveCount(0);
});

test("TC-L19: requirements that do not apply are folded under the list with the reason", async ({
  page,
}) => {
  await openReadiness(page);
  const folded = page.getByTestId("not-applicable");
  await expect(folded.locator("summary")).toHaveText("Not applicable (3)");
  await expect(folded.getByTestId("not-applicable-item").first()).toBeHidden();
  await folded.locator("summary").click();
  const groups = folded.getByTestId("not-applicable-group");
  await expect(groups).toHaveCount(2);
  await expect(groups.first()).toHaveAttribute("data-group", "Nisha Kale · Applicant");
  const itr = folded.locator('[data-item="lap_itr:a2"]');
  await expect(itr).toContainText(
    "Income tax returns with computation of income, latest two assessment years",
  );
  await expect(itr).toContainText("Not applicable: Vikram Kale is salaried");
  await expect(folded.locator('[data-item="lap_gst_returns:a1"]')).toContainText(
    "Not applicable: Nisha Kale has no GSTIN on the application",
  );
});

test("TC-L12: the header shows the main applicant's profile and the loan amount alone", async ({
  page,
}) => {
  await openReadiness(page);
  const header = page.getByTestId("case-header");
  await expect(header.getByTestId("header-product")).toHaveText(
    "Loan against property · BT plus top-up",
  );
  await expect(header.getByTestId("header-profile")).toHaveText("Self-employed non-professional");
  await expect(header).not.toContainText("Not yet confirmed");
  await expect(header.getByTestId("header-ask")).toHaveText("INR 85.00 lakh");
});

test("the readiness panel shows the review gate alone for a LAP case", async ({ page }) => {
  await openReadiness(page);
  const panel = page.getByTestId("create-case-panel");
  await expect(panel).toContainText("Review gate");
  await expect(panel).not.toContainText("Disbursement gate");
});

test("the Overview lists the documents by applicant, property and case", async ({ page }) => {
  const api = withLapCase(new MockApi());
  await signedIn(page, api);
  await page.goto(`/appraisals/${LAP_CASE}`);
  await page.getByTestId("journey-folded").locator("summary").click();
  const sections = page.getByTestId("document-status-section");
  await expect(sections).toHaveCount(4);
  expect(
    await sections.evaluateAll((els) => els.map((el) => el.getAttribute("data-section"))),
  ).toEqual(LAP_GROUPS);
});

test.describe("at phone width", () => {
  test.use({ viewport: { width: 400, height: 860 }, isMobile: true, hasTouch: true });

  test("the grouped checklist and its folded list fit a phone", async ({ page }) => {
    await openReadiness(page);
    await page.getByTestId("not-applicable").locator("summary").click();
    expect(await scrollsSideways(page)).toBe(false);
    await expect(item(page, "lap_itr:a1").getByTestId("item-stage")).toBeVisible();
  });
});
