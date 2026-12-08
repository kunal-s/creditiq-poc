// LAP intake (TC-L01, TC-L03 to TC-L09): New appraisal offers the products; a loan against
// property is created from its own form, drawn from the engine's form, with what is still needed
// listed beside Create. Fields appear as the form's conditions say and hidden values are never
// sent. Every name here is fictional.
import { expect, test, type Locator, type Page } from "@playwright/test";
import type { LapCaseCreate } from "../src/api/types";
import { KESTREL } from "./fixtures/data";
import { MockApi, scrollsSideways, signedIn } from "./support/api";

const LAP = "/appraisals/new/lap";
const FILE = {
  name: "sale-deed.pdf",
  mimeType: "application/pdf",
  buffer: Buffer.from("%PDF-1.7"),
};

async function openLap(page: Page, api = new MockApi()): Promise<MockApi> {
  await signedIn(page, api);
  await page.goto(LAP);
  await expect(page.getByTestId("lap-form")).toBeVisible();
  return api;
}

const loan = (page: Page) => page.getByTestId("section-loan");
const applicant = (page: Page, n: number) =>
  page.locator(`[data-testid="row-applicants"][data-row="${n}"]`);
const property = (page: Page, n: number) =>
  page.locator(`[data-testid="row-properties"][data-row="${n}"]`);
const input = (scope: Locator, id: string) => scope.getByTestId(`field-${id}`).locator("input");
const select = (scope: Locator, id: string) => scope.getByTestId(`field-${id}`).locator("select");
const neededPaths = (page: Page) =>
  page
    .getByTestId("needed-item")
    .evaluateAll((items) => items.map((i) => i.getAttribute("data-path")));
const lastBody = (api: MockApi) =>
  api.called("POST", "/api/lap/cases").slice(-1)[0]!.body as LapCaseCreate;

/** The values a case cannot be created without (config/lap_intake.yaml `required`), and one file. */
async function fillMinimum(page: Page) {
  await select(loan(page), "case_type").selectOption("fresh");
  await input(loan(page), "loan_amount_inr").fill("7500000");
  await input(loan(page), "tenor_months").fill("180");
  await select(loan(page), "end_use").selectOption("business_expansion");
  await input(applicant(page, 1), "name").fill("Anaya Vartak");
  await select(applicant(page, 1), "profile").selectOption("salaried");
  await applicant(page, 1).getByTestId("field-form60").locator("input").check();
  await input(property(page, 1), "city").fill("Pune");
  await select(property(page, 1), "property_type").selectOption("residential_flat");
  await property(page, 1).getByTestId("owner-a1").click();
  await page.getByTestId("upload-input").setInputFiles(FILE);
}

test("TC-L01: New appraisal opens on business banking with the product switch; LAP has its own form", async ({
  page,
}) => {
  const api = new MockApi();
  await signedIn(page, api);
  await page.goto("/appraisals/new");

  // Business banking is chosen and its start is as before.
  const products = page.getByTestId("product-switch");
  await expect(products.getByTestId("product-bbg")).toHaveAttribute("aria-current", "page");
  await expect(products.getByTestId("product-lap")).toHaveText("Loan against property");
  await expect(products.getByTestId("product-lap")).not.toHaveAttribute("aria-current", "page");
  await expect(page.getByTestId("message-input")).toBeVisible();
  await expect(page.getByTestId("channel-email")).toBeVisible();
  await expect(page.getByTestId("recent-borrowers")).toBeVisible();

  await products.getByTestId("product-lap").click();
  await expect(page).toHaveURL(/\/appraisals\/new\/lap$/);
  await expect(page.getByTestId("lap-form")).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("New appraisal");
  await expect(page.getByTestId("product-lap")).toHaveAttribute("aria-current", "page");
  for (const id of ["loan", "applicants", "properties", "files"]) {
    await expect(page.getByTestId(`section-${id}`)).toBeVisible();
  }
  // No list of documents: it is made once the case exists.
  await expect(page.getByTestId("documents-needed")).toHaveCount(0);
  await expect(page.getByText(/Will need \d+ documents/)).toHaveCount(0);
  // The main applicant is the first row, fixed; the branch is the user's own.
  await expect(applicant(page, 1).getByTestId("row-title")).toHaveText(
    "Applicant 1 · Main applicant",
  );
  await expect(applicant(page, 1).getByTestId("role-fixed")).toHaveText("Applicant");
  await expect(applicant(page, 1).getByTestId("remove-row")).toHaveCount(0);
  await expect(select(loan(page), "branch")).toHaveValue("mumbai_hub");
  expect(api.called("GET", "/api/lap/form")).toHaveLength(1);

  // Back to business banking: the proposal's product choice still offers business banking only,
  // and the switch goes once a message has been read.
  await page.getByTestId("product-bbg").click();
  await expect(page).toHaveURL(/\/appraisals\/new$/);
  await page.getByTestId("message-input").fill("Kestrel Polymers Pvt Ltd needs 50L cash credit.");
  await page.getByRole("button", { name: "Read the message" }).click();
  await expect(page.getByTestId("message-view")).toBeVisible();
  const product = page.getByTestId("field-product").getByRole("combobox");
  await expect(product.locator("option")).toHaveText(["Business banking"]);
  await expect(page.getByTestId("product-switch")).toHaveCount(0);
});

test("TC-L03: the required values and one file are enough, and each of them is needed", async ({
  page,
}) => {
  const api = await openLap(page);
  const create = page.getByTestId("create-lap");
  await expect(create).toBeDisabled();
  expect(await neededPaths(page)).toEqual([
    "loan.case_type",
    "loan.loan_amount_inr",
    "loan.tenor_months",
    "loan.end_use",
    "applicants[0].name",
    "applicants[0].profile",
    "applicants[0].pan_or_form60",
    "properties[0].property_type",
    "properties[0].owners",
    "properties[0].city_or_pin",
    "files",
  ]);
  const needed = (path: string) => page.locator(`[data-testid="needed-item"][data-path="${path}"]`);
  await expect(needed("applicants[0].name")).toHaveText("Applicant 1 · Main applicant: Name");
  await expect(needed("properties[0].city_or_pin")).toHaveText("Property 1: City or PIN code");

  await fillMinimum(page);
  await expect(page.getByTestId("still-needed")).toHaveCount(0);
  await expect(page.getByTestId("nothing-needed")).toHaveText("Everything needed is filled in.");
  await expect(create).toBeEnabled();
  // The amount reads back in words.
  await expect(
    loan(page).getByTestId("field-loan_amount_inr").getByTestId("field-note"),
  ).toHaveText("INR 75.00 lakh");

  // Take each one away in turn: it is listed and Create waits.
  const takeAway: [string, () => Promise<unknown>, () => Promise<unknown>][] = [
    [
      "loan.case_type",
      () => select(loan(page), "case_type").selectOption(""),
      () => select(loan(page), "case_type").selectOption("fresh"),
    ],
    [
      "loan.loan_amount_inr",
      () => input(loan(page), "loan_amount_inr").fill(""),
      () => input(loan(page), "loan_amount_inr").fill("7500000"),
    ],
    [
      "loan.tenor_months",
      () => input(loan(page), "tenor_months").fill(""),
      () => input(loan(page), "tenor_months").fill("180"),
    ],
    [
      "loan.end_use",
      () => select(loan(page), "end_use").selectOption(""),
      () => select(loan(page), "end_use").selectOption("business_expansion"),
    ],
    [
      "applicants[0].name",
      () => input(applicant(page, 1), "name").fill(""),
      () => input(applicant(page, 1), "name").fill("Anaya Vartak"),
    ],
    [
      "applicants[0].profile",
      () => select(applicant(page, 1), "profile").selectOption(""),
      () => select(applicant(page, 1), "profile").selectOption("salaried"),
    ],
    [
      // A PAN or Form 60: either one is enough.
      "applicants[0].pan_or_form60",
      () => applicant(page, 1).getByTestId("field-form60").locator("input").uncheck(),
      () => input(applicant(page, 1), "pan").fill("ABCPV1234K"),
    ],
    [
      "properties[0].property_type",
      () => select(property(page, 1), "property_type").selectOption(""),
      () => select(property(page, 1), "property_type").selectOption("residential_flat"),
    ],
    [
      "properties[0].owners",
      () => property(page, 1).getByTestId("owner-a1").click(),
      () => property(page, 1).getByTestId("owner-a1").click(),
    ],
    [
      "properties[0].city_or_pin",
      () => input(property(page, 1), "city").fill(""),
      // A PIN code alone is enough.
      () => input(property(page, 1), "pin").fill("411001"),
    ],
    [
      "files",
      () => page.getByTestId("remove-file").click(),
      () => page.getByTestId("upload-input").setInputFiles(FILE),
    ],
  ];
  for (const [path, remove, restore] of takeAway) {
    await remove();
    expect(await neededPaths(page)).toEqual([path]);
    await expect(create).toBeDisabled();
    await restore();
    await expect(page.getByTestId("still-needed")).toHaveCount(0);
    await expect(create).toBeEnabled();
  }
  expect(api.called("POST", "/api/lap/cases")).toHaveLength(0);
});

test("TC-L04: fields appear for their case type and profile, and hidden values are never sent", async ({
  page,
}) => {
  const api = await openLap(page);
  await fillMinimum(page);
  const shown = (scope: Locator, id: string) => scope.getByTestId(`field-${id}`);

  // Loan: a fresh loan has no existing lender; a balance transfer has; BT plus top-up splits.
  for (const id of ["bt_amount_inr", "topup_amount_inr", "existing_lender"]) {
    await expect(shown(loan(page), id)).toHaveCount(0);
  }
  await select(loan(page), "case_type").selectOption("balance_transfer");
  await expect(shown(loan(page), "existing_lender")).toBeVisible();
  await expect(shown(loan(page), "existing_outstanding_inr")).toBeVisible();
  await expect(shown(loan(page), "bt_amount_inr")).toHaveCount(0);
  await select(loan(page), "case_type").selectOption("bt_top_up");
  await expect(shown(loan(page), "bt_amount_inr")).toBeVisible();
  await expect(shown(loan(page), "topup_amount_inr")).toBeVisible();
  await input(loan(page), "existing_lender").fill("Another lender");
  await input(loan(page), "bt_amount_inr").fill("5000000");
  await input(loan(page), "topup_amount_inr").fill("2500000");

  // Applicant: GSTIN and Udyam for the self-employed and non-individuals only; the constitution
  // for a non-individual only; other income for every profile that earns.
  const main = applicant(page, 1);
  await expect(shown(main, "other_income")).toBeVisible();
  for (const id of ["gstin", "udyam", "constitution"]) await expect(shown(main, id)).toHaveCount(0);
  for (const profile of ["sep", "senp"]) {
    await select(main, "profile").selectOption(profile);
    await expect(shown(main, "gstin")).toBeVisible();
    await expect(shown(main, "udyam")).toBeVisible();
    await expect(shown(main, "constitution")).toHaveCount(0);
  }
  await select(main, "profile").selectOption("non_individual");
  await expect(shown(main, "constitution")).toBeVisible();
  await select(main, "constitution").selectOption("partnership");
  await input(main, "gstin").fill("27abcde1234f1z5");
  await expect(input(main, "gstin")).toHaveValue("27ABCDE1234F1Z5");
  await input(main, "udyam").fill("udyam-mh-01-0001234");
  await expect(input(main, "udyam")).toHaveValue("UDYAM-MH-01-0001234");
  await main.getByTestId("choice-rental").click();
  await select(main, "profile").selectOption("non_earning");
  for (const id of ["gstin", "udyam", "constitution", "other_income"]) {
    await expect(shown(main, id)).toHaveCount(0);
  }
  // The relationship is asked of the other applicants only.
  await expect(shown(main, "relationship")).toHaveCount(0);
  await page.getByTestId("add-applicants").click();
  await expect(shown(applicant(page, 2), "relationship")).toBeVisible();
  await page.getByTestId("remove-row").click();

  // Back to a fresh loan and a salaried applicant: what was typed for hidden fields stays out.
  await select(loan(page), "case_type").selectOption("fresh");
  await select(main, "profile").selectOption("salaried");
  await expect(main.getByTestId("choice-rental")).toHaveAttribute("aria-pressed", "true");
  await page.getByTestId("create-lap").click();
  await expect(page).toHaveURL(/\/appraisals\/LAP-2026-000001$/);
  const body = lastBody(api);
  expect(body.loan).toEqual({
    case_type: "fresh",
    loan_amount_inr: 7_500_000,
    tenor_months: 180,
    end_use: "business_expansion",
    branch: "mumbai_hub",
  });
  expect(body.applicants).toEqual([
    {
      key: "a1",
      values: {
        name: "Anaya Vartak",
        role: "applicant",
        profile: "salaried",
        form60: true,
        other_income: ["rental"],
      },
    },
  ]);
  expect(body.properties).toEqual([
    { key: "p1", values: { city: "Pune", property_type: "residential_flat", owners: ["a1"] } },
  ]);
  expect(body.duplicate_override_reason).toBeUndefined();
});

test("TC-L05: a balance transfer and top-up that do not add up to the loan amount block Create", async ({
  page,
}) => {
  const api = await openLap(page);
  await fillMinimum(page);
  await select(loan(page), "case_type").selectOption("bt_top_up");
  await input(loan(page), "loan_amount_inr").fill("10000000");
  // The split is optional; once one part is given, both are, adding up to the loan amount.
  await expect(page.getByTestId("still-needed")).toHaveCount(0);
  await input(loan(page), "bt_amount_inr").fill("6000000");
  expect(await neededPaths(page)).toEqual(["loan.bt_split"]);
  await input(loan(page), "topup_amount_inr").fill("3000000");
  const split = page.locator('[data-testid="needed-item"][data-path="loan.bt_split"]');
  await expect(split).toHaveText(
    "Balance transfer and top-up amounts that add up to the loan amount",
  );
  await expect(page.getByTestId("create-lap")).toBeDisabled();

  await input(loan(page), "topup_amount_inr").fill("4000000");
  await expect(page.getByTestId("still-needed")).toHaveCount(0);
  await page.getByTestId("create-lap").click();
  await expect(page).toHaveURL(/\/appraisals\/LAP-2026-000001$/);
  expect(lastBody(api).loan).toMatchObject({
    case_type: "bt_top_up",
    loan_amount_inr: 10_000_000,
    bt_amount_inr: 6_000_000,
    topup_amount_inr: 4_000_000,
  });
});

test("TC-L06: co-applicants and guarantors are added and removed; the main applicant stays first", async ({
  page,
}) => {
  const api = await openLap(page);
  await fillMinimum(page);

  await page.getByTestId("add-applicants").click();
  const second = applicant(page, 2);
  await expect(second.getByTestId("row-title")).toHaveText("Applicant 2");
  // Only the main applicant is the applicant; the others choose another role.
  await expect(select(second, "role").locator("option")).toHaveText([
    "Choose…",
    "Co-applicant",
    "Guarantor",
    "Property owner only",
  ]);
  expect(await neededPaths(page)).toEqual([
    "applicants[1].name",
    "applicants[1].role",
    "applicants[1].pan_or_form60",
  ]);
  await select(second, "role").selectOption("co_applicant");
  await expect(second.getByTestId("row-title")).toHaveText("Co-applicant 2");
  await input(second, "name").fill("Rohan Vartak");
  // The profile is needed of the main applicant only; a PAN or Form 60 of every applicant.
  expect(await neededPaths(page)).toEqual(["applicants[1].pan_or_form60"]);
  await input(second, "pan").fill("ABCPV1234K");
  await expect(page.getByTestId("still-needed")).toHaveCount(0);

  await page.getByTestId("add-applicants").click();
  await select(applicant(page, 3), "role").selectOption("guarantor");
  await input(applicant(page, 3), "name").fill("Kavya Desai");
  await applicant(page, 3).getByTestId("field-form60").locator("input").check();
  await expect(applicant(page, 3).getByTestId("row-title")).toHaveText("Guarantor 3");

  // Remove the co-applicant: the guarantor moves up and the main applicant stays.
  await second.getByRole("button", { name: "Remove Co-applicant 2" }).click();
  await expect(page.getByTestId("row-applicants")).toHaveCount(2);
  await expect(applicant(page, 1).getByTestId("row-title")).toHaveText(
    "Applicant 1 · Main applicant",
  );
  await expect(applicant(page, 2).getByTestId("row-title")).toHaveText("Guarantor 2");
  await expect(input(applicant(page, 2), "name")).toHaveValue("Kavya Desai");

  // Up to six applicants.
  for (let i = 0; i < 4; i++) await page.getByTestId("add-applicants").click();
  await expect(page.getByTestId("row-applicants")).toHaveCount(6);
  await expect(page.getByTestId("add-applicants")).toHaveCount(0);
  for (let n = 6; n > 2; n--) await applicant(page, n).getByTestId("remove-row").click();

  await page.getByTestId("create-lap").click();
  await expect(page).toHaveURL(/\/appraisals\/LAP-2026-000001$/);
  // A removed row's key is not given again.
  expect(lastBody(api).applicants.map((a) => [a.key, a.values?.["role"]])).toEqual([
    ["a1", "applicant"],
    ["a3", "guarantor"],
  ]);
});

test("TC-L07: a second property; owners are chosen from the applicants and follow them", async ({
  page,
}) => {
  const api = await openLap(page);
  await fillMinimum(page);
  await page.getByTestId("add-applicants").click();
  await select(applicant(page, 2), "role").selectOption("co_applicant");
  await input(applicant(page, 2), "name").fill("Rohan Vartak");
  await input(applicant(page, 2), "pan").fill("ABCPV1234K");
  await page.getByTestId("add-applicants").click();
  await select(applicant(page, 3), "role").selectOption("owner_only");
  await applicant(page, 3).getByTestId("field-form60").locator("input").check();

  await page.getByTestId("add-properties").click();
  await expect(property(page, 2).getByTestId("row-title")).toHaveText("Property 2");
  // The second property needs a type, an owner and a city or PIN, as the first does.
  expect(await neededPaths(page)).toEqual([
    "applicants[2].name",
    "properties[1].property_type",
    "properties[1].owners",
    "properties[1].city_or_pin",
  ]);
  const owners = property(page, 2).getByTestId("field-owners").getByRole("button");
  // Each applicant by name, or by place until named.
  await expect(owners).toHaveText(["Anaya Vartak", "Rohan Vartak", "Applicant 3"]);
  await input(applicant(page, 3), "name").fill("Kavya Desai");
  await expect(owners).toHaveText(["Anaya Vartak", "Rohan Vartak", "Kavya Desai"]);

  // Anaya owns the first property already (from the minimum); Rohan joins her.
  await property(page, 1).getByTestId("owner-a2").click();
  await property(page, 2).getByTestId("owner-a2").click();
  await property(page, 2).getByTestId("owner-a3").click();
  await expect(property(page, 2).getByTestId("owner-a2")).toHaveAttribute("aria-pressed", "true");

  // Removing an applicant takes them off every property.
  await applicant(page, 2).getByTestId("remove-row").click();
  await expect(property(page, 1).getByTestId("owner-a2")).toHaveCount(0);
  await expect(owners).toHaveText(["Anaya Vartak", "Kavya Desai"]);
  await input(property(page, 2), "pin").fill("411038");
  await select(property(page, 2), "property_type").selectOption("commercial_shop");
  await input(property(page, 2), "declared_value_inr").fill("12500000");
  await expect(
    property(page, 2).getByTestId("field-declared_value_inr").getByTestId("field-note"),
  ).toHaveText("INR 1.25 cr");

  // Up to three properties.
  await page.getByTestId("add-properties").click();
  await expect(page.getByTestId("add-properties")).toHaveCount(0);
  await property(page, 3).getByTestId("remove-row").click();

  await page.getByTestId("create-lap").click();
  await expect(page).toHaveURL(/\/appraisals\/LAP-2026-000001$/);
  expect(lastBody(api).properties).toEqual([
    {
      key: "p1",
      values: { city: "Pune", property_type: "residential_flat", owners: ["a1"] },
    },
    {
      key: "p2",
      values: {
        pin: "411038",
        property_type: "commercial_shop",
        declared_value_inr: 12_500_000,
        owners: ["a3"],
      },
    },
  ]);
});

test("TC-L08: a PAN is typed in capitals and checked; an Aadhaar number keeps its last four digits", async ({
  page,
}) => {
  const api = await openLap(page);
  await fillMinimum(page);
  const main = applicant(page, 1);
  // The minimum used Form 60; a PAN is typed here instead.
  await main.getByTestId("field-form60").locator("input").uncheck();
  const pan = input(main, "pan");
  const panNote = main.getByTestId("field-pan").getByTestId("field-note");
  await expect(panNote).toHaveText("Five letters, four digits, one letter: ABCDE1234F");

  await pan.fill("abcde12345");
  await expect(pan).toHaveValue("ABCDE12345");
  await expect(panNote).toHaveText("Not a PAN: five letters, four digits, one letter.");
  await expect(pan).toHaveAttribute("aria-invalid", "true");
  expect(await neededPaths(page)).toEqual(["applicants[0].pan"]);
  await expect(page.getByTestId("needed-item")).toHaveText(
    "Applicant 1 · Main applicant: PAN (check the format)",
  );
  await expect(page.getByTestId("create-lap")).toBeDisabled();
  await pan.fill("abcpv1234k");
  await expect(pan).toHaveValue("ABCPV1234K");
  await expect(panNote).toHaveText("Five letters, four digits, one letter: ABCDE1234F");
  await expect(page.getByTestId("create-lap")).toBeEnabled();

  // A full Aadhaar number, typed or pasted, keeps its last four digits only.
  const aadhaar = input(main, "aadhaar_last4");
  await aadhaar.fill("1234 5678 9012");
  await expect(aadhaar).toHaveValue("9012");
  await aadhaar.fill("");
  await aadhaar.pressSequentially("123456784321");
  await expect(aadhaar).toHaveValue("4321");
  await expect(main.getByTestId("field-aadhaar_last4").getByTestId("field-note")).toHaveText(
    "Only the last four digits are kept, whatever is typed or pasted.",
  );

  // Form 60 instead of a PAN: the PAN goes.
  await main.getByTestId("field-form60").locator("input").check();
  await expect(main.getByTestId("field-pan")).toHaveCount(0);
  await page.getByTestId("create-lap").click();
  await expect(page).toHaveURL(/\/appraisals\/LAP-2026-000001$/);
  expect(lastBody(api).applicants[0]!.values).toEqual({
    name: "Anaya Vartak",
    role: "applicant",
    profile: "salaried",
    form60: true,
    aadhaar_last4: "4321",
  });
});

test("TC-L09: an applicant already on another appraisal is a duplicate; creating anyway needs a reason", async ({
  page,
}) => {
  const api = await openLap(page);
  await fillMinimum(page);
  await applicant(page, 1).getByTestId("field-form60").locator("input").uncheck();
  await input(applicant(page, 1), "pan").fill("AAACK1234K");
  await page.getByTestId("create-lap").click();

  const warning = page.getByTestId("duplicate-warning");
  await expect(warning).toContainText(KESTREL);
  await expect(warning.getByRole("link", { name: "Open it" }).first()).toHaveAttribute(
    "href",
    `/appraisals/${KESTREL}`,
  );
  await expect(page.getByTestId("create-lap")).toBeDisabled();
  await expect(page.getByTestId("duplicate-blocker")).toHaveText(
    "An appraisal for this applicant already exists. Choose Create anyway and give a reason, or open the existing one.",
  );
  await warning.getByRole("button", { name: "Create anyway" }).click();
  await expect(page.getByTestId("create-lap")).toBeDisabled();
  await page.getByTestId("override-reason").fill("Second property for a separate loan");
  await expect(page.getByTestId("duplicate-blocker")).toHaveCount(0);
  await page.getByTestId("create-lap").click();

  await expect(page).toHaveURL(/\/appraisals\/LAP-2026-000001$/);
  const posts = api.called("POST", "/api/lap/cases");
  expect(posts).toHaveLength(2);
  expect((posts[0]!.body as LapCaseCreate).duplicate_override_reason).toBeUndefined();
  expect((posts[1]!.body as LapCaseCreate).duplicate_override_reason).toBe(
    "Second property for a separate loan",
  );
});

test("a refusal from the engine names each value on the form", async ({ page }) => {
  const api = new MockApi();
  api.on("POST", /^\/api\/lap\/cases$/, () => ({
    status: 422,
    json: {
      detail: {
        message: "the application cannot be created",
        missing: ["properties[0].city_or_pin"],
        invalid: [{ field: "applicants[0].pan", reason: "is not a valid PAN" }],
      },
    },
  }));
  await openLap(page, api);
  await fillMinimum(page);
  await page.getByTestId("create-lap").click();
  const refused = page.getByTestId("lap-refused");
  await expect(refused).toContainText("The appraisal was not created");
  await expect(refused.getByTestId("refused-item")).toHaveText([
    "Property 1: City or PIN code is needed",
    "Applicant 1 · Main applicant: PAN is not a valid PAN",
  ]);
  await expect(page).toHaveURL(/\/appraisals\/new\/lap$/);
});

test("the happy path: the case is created, its files uploaded and its page opened", async ({
  page,
}) => {
  const api = await openLap(page);
  await select(loan(page), "case_type").selectOption("top_up");
  await input(loan(page), "loan_amount_inr").fill("4500000");
  await input(loan(page), "existing_lender").fill("Another lender");
  await input(loan(page), "tenor_months").fill("180");
  await select(loan(page), "end_use").selectOption("business_expansion");
  await input(loan(page), "application_id").fill("LOS-77812");
  await input(applicant(page, 1), "name").fill("Anaya Vartak");
  await select(applicant(page, 1), "profile").selectOption("sep");
  await input(applicant(page, 1), "pan").fill("ABCPV1234K");
  await page.getByTestId("add-applicants").click();
  await select(applicant(page, 2), "role").selectOption("co_applicant");
  await input(applicant(page, 2), "name").fill("Rohan Vartak");
  await select(applicant(page, 2), "relationship").selectOption("spouse");
  await applicant(page, 2).getByTestId("field-form60").locator("input").check();
  await select(property(page, 1), "property_type").selectOption("residential_flat");
  await input(property(page, 1), "city").fill("Pune");
  await input(property(page, 1), "pin").fill("411001");
  await property(page, 1).getByTestId("owner-a1").click();
  await property(page, 1).getByTestId("owner-a2").click();
  await page.getByTestId("upload-input").setInputFiles(FILE);
  await expect(page.getByTestId("attachments").getByRole("listitem")).toHaveCount(1);

  await page.getByTestId("create-lap").click();
  await expect(page.getByText("Appraisal LAP-2026-000001 created")).toBeVisible();
  await expect(page).toHaveURL(/\/appraisals\/LAP-2026-000001$/);
  await expect(page.getByTestId("header-product")).toHaveText("Loan against property · Top-up");
  const uploads = api.called("POST", "/api/cases/LAP-2026-000001/files");
  expect(uploads).toHaveLength(1);
  const body = lastBody(api);
  expect(body.loan).toEqual({
    case_type: "top_up",
    loan_amount_inr: 4_500_000,
    existing_lender: "Another lender",
    tenor_months: 180,
    end_use: "business_expansion",
    branch: "mumbai_hub",
    application_id: "LOS-77812",
  });
  expect(body.applicants[1]).toEqual({
    key: "a2",
    values: {
      name: "Rohan Vartak",
      role: "co_applicant",
      relationship: "spouse",
      form60: true,
    },
  });
  expect(api.lapCases.get("LAP-2026-000001")?.applicants.map((a) => a.name)).toEqual([
    "Anaya Vartak",
    "Rohan Vartak",
  ]);
});

test("files that cannot be uploaded: the case is still created and opened", async ({ page }) => {
  const api = new MockApi();
  api.on("POST", /^\/api\/cases\/[^/]+\/files$/, () => ({
    status: 500,
    json: { detail: "storage unavailable" },
  }));
  await openLap(page, api);
  await fillMinimum(page);
  await page.getByTestId("create-lap").click();
  await expect(
    page.getByText("The appraisal was created; add the files from its Documents screen."),
  ).toBeVisible();
  await expect(page).toHaveURL(/\/appraisals\/LAP-2026-000001$/);
});

test.describe("at phone width", () => {
  test.use({ viewport: { width: 400, height: 860 }, isMobile: true, hasTouch: true });

  test("the form fits a phone: rows stack and Create comes last", async ({ page }) => {
    await openLap(page);
    expect(await scrollsSideways(page)).toBe(false);
    await select(loan(page), "case_type").selectOption("bt_top_up");
    await select(applicant(page, 1), "profile").selectOption("non_individual");
    await page.getByTestId("add-applicants").click();
    await page.getByTestId("add-properties").click();
    expect(await scrollsSideways(page)).toBe(false);

    // One field a line inside a row, and the panel with Create after the files.
    const name = await applicant(page, 1).getByTestId("field-name").boundingBox();
    const role = await applicant(page, 1).getByTestId("field-role").boundingBox();
    expect(role!.y).toBeGreaterThan(name!.y + name!.height - 1);
    expect(Math.abs(role!.x - name!.x)).toBeLessThan(2);
    const files = await page.getByTestId("section-files").boundingBox();
    const create = await page.getByTestId("create-panel").boundingBox();
    expect(create!.y).toBeGreaterThan(files!.y + files!.height - 1);
  });
});

test("the workbench copilot is offered on the loan against property form, as on business banking", async ({
  page,
}) => {
  await openLap(page);
  // The form's path (/appraisals/new/lap) is not an open appraisal.
  await expect(page.getByTestId("assistant-launcher")).toBeVisible();
});
