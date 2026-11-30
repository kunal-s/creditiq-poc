// A loan against property case after creation: the tabs it shows (TC-L12), its applicants and
// properties on the Overview and the changes made from there (TC-L22), and an owner who is not an
// applicant (TC-L23). Business banking's tabs are held by the other specs, unchanged. The mock
// engine stands in for the engine; its own rules are tested in tests/test_lap_edit.py,
// tests/test_lap_tabs.py and tests/test_lap_owner_rule.py. Every name here is fictional.
import { expect, test, type Page } from "@playwright/test";
import { KESTREL, MANAGER } from "./fixtures/data";
import { LAP_CASE, withLapOverview } from "./fixtures/lapCase";
import { MockApi, scrollsSideways, signedIn } from "./support/api";

async function open(page: Page, path = ""): Promise<MockApi> {
  const api = withLapOverview(new MockApi());
  await signedIn(page, api);
  await page.goto(`/appraisals/${LAP_CASE}${path}`);
  return api;
}

const applicant = (page: Page, key: string) =>
  page.locator(`[data-testid="lap-applicant"][data-key="${key}"]`);
const property = (page: Page, key: string) =>
  page.locator(`[data-testid="lap-property"][data-key="${key}"]`);

// --- TC-L12: the tabs of a product ---

test("TC-L12: a LAP case shows only its own tabs", async ({ page }) => {
  await open(page);
  const strip = page.getByTestId("stage-progress");
  await expect(strip).toBeVisible();
  const shown = await strip.locator("a, span[aria-disabled]").allInnerTexts();
  expect(shown.map((s) => s.trim())).toEqual([
    "Overview",
    "Files",
    "Extracted data",
    "Identity",
    "Document readiness",
  ]);
  for (const hidden of ["cross_verification", "policy", "outputs"]) {
    await expect(page.getByTestId(`stage-${hidden}`)).toHaveCount(0);
  }
  await expect(page.getByTestId("step-group-assessment")).toHaveCount(0);
  await expect(page.getByTestId("step-group-memo")).toHaveCount(0);
});

test("TC-L12: the progress lists no step of a hidden tab", async ({ page }) => {
  await open(page);
  const rows = page.getByTestId("case-progress-row");
  const keys = await rows.evaluateAll((els) => els.map((el) => el.getAttribute("data-row")));
  expect(keys.every((k) => ["completeness", "documents", "extraction"].includes(k ?? ""))).toBe(
    true,
  );
  await expect(page.getByTestId("case-progress")).not.toContainText("Cross-verification");
  await expect(page.getByTestId("case-progress")).not.toContainText("Outputs");
});

for (const path of ["cross-verification", "policy", "outputs", "rating", "submission"]) {
  test(`TC-L12: opening ${path} on a LAP case says the step is not used`, async ({ page }) => {
    await open(page, `/${path}`);
    const notUsed = page.getByTestId("tab-not-used");
    await expect(notUsed).toBeVisible();
    await expect(notUsed).toContainText("This step is not used for this product");
    await page.getByTestId("tab-not-used-open").click();
    await expect(page).toHaveURL(new RegExp(`/appraisals/${LAP_CASE}$`));
    await expect(page.getByTestId("lap-case-block")).toBeVisible();
  });
}

test("TC-L12: a LAP case's last step has no next step to send the person to", async ({ page }) => {
  await open(page, "/completeness");
  await expect(page.getByTestId("next-step")).toBeVisible();
  await expect(page.getByTestId("next-step-link")).toHaveCount(0);
});

test("TC-L12: the next step after the files stays inside the product's tabs", async ({ page }) => {
  await open(page, "/extraction");
  await expect(page.getByTestId("next-step-link")).toHaveAttribute("data-to", "identity");
});

test("TC-L12: a business banking case still shows every tab", async ({ page }) => {
  const api = new MockApi();
  await signedIn(page, api);
  await page.goto(`/appraisals/${KESTREL}`);
  for (const stage of ["documents", "extraction", "completeness", "cross_verification", "policy"]) {
    await expect(page.getByTestId(`stage-${stage}`)).toBeVisible();
  }
  await expect(page.getByTestId("stage-outputs")).toBeVisible();
  await expect(page.getByTestId("lap-case-block")).toHaveCount(0);
});

// --- The applicants and properties on the Overview ---

test("the Overview lists each applicant and each property from the case's own form", async ({
  page,
}) => {
  await open(page);
  const nisha = applicant(page, "a1");
  await expect(nisha.getByTestId("lap-applicant-role")).toHaveText("Applicant");
  await expect(nisha.getByTestId("lap-applicant-profile")).toHaveText(
    "Self-employed non-professional",
  );
  await expect(nisha.getByTestId("lap-applicant-pan")).toHaveText("AB******4F");
  await expect(nisha.getByTestId("lap-applicant-other-income")).toHaveText("Rental");
  await expect(applicant(page, "a2").getByTestId("lap-applicant-other-income")).toHaveText(
    "Not given",
  );
  const flat = property(page, "p1");
  await expect(flat.getByTestId("lap-property-address")).toHaveText("Pune 411038");
  await expect(flat.getByTestId("lap-property-type")).toHaveText("Residential flat");
  await expect(flat.getByTestId("lap-property-occupancy")).toHaveText("Self-occupied residence");
  await expect(flat.getByTestId("lap-property-value")).toHaveText("INR 1.50 cr");
  await expect(flat.getByTestId("lap-property-owners")).toHaveText("Nisha Kale, Vikram Kale");
  await expect(flat.getByTestId("lap-property-other-owners")).toHaveText("Ramesh Kale");
  await expect(page.getByTestId("lap-case-type")).toHaveText("BT plus top-up");
});

test("a role without the permission to change a case sees the block without the buttons", async ({
  page,
}) => {
  const api = withLapOverview(new MockApi());
  await signedIn(page, api, MANAGER);
  await page.goto(`/appraisals/${LAP_CASE}`);
  await expect(applicant(page, "a1")).toBeVisible();
  await expect(page.getByTestId("lap-change-applicant")).toHaveCount(0);
  await expect(page.getByTestId("lap-add-applicant")).toHaveCount(0);
  await expect(page.getByTestId("lap-change-case-type")).toHaveCount(0);
});

// --- TC-L22: changes after creation ---

test("TC-L22: changing an applicant's profile asks for a reason and is sent with it", async ({
  page,
}) => {
  const api = await open(page);
  await applicant(page, "a2").getByTestId("lap-change-applicant").click();
  const dialog = page.getByTestId("lap-edit-dialog");
  await expect(dialog).toBeVisible();
  const save = dialog.getByTestId("lap-edit-save");
  await dialog.locator("select").nth(1).selectOption("sep");
  await expect(save).toBeDisabled();
  await dialog.getByTestId("lap-edit-reason").fill("Customer confirmed a professional practice");
  await expect(save).toBeEnabled();
  await save.click();
  await expect(dialog).toHaveCount(0);
  await expect(applicant(page, "a2").getByTestId("lap-applicant-profile")).toHaveText(
    "Self-employed professional",
  );
  const sent = api.called("PUT", `/api/lap/cases/${LAP_CASE}/applicants/a2`);
  expect(sent).toHaveLength(1);
  expect(sent[0]?.body).toMatchObject({
    reason: "Customer confirmed a professional practice",
    values: { name: "Vikram Kale", role: "co_applicant", profile: "sep" },
  });
  // The checklist is read again after a change.
  expect(api.called("GET", `/api/cases/${LAP_CASE}/checklist`).length).toBeGreaterThan(1);
});

test("TC-L22: other income and the role can be changed", async ({ page }) => {
  const api = await open(page);
  await applicant(page, "a2").getByTestId("lap-change-applicant").click();
  const dialog = page.getByTestId("lap-edit-dialog");
  await dialog.getByTestId("choice-agricultural").click();
  await dialog.locator("select").first().selectOption("guarantor");
  await dialog.getByTestId("lap-edit-reason").fill("Now stands as guarantor");
  await dialog.getByTestId("lap-edit-save").click();
  await expect(applicant(page, "a2").getByTestId("lap-applicant-role")).toHaveText("Guarantor");
  await expect(applicant(page, "a2").getByTestId("lap-applicant-other-income")).toHaveText(
    "Agricultural",
  );
  expect(api.lapChanges.at(-1)?.reason).toBe("Now stands as guarantor");
});

test("TC-L22: the engine's refusal is listed and the dialog stays open", async ({ page }) => {
  const api = await open(page);
  await applicant(page, "a2").getByTestId("lap-change-applicant").click();
  const dialog = page.getByTestId("lap-edit-dialog");
  await dialog.getByTestId("field-pan").locator("input").fill("NOTAPAN");
  await dialog.getByTestId("lap-edit-reason").fill("Corrected from the card");
  await dialog.getByTestId("lap-edit-save").click();
  await expect(dialog.getByTestId("lap-edit-error")).toContainText("PAN is not a valid PAN");
  await expect(dialog).toBeVisible();
  expect(api.lapChanges).toHaveLength(0);
});

test("TC-L22: a co-applicant is added and takes the next key", async ({ page }) => {
  const api = await open(page);
  await page.getByTestId("lap-add-applicant").click();
  const dialog = page.getByTestId("lap-edit-dialog");
  const save = dialog.getByTestId("lap-edit-save");
  await dialog.getByTestId("field-name").locator("input").fill("Ravi Kale");
  await dialog.getByTestId("field-role").locator("select").selectOption("guarantor");
  await dialog.getByTestId("lap-edit-reason").fill("Guarantor asked for by the bank");
  await save.click();
  await expect(applicant(page, "a3").getByTestId("lap-applicant-role")).toHaveText("Guarantor");
  await expect(applicant(page, "a3")).toContainText("Ravi Kale");
  expect(api.lapChanges.at(-1)).toMatchObject({ kind: "add", key: "a3" });
});

test("TC-L22: the add form asks for what the form asks for before it can be saved", async ({
  page,
}) => {
  await open(page);
  await page.getByTestId("lap-add-applicant").click();
  const dialog = page.getByTestId("lap-edit-dialog");
  await dialog.getByTestId("lap-edit-reason").fill("Reason given");
  await expect(dialog.getByTestId("lap-edit-save")).toBeDisabled();
  await dialog.getByTestId("field-name").locator("input").fill("Ravi Kale");
  await expect(dialog.getByTestId("lap-edit-save")).toBeDisabled();
  await dialog.getByTestId("field-role").locator("select").selectOption("co_applicant");
  await expect(dialog.getByTestId("lap-edit-save")).toBeEnabled();
});

test("TC-L22: a non-main applicant is removed with a reason; the main one has no Remove", async ({
  page,
}) => {
  const api = await open(page);
  await expect(applicant(page, "a1").getByTestId("lap-remove-applicant")).toHaveCount(0);
  await applicant(page, "a2").getByTestId("lap-remove-applicant").click();
  const dialog = page.getByTestId("lap-edit-dialog");
  await expect(dialog).toContainText("Documents already received stay on the appraisal");
  await expect(dialog.getByTestId("lap-edit-save")).toBeDisabled();
  await dialog.getByTestId("lap-edit-reason").fill("No longer a co-applicant");
  await dialog.getByTestId("lap-edit-save").click();
  await expect(applicant(page, "a2")).toHaveCount(0);
  await expect(property(page, "p1").getByTestId("lap-property-owners")).toHaveText("Nisha Kale");
  expect(api.lapChanges.at(-1)).toMatchObject({ kind: "remove", key: "a2" });
});

test("TC-L22: a property's values and owners are changed", async ({ page }) => {
  const api = await open(page);
  await property(page, "p1").getByTestId("lap-change-property").click();
  const dialog = page.getByTestId("lap-edit-dialog");
  await dialog.getByTestId("field-property_type").locator("select").selectOption("commercial_shop");
  await dialog.getByTestId("owner-a2").click();
  await dialog.getByTestId("lap-edit-reason").fill("Valuation report shows a shop");
  await dialog.getByTestId("lap-edit-save").click();
  const flat = property(page, "p1");
  await expect(flat.getByTestId("lap-property-type")).toHaveText("Commercial shop");
  await expect(flat.getByTestId("lap-property-owners")).toHaveText("Nisha Kale");
  expect(api.lapChanges.at(-1)).toMatchObject({ kind: "property", key: "p1" });
});

test("TC-L22: the case type is changed with a reason", async ({ page }) => {
  const api = await open(page);
  await page.getByTestId("lap-change-case-type").click();
  const dialog = page.getByTestId("lap-edit-dialog");
  await dialog.getByTestId("field-case_type").locator("select").selectOption("fresh");
  await dialog.getByTestId("lap-edit-reason").fill("The existing loan is not being taken over");
  await dialog.getByTestId("lap-edit-save").click();
  await expect(page.getByTestId("lap-case-type")).toHaveText("Fresh");
  expect(api.lapChanges.at(-1)).toMatchObject({ kind: "loan" });
});

// --- TC-L23: an owner who is not an applicant ---

test("TC-L23: owners who are not applicants are named on the property and kept", async ({
  page,
}) => {
  const api = await open(page);
  await property(page, "p1").getByTestId("lap-change-property").click();
  const dialog = page.getByTestId("lap-edit-dialog");
  const names = dialog.getByTestId("field-other_owners");
  await expect(names).toContainText("asked to join the application as a co-applicant");
  await names.getByTestId("names-input").fill("Sunita Kale");
  await names.getByTestId("names-input").press("Enter");
  await expect(names.getByTestId("name-2")).toHaveAttribute("data-name", "Sunita Kale");
  // The same person is not added twice.
  await names.getByTestId("names-input").fill("sunita kale");
  await expect(names.getByTestId("names-add")).toBeDisabled();
  await names.getByTestId("name-1").getByTestId("name-remove").click();
  await dialog.getByTestId("lap-edit-reason").fill("Owners as per the title deed");
  await dialog.getByTestId("lap-edit-save").click();
  await expect(property(page, "p1").getByTestId("lap-property-other-owners")).toHaveText(
    "Sunita Kale",
  );
  expect(api.lapChanges.at(-1)?.values).toMatchObject({ other_owners: ["Sunita Kale"] });
});

// --- Phones ---

test.describe("at phone width", () => {
  test.use({ viewport: { width: 400, height: 860 }, isMobile: true, hasTouch: true });

  test("the applicants, properties and the change box fit a phone", async ({ page }) => {
    await open(page);
    await expect(applicant(page, "a2")).toBeVisible();
    expect(await scrollsSideways(page)).toBe(false);
    await applicant(page, "a2").getByTestId("lap-change-applicant").click();
    await expect(page.getByTestId("lap-edit-dialog")).toBeVisible();
    expect(await scrollsSideways(page)).toBe(false);
  });
});
