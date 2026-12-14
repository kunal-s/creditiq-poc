// F-09.11: every document type made on an appraisal is also saved for every appraisal of its
// product, by the engine as it makes the type: no box to tick, no separate step, and no person
// stored with it. A saved type is offered on the Files row of the product's other appraisals under
// "User-defined types", and taking it makes the appraisal's own type, which is then assigned as any
// type made for the appraisal; the New document type dialog offers a saved name instead of saving
// it twice; Administration lists the saved types by product with the file each was first made from
// (when made on a document) and the date each was saved.
import { expect, test, type Page } from "@playwright/test";
import type { UserDocumentType } from "../src/api/types";
import { ADMIN, DOCUMENTS, KESTREL, REVIEW, SAFFRON } from "./fixtures/data";
import { LAP_CASE, withLapCase } from "./fixtures/lapChecklist";
import { MockApi, signedIn } from "./support/api";
import { dialogsCut, overflow } from "./support/layout";

const UNCLASSIFIED = DOCUMENTS.find((d) => d.id === "doc-unc")!;
const TYPE_ITEM = REVIEW.find((r) => r.id === "r-type")!;

/** Kestrel's unclassified document and its type item, on another appraisal. */
function withUnclassified(api: MockApi, caseId: string) {
  const id = `doc-unc-${caseId}`;
  api.documents.set(caseId, [{ ...UNCLASSIFIED, id, case_id: caseId }]);
  api.files.set(
    caseId,
    (api.files.get(KESTREL) ?? [])
      .filter((f) => f.id === UNCLASSIFIED.file_id)
      .map((f) => ({ ...f, case_id: caseId })),
  );
  api.review.push({ ...TYPE_ITEM, id: `r-type-${caseId}`, case_id: caseId, ref: `document:${id}` });
  return api;
}

const row = (page: Page, caseId: string) =>
  page
    .getByTestId("section-files")
    .locator(`[data-document-id="${caseId === KESTREL ? "doc-unc" : `doc-unc-${caseId}`}"]`);

const userGroup = (page: Page, caseId: string) =>
  row(page, caseId).locator('[data-testid="assign-choose"] optgroup[label="User-defined types"]');

function saved(
  id: string,
  name: string,
  product: string,
  extra: Partial<UserDocumentType> = {},
): UserDocumentType {
  return {
    id,
    product,
    name,
    description: null,
    fields: [],
    saved_at: "2026-09-29T10:00:00Z",
    ...extra,
  };
}

test("a type made on the Files page is saved for the product and offered on another business banking appraisal", async ({
  page,
}) => {
  const api = withUnclassified(new MockApi(), SAFFRON);
  await signedIn(page, api);
  await page.goto(`/appraisals/${KESTREL}/documents`);
  await row(page, KESTREL).getByTestId("assign-new").click();
  const dialog = page.getByTestId("new-type-dialog");
  // Nothing to tick: the dialog says the type is saved for the product as well.
  await expect(dialog.getByRole("checkbox")).toHaveCount(0);
  await expect(dialog.getByTestId("new-type-also-saved")).toHaveText(
    "It is also saved for the other business banking appraisals, under User-defined types.",
  );
  await dialog.getByTestId("new-type-name").fill("Shop and establishment certificate");
  await dialog.getByTestId("new-type-add-field").click();
  await dialog.getByTestId("new-type-field").fill("Registration number");
  await dialog.getByTestId("new-type-create").click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText("Assigned as Shop and establishment certificate")).toBeVisible();

  // Made and assigned; the engine saved it as it made it, with no call of the screen's.
  const posts = api.calls
    .map((c) => c.key)
    .filter((k) => k.startsWith("POST") && /document-types|decision/.test(k));
  expect(posts).toEqual([
    `POST /api/cases/${KESTREL}/document-types`,
    "POST /api/review/r-type/decision",
  ]);
  // Saved with the name of the file it was made on: the file's own, not the archive it came in.
  expect(api.userTypes).toEqual([
    saved("UDT-1", "Shop and establishment certificate", "bbg", {
      made_from_file: "merged_docs.pdf",
      fields: [{ name: "registration_number", hint: null }],
    }),
  ]);

  await page.goto(`/appraisals/${SAFFRON}/documents`);
  await expect(userGroup(page, SAFFRON).locator("option")).toHaveText([
    "Shop and establishment certificate",
  ]);
});

test("a saved type chosen on the row is taken onto the appraisal, then assigned", async ({
  page,
}) => {
  const api = withUnclassified(new MockApi(), SAFFRON);
  api.userTypes = [
    saved("UDT-1", "Rent agreement", "bbg", { fields: [{ name: "monthly_rent", hint: null }] }),
  ];
  await signedIn(page, api);
  await page.goto(`/appraisals/${SAFFRON}/documents`);
  const choose = row(page, SAFFRON).getByTestId("assign-choose");
  await expect(userGroup(page, SAFFRON).locator("option")).toHaveText(["Rent agreement"]);
  // Before the published list (the appraisal has no type of its own yet).
  const groups = await choose
    .locator("optgroup")
    .evaluateAll((all) => all.map((g) => g.getAttribute("label")));
  expect(groups).toEqual(["User-defined types", "Published types"]);
  await choose.selectOption("udt:UDT-1");
  await row(page, SAFFRON).getByTestId("assign-chosen").click();
  await expect(page.getByText("Assigned as Rent agreement")).toBeVisible();

  expect(api.called("POST", `/api/cases/${SAFFRON}/user-document-types/UDT-1/use`)).toHaveLength(1);
  const [assigned] = api.called("POST", `/api/review/r-type-${SAFFRON}/decision`);
  expect(assigned?.body).toEqual({ decision: "assign", value: "CDT-1", reason: null });
  expect(api.caseTypes.get(SAFFRON)?.map((c) => [c.name, c.fields])).toEqual([
    ["Rent agreement", [{ name: "monthly_rent", hint: null }]],
  ]);
  // Taking a saved type saves nothing new.
  expect(api.userTypes).toHaveLength(1);
});

test("a saved type the appraisal has already is offered once, as the appraisal's own", async ({
  page,
}) => {
  const api = new MockApi();
  api.userTypes = [saved("UDT-1", "Rent agreement", "bbg"), saved("UDT-2", "Trade licence", "bbg")];
  api.caseTypes.set(KESTREL, [
    {
      id: "CDT-9",
      case_id: KESTREL,
      name: "Rent  AGREEMENT",
      description: null,
      fields: [],
      replaces: null,
      made_by: "u",
      made_at: "2026-09-29T10:00:00Z",
      mappings: [],
    },
  ]);
  await signedIn(page, api);
  await page.goto(`/appraisals/${KESTREL}/documents`);
  const choose = row(page, KESTREL).getByTestId("assign-choose");
  await expect(userGroup(page, KESTREL).locator("option")).toHaveText(["Trade licence"]);
  await expect(choose.locator("optgroup")).toHaveCount(3);
  const groups = await choose
    .locator("optgroup")
    .evaluateAll((all) => all.map((g) => g.getAttribute("label")));
  expect(groups).toEqual(["Made for this appraisal", "User-defined types", "Published types"]);
});

test("a type made on a loan against property appraisal is not offered on business banking", async ({
  page,
}) => {
  const api = withUnclassified(withLapCase(new MockApi()), LAP_CASE);
  api.userTypes = [saved("UDT-1", "Trade licence", "bbg")];
  await signedIn(page, api);
  await page.goto(`/appraisals/${LAP_CASE}/documents`);
  await row(page, LAP_CASE).getByTestId("assign-new").click();
  const dialog = page.getByTestId("new-type-dialog");
  await expect(dialog.getByTestId("new-type-also-saved")).toHaveText(
    "It is also saved for the other loan against property appraisals, under User-defined types.",
  );
  await dialog.getByTestId("new-type-name").fill("Sale agreement");
  await dialog.getByTestId("new-type-create").click();
  await expect(dialog).toHaveCount(0);
  expect(api.userTypes.map((u) => [u.product, u.name])).toEqual([
    ["bbg", "Trade licence"],
    ["lap", "Sale agreement"],
  ]);

  await page.goto(`/appraisals/${KESTREL}/documents`);
  await expect(userGroup(page, KESTREL).locator("option")).toHaveText(["Trade licence"]);
});

test("typing a saved name offers it, and using it assigns it", async ({ page }) => {
  const api = new MockApi();
  api.userTypes = [saved("UDT-1", "Rent agreement", "bbg")];
  await signedIn(page, api);
  await page.goto(`/appraisals/${KESTREL}/documents`);
  await row(page, KESTREL).getByTestId("assign-new").click();
  const dialog = page.getByTestId("new-type-dialog");
  await dialog.getByTestId("new-type-name").fill("Rent");
  await expect(dialog.getByTestId("new-type-saved-match")).toHaveCount(0);
  await expect(dialog.getByTestId("new-type-also-saved")).toBeVisible();
  await dialog.getByTestId("new-type-name").fill("  rent   AGREEMENT ");
  await expect(dialog.getByTestId("new-type-saved-match")).toHaveText(
    /A user-defined type with this name is saved\./,
  );
  // It would not be saved twice: the line about saving gives way to the saved type.
  await expect(dialog.getByTestId("new-type-also-saved")).toHaveCount(0);
  await dialog.getByTestId("new-type-use-saved").click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText("Assigned as Rent agreement")).toBeVisible();
  expect(api.called("POST", `/api/cases/${KESTREL}/user-document-types/UDT-1/use`)).toHaveLength(1);
  expect(api.called("POST", `/api/cases/${KESTREL}/document-types`)).toHaveLength(0);
  const [assigned] = api.called("POST", "/api/review/r-type/decision");
  expect(assigned?.body).toEqual({ decision: "assign", value: "CDT-1", reason: null });
});

test("a saved name made anyway is made for the appraisal and not saved twice", async ({ page }) => {
  const api = new MockApi();
  api.userTypes = [saved("UDT-1", "Trade licence", "bbg")];
  await signedIn(page, api);
  await page.goto(`/appraisals/${KESTREL}/documents`);
  await row(page, KESTREL).getByTestId("assign-new").click();
  const dialog = page.getByTestId("new-type-dialog");
  await dialog.getByTestId("new-type-name").fill("Trade licence");
  await expect(dialog.getByTestId("new-type-saved-match")).toBeVisible();
  await dialog.getByTestId("new-type-create").click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText("Assigned as Trade licence")).toBeVisible();
  expect(api.caseTypes.get(KESTREL)?.map((c) => c.name)).toEqual(["Trade licence"]);
  expect(api.userTypes).toEqual([saved("UDT-1", "Trade licence", "bbg")]);
});

test("Administration lists the saved types under their product, with the file first made from and the date only", async ({
  page,
}) => {
  const api = new MockApi();
  api.userTypes = [
    saved("UDT-1", "Rent agreement", "bbg", {
      description: "Lease of the factory premises",
      made_from_file: "lease_deed_2025.pdf",
      fields: [{ name: "monthly_rent", hint: null }],
    }),
    saved("UDT-2", "Sale agreement", "lap"),
  ];
  await signedIn(page, api, ADMIN);
  await page.goto("/admin/document-types");
  const panel = page.getByTestId("admin-user-types");
  await expect(panel).toContainText("User-defined types");
  const bbg = panel.locator('[data-testid="admin-user-type-product"][data-product="bbg"]');
  const lap = panel.locator('[data-testid="admin-user-type-product"][data-product="lap"]');
  await expect(bbg).toContainText("Business banking");
  await expect(bbg.getByTestId("admin-user-type")).toHaveCount(1);
  await expect(bbg).toContainText("Rent agreement");
  await expect(bbg).toContainText("Lease of the factory premises");
  await expect(bbg).toContainText("Fields: monthly rent");
  await expect(bbg.getByTestId("admin-user-type-file")).toHaveText(
    "First made from lease_deed_2025.pdf",
  );
  await expect(bbg).toContainText(/Saved on \S/);
  await expect(lap).toContainText("Loan against property");
  await expect(lap).toContainText("Sale agreement");
  await expect(lap).toContainText("Fields proposed by the model when none are named");
  // Made without a document (or saved before the file was kept): no file line.
  await expect(lap.getByTestId("admin-user-type-file")).toHaveCount(0);
  await expect(lap).toContainText(/Saved on \S/);
  await expect(panel).not.toContainText("Saved by");
});

test("Administration says when no type has been saved", async ({ page }) => {
  const api = new MockApi();
  await signedIn(page, api, ADMIN);
  await page.goto("/admin/document-types");
  await expect(page.getByTestId("admin-user-types-empty")).toHaveText(
    "No document types have been saved from appraisals.",
  );
});

test("at phone width the row's list and the dialog fit without sideways scroll", async ({
  page,
}) => {
  await page.setViewportSize({ width: 400, height: 860 });
  const api = new MockApi();
  api.userTypes = [saved("UDT-1", "Shop and establishment registration certificate", "bbg")];
  await signedIn(page, api);
  await page.goto(`/appraisals/${KESTREL}/documents`);
  await expect(userGroup(page, KESTREL).locator("option")).toHaveCount(1);
  const choose = row(page, KESTREL).getByTestId("assign-choose");
  const right = await choose.evaluate((el) => el.getBoundingClientRect().right);
  expect(right).toBeLessThanOrEqual(400);
  expect((await overflow(page)).page).toBeLessThanOrEqual(0);

  await row(page, KESTREL).getByTestId("assign-new").click();
  const dialog = page.getByTestId("new-type-dialog");
  await dialog.getByTestId("new-type-name").fill("Shop and establishment registration certificate");
  await expect(dialog.getByTestId("new-type-use-saved")).toBeVisible();
  await dialog.getByTestId("new-type-name").fill("Trade licence");
  await expect(dialog.getByTestId("new-type-also-saved")).toBeVisible();
  const found = await overflow(page);
  expect(found.offenders, "something sticks out past the screen edge").toEqual([]);
  expect(found.page).toBeLessThanOrEqual(0);
  expect(await dialogsCut(page), "the dialog runs past the bottom of the screen").toEqual([]);
  const width = await dialog.evaluate((el) => el.scrollWidth - el.clientWidth);
  expect(width).toBeLessThanOrEqual(0);
});
