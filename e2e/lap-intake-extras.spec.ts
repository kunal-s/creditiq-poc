// LAP intake extras: a pasted message fills the form with each value marked and its source shown
// (L-02.1), a form saved as a draft and reopened (L-02.4), the indicative eligibility on the
// Overview (L-05), and a file marked by hand as a LAP-only document type (TC-L14). The mock engine
// answers; its rules are tested in tests/test_lap_prefill.py, test_lap_drafts.py,
// test_lap_eligibility.py and test_lap_assign.py. Every name here is fictional.
import { expect, test, type Locator, type Page } from "@playwright/test";
import type {
  IndicativeEligibility,
  LapCaseCreate,
  LapDraft,
  LapDraftBody,
  LapPrefill,
  LapProposedValue,
  ReviewItem,
} from "../src/api/types";
import { DOCUMENTS, KESTREL, ZIP_FILES } from "./fixtures/data";
import { LAP_CASE, withLapOverview } from "./fixtures/lapCase";
import { MockApi, scrollsSideways, signedIn } from "./support/api";

const LAP = "/appraisals/new/lap";
const FILE = {
  name: "sale-deed.pdf",
  mimeType: "application/pdf",
  buffer: Buffer.from("%PDF-1.7"),
};

const MESSAGE =
  "Fresh LAP 85 lakh for Mr Rakesh Jain, PAN ABCPD5678F, 15 years. Flat in Pune 411038 or Nashik 422001, value 1.28 Cr.";

const span = (needle: string) => ({
  start: MESSAGE.indexOf(needle),
  end: MESSAGE.indexOf(needle) + needle.length,
});
const found = (
  section: LapProposedValue["section"],
  row: number,
  field: string,
  value: LapProposedValue["value"],
  needle: string,
  more: Partial<LapProposedValue> = {},
): LapProposedValue => ({
  section,
  row,
  field,
  value: value ?? null,
  status: "found",
  span: span(needle),
  candidates: [],
  ...more,
});

/** What the engine's parser would answer for MESSAGE (its own rules are tested in pytest). */
const PREFILL: LapPrefill = {
  text_sha256: "0".repeat(64),
  stripped: [],
  values: [
    found("loan", 0, "case_type", "fresh", "Fresh"),
    found("loan", 0, "loan_amount_inr", 8_500_000, "85 lakh"),
    found("loan", 0, "tenor_months", 180, "15 years"),
    found("applicants", 0, "name", "Rakesh Jain", "Rakesh Jain"),
    found("applicants", 0, "pan", "ABCPD5678F", "ABCPD5678F", {
      status: "invalid",
      note: "Not a valid PAN: not corrected.",
    }),
    found("properties", 0, "property_type", "residential_flat", "Flat"),
    {
      section: "properties",
      row: 0,
      field: "pin",
      value: null,
      status: "unclear",
      span: null,
      candidates: [
        { value: "411038", span: span("411038") },
        { value: "422001", span: span("422001") },
      ],
      note: null,
    },
    found("properties", 0, "declared_value_inr", 12_800_000, "1.28 Cr"),
  ],
};

const loan = (page: Page) => page.getByTestId("section-loan");
const applicant = (page: Page, n: number) =>
  page.locator(`[data-testid="row-applicants"][data-row="${n}"]`);
const property = (page: Page, n: number) =>
  page.locator(`[data-testid="row-properties"][data-row="${n}"]`);
const input = (scope: Locator, id: string) => scope.getByTestId(`field-${id}`).locator("input");
const select = (scope: Locator, id: string) => scope.getByTestId(`field-${id}`).locator("select");
const row = (page: Page, id: string) =>
  page.locator(`[data-testid="prefill-row"][data-id="${id}"]`);

async function openLap(page: Page, api: MockApi): Promise<void> {
  await signedIn(page, api);
  await page.goto(LAP);
  await expect(page.getByTestId("lap-form")).toBeVisible();
}

async function readMessage(page: Page) {
  await page.getByTestId("prefill-input").fill(MESSAGE);
  await page.getByTestId("prefill-read").click();
  await expect(page.getByTestId("prefill-row")).toHaveCount(PREFILL.values.length);
}

/** The values a message does not give and a case still needs: end use, Form 60 and an owner. */
async function fillRest(page: Page) {
  await select(loan(page), "end_use").selectOption("business_expansion");
  await applicant(page, 1).getByTestId("field-form60").locator("input").check();
  await property(page, 1).getByTestId("owner-a1").click();
}

/** The mock engine's drafts, kept in the test. */
function withDrafts(api: MockApi) {
  const saved = new Map<string, LapDraft>();
  let n = 0;
  const make = (body: LapDraftBody, id: string): LapDraft => ({
    id,
    title: String(body.applicants?.[0]?.values?.["name"] ?? ""),
    created_at: "2026-11-30T09:00:00+00:00",
    updated_at: "2026-11-30T09:30:00+00:00",
    loan: body.loan ?? {},
    applicants: body.applicants ?? [],
    properties: body.properties ?? [],
    message_fields: body.message_fields ?? [],
  });
  api.on("GET", /^\/api\/lap\/drafts$/, () => ({
    json: [...saved.values()].map((d) => ({
      id: d.id,
      title: d.title,
      updated_at: d.updated_at,
      amount_inr:
        typeof d.loan?.["loan_amount_inr"] === "number" ? d.loan["loan_amount_inr"] : null,
    })),
  }));
  api.on("POST", /^\/api\/lap\/drafts$/, (req) => {
    const d = make(req.postDataJSON() as LapDraftBody, `DRAFT-00000${++n}`);
    saved.set(d.id, d);
    return { status: 201, json: d };
  });
  api.on("PUT", /^\/api\/lap\/drafts\/([^/]+)$/, (req, m) => {
    const d = make(req.postDataJSON() as LapDraftBody, m[1]!);
    saved.set(d.id, d);
    return { json: d };
  });
  api.on("GET", /^\/api\/lap\/drafts\/([^/]+)$/, (_req, m) => {
    const d = saved.get(m[1]!);
    return d ? { json: d } : { status: 404, json: { detail: "no draft" } };
  });
  api.on("DELETE", /^\/api\/lap\/drafts\/([^/]+)$/, (_req, m) => {
    saved.delete(m[1]!);
    return { status: 204 };
  });
  return saved;
}

// --- L-02.1: a pasted message fills the form ---

test("L-02.1: a message is read into proposed values, each with the words it came from", async ({
  page,
}) => {
  const api = new MockApi().on("POST", /^\/api\/lap\/proposals$/, () => ({ json: PREFILL }));
  await openLap(page, api);
  await expect(page.getByTestId("prefill-panel")).toBeVisible();
  await expect(page.getByTestId("prefill-read")).toBeDisabled();

  await readMessage(page);
  expect(api.called("POST", "/api/lap/proposals")[0]!.body).toEqual({ text: MESSAGE });
  await expect(row(page, "loan:0:loan_amount_inr")).toContainText("INR 85.00 lakh");
  await expect(row(page, "loan:0:loan_amount_inr").getByTestId("prefill-source")).toContainText(
    "85 lakh",
  );
  await expect(row(page, "loan:0:tenor_months")).toContainText("180 months");
  await expect(row(page, "loan:0:case_type")).toContainText("Fresh");
  // Nothing is on the form yet: reading stores nothing and changes nothing.
  await expect(input(loan(page), "loan_amount_inr")).toHaveValue("");
  expect(api.called("POST", "/api/lap/cases")).toHaveLength(0);
});

test("L-02.1: applying puts the ticked values on the form and marks each as from the message", async ({
  page,
}) => {
  const api = new MockApi().on("POST", /^\/api\/lap\/proposals$/, () => ({ json: PREFILL }));
  await openLap(page, api);
  await readMessage(page);

  // A value the message flags as not valid is never put on the form; two readings wait for a choice.
  const pan = row(page, "applicants:0:pan");
  await expect(pan).toHaveAttribute("data-effect", "flagged");
  await expect(pan.getByTestId("prefill-check")).toBeDisabled();
  await expect(pan).toContainText("Not put on the form");
  const pin = row(page, "properties:0:pin");
  await expect(pin).toHaveAttribute("data-effect", "choose");
  await expect(pin.getByTestId("prefill-candidate")).toHaveCount(2);
  await expect(pin.getByTestId("prefill-candidate").first()).toContainText("411038");
  await expect(pin.getByTestId("prefill-candidate").first()).toContainText("Read from");
  await pin.getByTestId("prefill-candidate").nth(1).click();
  await expect(pin).toHaveAttribute("data-effect", "fill");

  await expect(page.getByTestId("prefill-apply")).toHaveText("Put 7 on the form");
  await page.getByTestId("prefill-apply").click();

  await expect(select(loan(page), "case_type")).toHaveValue("fresh");
  await expect(input(loan(page), "loan_amount_inr")).toHaveValue("8500000");
  await expect(input(loan(page), "tenor_months")).toHaveValue("180");
  await expect(input(applicant(page, 1), "name")).toHaveValue("Rakesh Jain");
  await expect(input(applicant(page, 1), "pan")).toHaveValue("");
  await expect(select(property(page, 1), "property_type")).toHaveValue("residential_flat");
  await expect(input(property(page, 1), "pin")).toHaveValue("422001");
  await expect(input(property(page, 1), "declared_value_inr")).toHaveValue("12800000");
  // Each applied field is marked; a field not applied is not.
  await expect(loan(page).getByTestId("from-message")).toHaveCount(3);
  await expect(
    loan(page).getByTestId("field-loan_amount_inr").locator("..").getByTestId("from-message"),
  ).toHaveText("From message");
  await expect(applicant(page, 1).getByTestId("from-message")).toHaveCount(1);
  await expect(property(page, 1).getByTestId("from-message")).toHaveCount(3);
  await expect(page.getByTestId("prefill-row")).toHaveCount(0);

  // Changing an applied value by hand is the person's own: its mark goes, the others stay.
  await input(loan(page), "loan_amount_inr").fill("8000000");
  await expect(loan(page).getByTestId("from-message")).toHaveCount(2);
  await expect(page.locator('[data-from-message="true"]')).toHaveCount(6);
  expect(api.called("POST", "/api/lap/cases")).toHaveLength(0);
});

test("L-02.1: what was typed is never replaced unless its box is ticked on purpose", async ({
  page,
}) => {
  const api = new MockApi().on("POST", /^\/api\/lap\/proposals$/, () => ({ json: PREFILL }));
  await openLap(page, api);
  await input(loan(page), "loan_amount_inr").fill("9000000");
  await input(applicant(page, 1), "name").fill("Rakesh Jain");
  await select(loan(page), "case_type").selectOption("top_up");
  await readMessage(page);

  const amount = row(page, "loan:0:loan_amount_inr");
  await expect(amount).toHaveAttribute("data-effect", "replace");
  await expect(amount).toContainText("Replaces what is there");
  await expect(amount.getByTestId("prefill-check")).not.toBeChecked();
  await expect(row(page, "applicants:0:name")).toHaveAttribute("data-effect", "same");
  await expect(row(page, "applicants:0:name").getByTestId("prefill-check")).toBeDisabled();
  await expect(row(page, "loan:0:case_type")).toHaveAttribute("data-effect", "replace");

  await page.getByTestId("prefill-clear").click();
  await expect(page.getByTestId("prefill-row")).toHaveCount(0);

  await readMessage(page);
  await page.getByTestId("prefill-apply").click();
  await expect(input(loan(page), "loan_amount_inr")).toHaveValue("9000000");
  await expect(select(loan(page), "case_type")).toHaveValue("top_up");
  await expect(loan(page).getByTestId("from-message")).toHaveCount(1); // only the tenor

  // Ticked on purpose, it is replaced and marked.
  await readMessage(page);
  await row(page, "loan:0:loan_amount_inr").getByTestId("prefill-check").check();
  await page.getByTestId("prefill-apply").click();
  await expect(input(loan(page), "loan_amount_inr")).toHaveValue("8500000");
  await expect(select(loan(page), "case_type")).toHaveValue("top_up");
});

test("L-02.1: a message with nothing in it says so, and a failed read shows the error", async ({
  page,
}) => {
  const api = new MockApi().on("POST", /^\/api\/lap\/proposals$/, () => ({
    json: { text_sha256: "0".repeat(64), values: [], stripped: [] },
  }));
  await openLap(page, api);
  await page.getByTestId("prefill-input").fill("Hello");
  await page.getByTestId("prefill-read").click();
  await expect(page.getByTestId("prefill-none")).toHaveText(
    "No values were found in this message.",
  );
  await expect(page.getByTestId("prefill-apply")).toHaveCount(0);

  const failing = new MockApi().on("POST", /^\/api\/lap\/proposals$/, () => ({
    status: 500,
    json: { detail: "boom" },
  }));
  const second = await page.context().newPage();
  await openLap(second, failing);
  await second.getByTestId("prefill-input").fill("Hello");
  await second.getByTestId("prefill-read").click();
  await expect(second.getByTestId("prefill-error")).toBeVisible();
});

test("L-02.1: the applied values are what Create sends, and the page holds on a phone", async ({
  page,
}) => {
  const api = new MockApi().on("POST", /^\/api\/lap\/proposals$/, () => ({ json: PREFILL }));
  await openLap(page, api);
  await page.setViewportSize({ width: 400, height: 900 });
  await readMessage(page);
  await page.getByTestId("prefill-row").first().scrollIntoViewIfNeeded();
  expect(await scrollsSideways(page)).toBe(false);
  await row(page, "properties:0:pin").getByTestId("prefill-candidate").first().click();
  await page.getByTestId("prefill-apply").click();
  await select(applicant(page, 1), "profile").selectOption("salaried");
  await fillRest(page);
  await page.getByTestId("upload-input").setInputFiles(FILE);
  await page.getByTestId("create-lap").click();
  const body = api.called("POST", "/api/lap/cases").slice(-1)[0]!.body as LapCaseCreate;
  expect(body.loan).toMatchObject({
    case_type: "fresh",
    loan_amount_inr: 8_500_000,
    tenor_months: 180,
    end_use: "business_expansion",
  });
  expect(body.properties[0]!.values).toMatchObject({
    pin: "411038",
    property_type: "residential_flat",
    owners: ["a1"],
    declared_value_inr: 12_800_000,
  });
  expect(await scrollsSideways(page)).toBe(false);
});

// --- L-02.1 with L-04.2: a message that offers two properties ---

const TWO =
  "Fresh LAP 60 lakh for Mr Om Patil, 10 years.\n" +
  "Property: flat, Nashik, Maharashtra 422001; owned by Om Patil; self-occupied residence; value Rs 80,00,000.\n" +
  "Property: plot, Satara, Maharashtra 415001; owned by Om Patil; vacant; value Rs 45,00,000.";
const SECOND_LINE = TWO.indexOf("Property: plot");

/** A value read from TWO; a property's value is read on that property's own line. */
const fromTwo = (
  section: LapProposedValue["section"],
  row: number,
  field: string,
  value: LapProposedValue["value"],
  needle: string,
): LapProposedValue => {
  const start = TWO.indexOf(needle, section === "properties" && row === 1 ? SECOND_LINE : 0);
  return {
    section,
    row,
    field,
    value: value ?? null,
    status: "found",
    span: { start, end: start + needle.length },
    candidates: [],
    note: null,
  };
};

/** What the engine's parser answers for TWO: one property row per property line. */
const PREFILL_TWO: LapPrefill = {
  text_sha256: "1".repeat(64),
  stripped: [],
  values: [
    fromTwo("loan", 0, "case_type", "fresh", "Fresh"),
    fromTwo("loan", 0, "loan_amount_inr", 6_000_000, "60 lakh"),
    fromTwo("loan", 0, "tenor_months", 120, "10 years"),
    fromTwo("applicants", 0, "name", "Om Patil", "Om Patil"),
    fromTwo("properties", 0, "property_type", "residential_flat", "flat"),
    fromTwo("properties", 0, "occupancy", "self_occupied_residence", "residence"),
    fromTwo("properties", 0, "declared_value_inr", 8_000_000, "Rs 80,00,000"),
    fromTwo("properties", 0, "pin", "422001", "422001"),
    fromTwo("properties", 0, "city", "Nashik", "Nashik"),
    fromTwo("properties", 0, "owners", ["a1"], "Om Patil"),
    fromTwo("properties", 1, "property_type", "plot", "plot"),
    fromTwo("properties", 1, "occupancy", "vacant", "vacant"),
    fromTwo("properties", 1, "declared_value_inr", 4_500_000, "Rs 45,00,000"),
    fromTwo("properties", 1, "pin", "415001", "415001"),
    fromTwo("properties", 1, "city", "Satara", "Satara"),
    fromTwo("properties", 1, "owners", ["a1"], "Om Patil"),
  ],
};

test("L-02.1, L-04.2: a message offering two properties fills a property row for each, adding the second", async ({
  page,
}) => {
  const api = new MockApi().on("POST", /^\/api\/lap\/proposals$/, () => ({
    json: PREFILL_TWO,
  }));
  await openLap(page, api);
  await expect(page.getByTestId("row-properties")).toHaveCount(1);
  await page.getByTestId("prefill-input").fill(TWO);
  await page.getByTestId("prefill-read").click();
  await expect(page.getByTestId("prefill-row")).toHaveCount(PREFILL_TWO.values.length);

  // Each property's values are listed under their own property, with the words of its own line.
  await expect(row(page, "properties:0:pin")).toContainText("Property 1");
  await expect(row(page, "properties:1:pin")).toContainText("Property 2");
  await expect(row(page, "properties:1:pin").getByTestId("prefill-source")).toContainText("415001");
  await expect(row(page, "properties:1:declared_value_inr")).toContainText("INR 45.00 lakh");
  await expect(row(page, "properties:1:pin")).toHaveAttribute("data-effect", "fill");

  await expect(page.getByTestId("prefill-apply")).toHaveText(
    `Put ${PREFILL_TWO.values.length} on the form`,
  );
  await page.getByTestId("prefill-apply").click();

  await expect(page.getByTestId("row-properties")).toHaveCount(2);
  const first = property(page, 1);
  await expect(select(first, "property_type")).toHaveValue("residential_flat");
  await expect(select(first, "occupancy")).toHaveValue("self_occupied_residence");
  await expect(input(first, "declared_value_inr")).toHaveValue("8000000");
  await expect(input(first, "pin")).toHaveValue("422001");
  await expect(input(first, "city")).toHaveValue("Nashik");
  await expect(first.getByTestId("owner-a1")).toHaveAttribute("aria-pressed", "true");
  const second = property(page, 2);
  await expect(second.getByTestId("row-title")).toHaveText("Property 2");
  await expect(select(second, "property_type")).toHaveValue("plot");
  await expect(select(second, "occupancy")).toHaveValue("vacant");
  await expect(input(second, "declared_value_inr")).toHaveValue("4500000");
  await expect(input(second, "pin")).toHaveValue("415001");
  await expect(input(second, "city")).toHaveValue("Satara");
  await expect(second.getByTestId("owner-a1")).toHaveAttribute("aria-pressed", "true");
  await expect(first.getByTestId("from-message")).toHaveCount(6);
  await expect(second.getByTestId("from-message")).toHaveCount(6);
  // The form holds three properties: one more can still be added by hand.
  await expect(page.getByTestId("add-properties")).toBeVisible();

  // Create sends each property as its own record.
  await select(applicant(page, 1), "profile").selectOption("salaried");
  await select(loan(page), "end_use").selectOption("business_expansion");
  await applicant(page, 1).getByTestId("field-form60").locator("input").check();
  await page.getByTestId("upload-input").setInputFiles(FILE);
  await page.getByTestId("create-lap").click();
  await expect.poll(() => api.called("POST", "/api/lap/cases").length).toBe(1);
  const body = api.called("POST", "/api/lap/cases")[0]!.body as LapCaseCreate;
  expect(body.properties.map((p) => p.values)).toEqual([
    expect.objectContaining({
      property_type: "residential_flat",
      occupancy: "self_occupied_residence",
      declared_value_inr: 8_000_000,
      pin: "422001",
      city: "Nashik",
      owners: ["a1"],
    }),
    expect.objectContaining({
      property_type: "plot",
      occupancy: "vacant",
      declared_value_inr: 4_500_000,
      pin: "415001",
      city: "Satara",
      owners: ["a1"],
    }),
  ]);
});

// --- L-02.4: drafts ---

test("L-02.4: a form is saved as a draft with no case, listed, reopened and deleted", async ({
  page,
}) => {
  const api = new MockApi();
  withDrafts(api);
  await openLap(page, api);
  await input(loan(page), "loan_amount_inr").fill("7500000");
  await input(applicant(page, 1), "name").fill("Anaya Vartak");
  await page.getByTestId("upload-input").setInputFiles(FILE);

  await expect(page.getByTestId("draft-save")).toContainText("Files are not saved with a draft.");
  await page.getByTestId("save-draft").click();
  await expect(page.getByText("Draft saved", { exact: true })).toBeVisible();
  await expect(page.getByTestId("save-draft")).toHaveText("Update draft");
  const [saved] = api.called("POST", "/api/lap/drafts");
  expect(saved!.body).toMatchObject({
    loan: { loan_amount_inr: 7_500_000 },
    applicants: [{ key: "a1", values: { name: "Anaya Vartak", role: "applicant" } }],
  });
  expect(JSON.stringify(saved!.body)).not.toContain("sale-deed");
  expect(api.called("POST", "/api/lap/cases")).toHaveLength(0);

  // A second save replaces the draft rather than adding another.
  await input(loan(page), "loan_amount_inr").fill("7800000");
  await page.getByTestId("save-draft").click();
  await expect(page.getByTestId("save-draft")).toBeEnabled();
  expect(api.called("PUT", "/api/lap/drafts/DRAFT-000001")).toHaveLength(1);

  // A fresh form lists it, folded until asked for.
  await page.reload();
  await expect(page.getByTestId("lap-form")).toBeVisible();
  await expect(page.getByTestId("draft-list")).toHaveCount(0);
  await page.getByTestId("drafts-toggle").click();
  const listed = page.getByTestId("draft-row");
  await expect(listed).toHaveCount(1);
  await expect(listed).toContainText("Anaya Vartak");
  await expect(listed).toContainText("INR 78.00 lakh");
  await listed.getByTestId("open-draft").click(); // the form is as it opened: no confirmation
  await expect(input(loan(page), "loan_amount_inr")).toHaveValue("7800000");
  await expect(input(applicant(page, 1), "name")).toHaveValue("Anaya Vartak");
  await expect(page.getByTestId("save-draft")).toHaveText("Update draft");
  await expect(
    page.getByTestId("needed-item").filter({ hasText: "At least one file" }),
  ).toBeVisible();

  // Opening onto a form with something on it asks first.
  await input(loan(page), "loan_amount_inr").fill("1000000");
  await page.getByTestId("open-draft").click();
  await expect(page.getByTestId("draft-row")).toContainText(
    "Opening a draft replaces what is on the form now.",
  );
  await page.getByRole("button", { name: "Keep draft" }).click();
  await expect(input(loan(page), "loan_amount_inr")).toHaveValue("1000000");
  await page.getByTestId("open-draft").click();
  await page.getByTestId("confirm-open-draft").click();
  await expect(input(loan(page), "loan_amount_inr")).toHaveValue("7800000");

  // Deleting asks first, and can be called off.
  await page.getByTestId("delete-draft").click();
  await expect(page.getByTestId("draft-row")).toContainText("This cannot be undone.");
  await page.getByTestId("keep-draft").click();
  await expect(page.getByTestId("draft-row")).toHaveCount(1);
  await page.getByTestId("delete-draft").click();
  await page.getByTestId("confirm-delete-draft").click();
  await expect(page.getByTestId("drafts-empty")).toHaveText("No drafts saved.");
  expect(api.called("DELETE", "/api/lap/drafts/DRAFT-000001")).toHaveLength(1);
  await expect(page.getByTestId("save-draft")).toHaveText("Save as draft");
});

test("L-02.4: the values from a message stay marked in a reopened draft, and creating from a draft removes it", async ({
  page,
}) => {
  const api = new MockApi().on("POST", /^\/api\/lap\/proposals$/, () => ({ json: PREFILL }));
  const saved = withDrafts(api);
  await openLap(page, api);
  await readMessage(page);
  await row(page, "properties:0:pin").getByTestId("prefill-candidate").first().click();
  await page.getByTestId("prefill-apply").click();
  await select(applicant(page, 1), "profile").selectOption("salaried");
  await page.getByTestId("save-draft").click();
  await expect(page.getByTestId("save-draft")).toHaveText("Update draft");
  expect([...saved.values()][0]!.message_fields).toHaveLength(7);

  await page.reload();
  await page.getByTestId("drafts-toggle").click();
  await page.getByTestId("open-draft").click();
  await expect(page.getByTestId("from-message")).toHaveCount(7);
  await expect(input(loan(page), "loan_amount_inr")).toHaveValue("8500000");

  await fillRest(page);
  await page.getByTestId("upload-input").setInputFiles(FILE);
  await page.getByTestId("create-lap").click();
  await expect(page).toHaveURL(/\/appraisals\/LAP-2026-000001/);
  await expect.poll(() => api.called("DELETE", "/api/lap/drafts/DRAFT-000001").length).toBe(1);
});

test("L-02.4: a draft that cannot be saved says so", async ({ page }) => {
  const api = new MockApi().on("POST", /^\/api\/lap\/drafts$/, () => ({
    status: 422,
    json: { detail: "no" },
  }));
  withDrafts(api);
  api.on("POST", /^\/api\/lap\/drafts$/, () => ({ status: 422, json: { detail: "no" } }));
  await openLap(page, api);
  await page.getByTestId("save-draft").click();
  await expect(page.getByTestId("draft-error")).toHaveText(
    "The draft could not be saved. Try again.",
  );
});

// --- L-05: indicative eligibility on the Overview ---

const ELIGIBILITY: IndicativeEligibility = {
  case_id: LAP_CASE,
  requested_inr: 8_500_000,
  eligible_inr: 7_680_000,
  binding: "ltv",
  shortfall_inr: 820_000,
  headroom_inr: 0,
  below_product_minimum: false,
  roi_pct: 10.5,
  tenor_months: 180,
  emi_per_lakh_inr: 1105,
  foir_pct: 65,
  complete: true,
  limits: [
    { id: "requested", limit_inr: 8_500_000, missing: [], detail: {} },
    {
      id: "foir",
      limit_inr: 10_021_000,
      missing: [],
      detail: {
        cap_pct: 65,
        income_monthly_inr: 203_333,
        obligations_monthly_inr: 21_400,
        capacity_monthly_inr: 110_766,
      },
    },
    {
      id: "ltv",
      limit_inr: 7_680_000,
      missing: [],
      detail: { cap_pct: 60, value_inr: 12_800_000, properties: 1 },
    },
    {
      id: "loan_to_income",
      limit_inr: 12_199_980,
      missing: [],
      detail: { multiple: 5, annual_income_inr: 2_439_996 },
    },
    {
      id: "product",
      limit_inr: 50_000_000,
      missing: [],
      detail: { min_inr: 500_000, max_inr: 50_000_000 },
    },
  ],
};

test("L-05: the Overview shows the indicative eligibility, labelled, with the limit that sets it", async ({
  page,
}) => {
  const api = withLapOverview(new MockApi()).on(
    "GET",
    /^\/api\/lap\/cases\/[^/]+\/indicative-eligibility$/,
    () => ({
      json: ELIGIBILITY,
    }),
  );
  await signedIn(page, api);
  await page.goto(`/appraisals/${LAP_CASE}`);
  const panel = page.getByTestId("indicative-eligibility");
  await expect(panel).toBeVisible();
  await expect(panel.getByTestId("eligibility-label")).toHaveText(
    "Indicative, from declared values",
  );
  await expect(panel.getByTestId("eligibility-requested")).toHaveText("INR 85.00 lakh");
  await expect(panel.getByTestId("eligibility-eligible")).toHaveText("INR 76.80 lakh");
  await expect(panel.getByTestId("eligibility-binding")).toHaveText(
    "LTV limits the loan to INR 76.80 lakh",
  );
  await expect(panel.getByTestId("eligibility-gap")).toHaveText(
    "Short of the request by INR 8.20 lakh",
  );
  const limits = panel.getByTestId("eligibility-limit");
  await expect(limits).toHaveCount(5);
  await expect(
    limits.locator("xpath=self::*").evaluateAll((els) => els.map((e) => e.getAttribute("data-id"))),
  ).resolves.toEqual(["requested", "foir", "ltv", "loan_to_income", "product"]);
  await expect(panel.locator('[data-id="ltv"]')).toHaveAttribute("data-binding", "true");
  await expect(panel.locator('[data-id="ltv"]')).toContainText("60% of declared value INR 1.28 cr");
  await expect(panel.locator('[data-id="foir"]')).toContainText(
    "65% of INR 2.03 lakh a month, less INR 21,400 of instalments",
  );
  await expect(panel.locator('[data-id="loan_to_income"]')).toContainText(
    "5 times the annual income of INR 24.40 lakh",
  );
  await expect(panel.getByTestId("eligibility-basis")).toContainText(
    "10.5% over 180 months (INR 1,105 a month per lakh)",
  );
  await expect(panel.getByTestId("eligibility-incomplete")).toHaveCount(0);
  // No decision words anywhere in it.
  expect(((await panel.textContent()) ?? "").toLowerCase()).not.toMatch(
    /approv|declin|reject|sanction/,
  );
  expect(await scrollsSideways(page)).toBe(false);
});

test("L-05: a limit that cannot be worked out says what to declare, and a request within every limit says so", async ({
  page,
}) => {
  const partial: IndicativeEligibility = {
    ...ELIGIBILITY,
    binding: "requested",
    eligible_inr: 8_500_000,
    shortfall_inr: 0,
    headroom_inr: 41_500_000,
    complete: false,
    limits: ELIGIBILITY.limits.map((l) =>
      l.id === "foir" || l.id === "loan_to_income"
        ? { id: l.id, limit_inr: null, missing: ["income" as const], detail: {} }
        : l.id === "ltv"
          ? { id: l.id, limit_inr: null, missing: ["property_value" as const], detail: {} }
          : l,
    ),
  };
  const api = withLapOverview(new MockApi()).on(
    "GET",
    /^\/api\/lap\/cases\/[^/]+\/indicative-eligibility$/,
    () => ({
      json: partial,
    }),
  );
  await signedIn(page, api);
  await page.goto(`/appraisals/${LAP_CASE}`);
  const panel = page.getByTestId("indicative-eligibility");
  await expect(panel.getByTestId("eligibility-binding")).toHaveText(
    "The requested amount is within every limit worked out.",
  );
  await expect(panel.getByTestId("eligibility-gap")).toHaveText(
    "Room above the request: INR 4.15 cr",
  );
  await expect(panel.locator('[data-id="foir"]')).toContainText("Not worked out");
  await expect(panel.locator('[data-binding="true"]')).toHaveCount(0);
  await expect(panel.getByTestId("eligibility-missing").locator("li")).toHaveText([
    "Declare a monthly income for the applicants to work this out.",
    "Declare the value of each property to work this out.",
  ]);
});

test("L-05: a business banking case shows no indicative eligibility", async ({ page }) => {
  const api = new MockApi();
  await signedIn(page, api);
  await page.goto(`/appraisals/${KESTREL}`);
  await expect(page.getByTestId("case-progress")).toBeVisible();
  await expect(page.getByTestId("indicative-eligibility")).toHaveCount(0);
  expect(api.calls.filter((c) => c.key.includes("indicative-eligibility"))).toHaveLength(0);
});

// --- TC-L14: a file marked by hand as a LAP-only document type ---

const LAP_TYPES = [
  { id: "sale_deed", name: "Sale or conveyance deed" },
  { id: "salary_slip", name: "Salary slip" },
];

function typeItem(caseId: string): ReviewItem {
  return {
    id: "r-lap-type",
    case_id: caseId,
    kind: "type",
    ref: "document:lap-doc-unc",
    summary: "scan_0001.pdf p1: type not recognised",
    status: "open",
    escalated: false,
    created_at: "2026-11-30T09:05:00Z",
  };
}

test("TC-L14: a loan against property case offers its own document types to assign by hand", async ({
  page,
}) => {
  const api = withLapOverview(new MockApi()).on("GET", /^\/api\/lap\/document-types$/, () => ({
    json: LAP_TYPES,
  }));
  api.review.push(typeItem(LAP_CASE));
  await signedIn(page, api);
  await page.goto("/review");
  await page.getByTestId("kind-type").click();
  await page
    .getByRole("row", { name: /scan_0001/ })
    .getByTestId("decide")
    .click();
  const dialog = page.getByTestId("decision-dialog");
  const published = await dialog
    .getByTestId("assign-type")
    .locator('optgroup[label="Published types"] option')
    .count();
  expect(published).toBeGreaterThan(1);
  const group = dialog
    .getByTestId("assign-type")
    .locator('optgroup[label="Loan against property documents"]');
  await expect(group).toHaveCount(1);
  await expect(group.locator("option")).toHaveText(["Sale or conveyance deed", "Salary slip"]);
  await expect(dialog.getByTestId("assign-by-hand")).toHaveCount(0);

  await dialog.getByTestId("assign-type").selectOption("sale_deed");
  await expect(dialog.getByTestId("assign-by-hand")).toHaveText(
    "A file marked as one of these counts as that document. It is not read for values.",
  );
  await dialog.getByTestId("record-decision").click();
  await expect(dialog).toHaveCount(0);
  const [call] = api.called("POST", "/api/review/r-lap-type/decision");
  expect(call!.body).toEqual({ decision: "assign", reason: null, value: "sale_deed" });
});

test("TC-L14: a business banking case offers exactly the published types", async ({ page }) => {
  const api = new MockApi();
  await signedIn(page, api);
  await page.goto("/review");
  await page.getByTestId("kind-type").click();
  await page.getByTestId("decide").click();
  const dialog = page.getByTestId("decision-dialog");
  await expect(dialog.getByTestId("assign-type")).toBeVisible();
  await expect(
    dialog.getByTestId("assign-type").locator('optgroup[label="Loan against property documents"]'),
  ).toHaveCount(0);
  expect(api.calls.filter((c) => c.key.includes("/api/lap/document-types"))).toHaveLength(0);
});

test("TC-L14: on the Files tab of a loan against property case, Other type offers its types and the file is marked", async ({
  page,
}) => {
  const api = withLapOverview(new MockApi()).on("GET", /^\/api\/lap\/document-types$/, () => ({
    json: LAP_TYPES,
  }));
  const unclassified = DOCUMENTS.find((d) => d.id === "doc-unc")!;
  api.files.set(LAP_CASE, [
    { ...ZIP_FILES[0]!, id: "f-lap-unc", case_id: LAP_CASE, original_name: "scan_0001.pdf" },
  ]);
  api.documents.set(LAP_CASE, [
    ...(api.documents.get(LAP_CASE) ?? []),
    { ...unclassified, id: "lap-doc-unc", case_id: LAP_CASE, file_id: "f-lap-unc" },
  ]);
  api.review.push(typeItem(LAP_CASE));
  await signedIn(page, api);
  await page.goto(`/appraisals/${LAP_CASE}/documents`);
  const file = page.locator('[data-document-id="lap-doc-unc"]');
  await expect(file.getByTestId("unclassified")).toBeVisible();
  await file.getByTestId("assign-other").click();
  const dialog = page.getByTestId("decision-dialog");
  await expect(
    dialog
      .getByTestId("assign-type")
      .locator('optgroup[label="Loan against property documents"] option'),
  ).toHaveText(["Sale or conveyance deed", "Salary slip"]);
  await dialog.getByTestId("assign-type").selectOption("salary_slip");
  await dialog.getByTestId("record-decision").click();
  await expect(dialog).toHaveCount(0);
  const [call] = api.called("POST", "/api/review/r-lap-type/decision");
  expect(call!.body).toEqual({ decision: "assign", reason: null, value: "salary_slip" });
});
