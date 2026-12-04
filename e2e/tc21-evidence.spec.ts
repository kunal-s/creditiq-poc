// TC-21 (C7): clicking a value opens its source page with the region
// highlighted, the document type, file name, page, grade, confidence and
// method; a correction shows both values (FRD F-16, F-17).
import { expect, test } from "@playwright/test";
import { KESTREL } from "./fixtures/data";
import { MockApi, signedIn } from "./support/api";

test("TC-21: a value opens its evidence page", async ({ page }) => {
  const api = new MockApi();
  await signedIn(page, api);
  await page.goto(`/appraisals/${KESTREL}/extraction`);

  const value = page.locator('[data-testid="field-value"][data-field="monthly[2].credits"]');
  await expect(value).toHaveText("41,02,300");
  await value.click();

  const viewer = page.getByTestId("evidence-viewer");
  await expect(viewer).toBeVisible();
  await expect(page.getByTestId("viewer-type")).toHaveText("Bank statement");
  await expect(page.getByTestId("viewer-file")).toHaveText("merged_docs.pdf · p3–9");
  await expect(page.getByTestId("viewer-page")).toHaveText("Page 7 · pages 3–9");
  await expect(page.getByTestId("viewer-value")).toHaveText("41,02,300");
  await expect(viewer).toContainText("Confidence 62%");
  await expect(viewer).toContainText("Method Read from the page text");
  await expect(viewer).toContainText("Readable");
  // Every page of the document in one column, the evidence page with its region.
  const evidencePage = viewer.locator('[data-testid="viewer-page-slot"][data-page="7"]');
  await expect(evidencePage.getByTestId("viewer-image")).toBeVisible();
  await expect(evidencePage.getByTestId("viewer-bbox")).toBeVisible();
  await expect(viewer.getByTestId("viewer-page-slot")).toHaveCount(7);
  expect(api.called("GET", `/api/cases/${KESTREL}/documents/doc-bank/pages/7`)).toHaveLength(1);

  // Previous and next page scroll the column; the region stays on its own page.
  await page.getByRole("button", { name: "Next page" }).click();
  await expect(page.getByTestId("viewer-page")).toHaveText("Page 8 · pages 3–9");
  await expect(viewer.getByTestId("viewer-bbox")).toHaveCount(1);
  await page.getByRole("button", { name: "Back to page 7" }).click();
  await expect(page.getByTestId("viewer-page")).toHaveText("Page 7 · pages 3–9");
  await page.keyboard.press("Escape");
  await expect(viewer).toHaveCount(0);
});

test("TC-21: every field carries a confidence and a page link; corrections show both values", async ({
  page,
}) => {
  const api = new MockApi();
  await signedIn(page, api);
  await page.goto(`/appraisals/${KESTREL}/extraction`);
  const fields = page.getByTestId("section-fields");
  // The page opens on what needs checking; ask for every field.
  await fields.getByRole("button", { name: "All fields" }).click();

  const rows = fields.getByTestId("field-row");
  // A field the document does not carry is listed only when asked for.
  await expect(rows).toHaveCount(3);
  await fields.getByTestId("field-missing-toggle").click();
  await expect(rows).toHaveCount(4);
  // The two monthly cells sit in one table, not in rows of their own; a table with a cell to
  // check opens by itself.
  await expect(fields.getByTestId("field-table-row")).toHaveCount(2);
  // Every extracted (non-missing) value is a link to its page with a confidence.
  await expect(fields.getByTestId("field-value")).toHaveCount(5);
  await expect(fields.getByTestId("confidence")).toHaveCount(0);
  // One average per document, in its card's header (its lowest value on hover).
  const groups = fields.getByTestId("field-group");
  await expect(groups.first()).toBeVisible();
  await expect(fields.getByTestId("average-confidence")).toHaveCount(await groups.count());
  await expect(groups.first().getByTestId("average-confidence")).toHaveCount(1);

  const corrected = page.locator('[data-testid="field-value"][data-field="monthly[1].credits"]');
  await expect(corrected).toContainText("39,85,000");
  await expect(corrected.getByTestId("system-value")).toHaveText("38,95,000");

  // The average sits in each document's header, with that document's lowest value on hover.
  const firstValues = await groups.first().getByTestId("field-value").count();
  await expect(groups.first().getByTestId("average-confidence")).toHaveAttribute(
    "title",
    new RegExp(`lowest of ${firstValues}$`),
  );

  // The same correction in the review queue, both values shown.
  await page.goto("/review");
  await page.getByLabel("Show decided").check();
  await expect(page.getByTestId("both-values")).toHaveText(
    "System 38,95,000 · corrected 39,85,000",
  );
});

test("TC-21: checklist evidence opens the document", async ({ page }) => {
  const api = new MockApi();
  await signedIn(page, api);
  await page.goto(`/appraisals/${KESTREL}/completeness`);
  await page.locator('[data-item="gst_returns"]').getByRole("button").first().click();
  await page.getByTestId("linked-document").click();
  await expect(page.getByTestId("viewer-type")).toHaveText("GST registration");
  await expect(page.getByTestId("viewer-page")).toHaveText("Page 1 · pages 1–2");
});
