// A loan against property case's Verifications step (FRD L-15): the legal and technical verification
// of each property and risk containment (RCU) for the case, where each stands, and the Update box that
// sends a change with its reason. Business banking has no such step. The mock engine stands in for the
// engine; its own rules are tested in tests/test_lap_verifications.py. Every name here is fictional.
import { expect, test, type Page } from "@playwright/test";
import { KESTREL, MANAGER } from "./fixtures/data";
import { LAP_CASE, withLapOverview } from "./fixtures/lapCase";
import { withLapVerifications } from "./fixtures/lapVerifications";
import { MockApi, scrollsSideways, signedIn } from "./support/api";

const PATH = `/appraisals/${LAP_CASE}/verifications`;

async function open(page: Page, api = withLapVerifications(withLapOverview(new MockApi()))) {
  await signedIn(page, api);
  await page.goto(PATH);
  await expect(page.getByTestId("verifications-summary")).toBeVisible();
  return api;
}

const task = (page: Page, id: string) =>
  page.locator(`[data-testid="verification"][data-id="${id}"]`);
const group = (page: Page, scope: string) =>
  page.locator(`[data-testid="verification-group"][data-scope="${scope}"]`);

test("a LAP case's strip has Verifications after Document readiness, and it opens the step", async ({
  page,
}) => {
  const api = withLapVerifications(withLapOverview(new MockApi()));
  await signedIn(page, api);
  await page.goto(`/appraisals/${LAP_CASE}/completeness`);
  await expect(page.getByTestId("next-step-link")).toHaveAttribute("data-to", "verifications");
  await page.getByTestId("stage-verifications").click();
  await expect(page).toHaveURL(new RegExp(`${PATH}$`));
  await expect(page.getByTestId("step-header").getByRole("heading")).toHaveText("Verifications");
  await expect(page.getByTestId("tab-not-used")).toHaveCount(0);
});

test("legal and technical per property, RCU for the appraisal, each with where it stands", async ({
  page,
}) => {
  await open(page);
  await expect(page.getByTestId("verification-group")).toHaveCount(4);
  await expect(group(page, "p1").locator("h2")).toHaveText("Property 1 · Pune 411038");
  await expect(group(page, "a1").locator("h2")).toHaveText("Meera Joshi · Applicant");
  await expect(group(page, "a1")).toContainText("Made for this applicant.");
  await expect(group(page, "a1").getByTestId("verification-name")).toHaveText([
    "Residence verification (FI)",
    "Office or business verification (FI)",
  ]);
  await expect(group(page, "case").locator("h2")).toHaveText("Appraisal");
  await expect(group(page, "p1").getByTestId("verification-name")).toHaveText([
    "Legal",
    "Technical (valuation) · Valuer 1",
  ]);
  await expect(group(page, "case").getByTestId("verification-name")).toHaveText(
    "Risk containment (RCU)",
  );

  const legal = task(page, "VT-LEGAL-P1");
  await expect(legal.getByTestId("verification-status")).toHaveText("Report received");
  await expect(legal.getByTestId("verification-vendor")).toHaveText(
    "Gokhale and Associates, Advocates",
  );
  await expect(legal.getByTestId("verification-initiated")).toHaveText("24 Nov 2026");
  await expect(legal.getByTestId("verification-received")).toHaveText("30 Nov 2026");
  await expect(legal.getByTestId("verification-outcome")).toHaveText("Not clear");
  await expect(legal.getByTestId("verification-document")).toContainText(
    "title-search-report.pdf · pages 1 to 6",
  );
  await expect(legal.getByTestId("verification-changed")).toContainText("Ananya Krishnan");
  const rcu = task(page, "VT-RCU");
  await expect(rcu.getByTestId("verification-status")).toHaveText("Proposed");
  await expect(rcu.getByTestId("verification-outcome")).toHaveText("—");
  await expect(rcu.getByTestId("verification-changed")).toHaveText("Not updated yet");
});

test("the summary counts the needed verifications by status, and they add up", async ({ page }) => {
  await open(page);
  await expect(page.getByTestId("verifications-total")).toHaveText("5 verifications");
  const counts = page.getByTestId("verifications-count");
  await expect(counts).toHaveCount(5);
  const byStatus = await counts.evaluateAll((els) =>
    els.map((e) => [e.getAttribute("data-status"), e.querySelector(".tabular")?.textContent]),
  );
  expect(byStatus).toEqual([
    ["proposed", "3"],
    ["initiated", "1"],
    ["report_received", "1"],
    ["read", "0"],
    ["reviewed", "0"],
  ]);
  await expect(page.getByTestId("verifications-outcome")).toHaveText("Not clear · 1");
});

test("a report received for a check is shown on it and offered to be linked with its update", async ({
  page,
}) => {
  const api = await open(page);
  const residence = task(page, "VT-FIR-A1");
  await expect(residence.getByTestId("verification-report-on-file")).toHaveText(
    "Report received: residence-fi-report.pdf · pages 1 to 2",
  );
  // A check no report answers shows none.
  await expect(task(page, "VT-FIO-A1").getByTestId("verification-report-on-file")).toHaveCount(0);

  await residence.getByTestId("verification-update").click();
  const dialog = page.getByTestId("verification-dialog");
  await dialog.getByTestId("verification-link-report").click();
  // Linking the report also moves the check to "report received", where an outcome can be recorded.
  await expect(dialog.getByTestId("verification-field-status").locator("select")).toHaveValue(
    "report_received",
  );
  await expect(dialog.getByTestId("verification-link-report")).toHaveCount(0);
  await dialog.getByTestId("verification-field-outcome").locator("select").selectOption("positive");
  await dialog.getByTestId("verification-reason").fill("FI report received");
  await dialog.getByTestId("verification-save").click();
  await expect(dialog).toHaveCount(0);
  await expect(residence.getByTestId("verification-document")).toContainText(
    "residence-fi-report.pdf",
  );
  await expect(residence.getByTestId("verification-report-on-file")).toHaveCount(0);
  expect(api.verificationChanges[0]?.body).toMatchObject({
    status: "report_received",
    outcome: "positive",
    document_id: "lap-doc-fi",
  });
});

test("a property taken off the appraisal keeps its verifications, no longer needed", async ({
  page,
}) => {
  await open(page);
  const gone = group(page, "p2");
  await expect(gone).toHaveAttribute("data-removed", "true");
  await expect(gone).toContainText("This property is no longer on the appraisal.");
  await expect(gone.getByTestId("verification")).toHaveCount(2);
  await expect(gone.getByTestId("verification-not-needed")).toHaveText([
    "No longer needed",
    "No longer needed",
  ]);
});

test("Update sends only what changed, with the reason, and the row shows what came back", async ({
  page,
}) => {
  const api = await open(page);
  await task(page, "VT-RCU").getByTestId("verification-update").click();
  const dialog = page.getByTestId("verification-dialog");
  await expect(dialog).toBeVisible();
  const save = dialog.getByTestId("verification-save");
  await expect(save).toBeDisabled();
  // Before the report is received there is no outcome to record.
  await expect(dialog.getByTestId("verification-field-outcome").locator("select")).toBeDisabled();
  await expect(dialog.getByTestId("verification-outcome-locked")).toBeVisible();

  await dialog.getByTestId("verification-field-status").locator("select").selectOption("initiated");
  await dialog.getByTestId("verification-field-vendor").locator("input").fill("Shah Risk Services");
  await dialog.getByTestId("verification-field-initiated").locator("input").fill("2026-12-01");
  await expect(save).toBeDisabled();
  await dialog.getByTestId("verification-reason").fill("ok");
  await expect(save).toBeDisabled();
  await dialog.getByTestId("verification-reason").fill("Sampling sent to the RCU vendor");
  await expect(save).toBeEnabled();
  await save.click();
  await expect(dialog).toHaveCount(0);

  const rcu = task(page, "VT-RCU");
  await expect(rcu.getByTestId("verification-status")).toHaveText("Initiated");
  await expect(rcu.getByTestId("verification-vendor")).toHaveText("Shah Risk Services");
  await expect(rcu.getByTestId("verification-initiated")).toHaveText("1 Dec 2026");
  await expect(rcu.getByTestId("verification-changed")).toContainText("Ananya Krishnan");
  expect(api.verificationChanges).toEqual([
    {
      caseId: LAP_CASE,
      taskId: "VT-RCU",
      body: {
        status: "initiated",
        vendor: "Shah Risk Services",
        date_initiated: "2026-12-01",
        reason: "Sampling sent to the RCU vendor",
      },
    },
  ]);
});

test("an outcome is recorded once the report is received", async ({ page }) => {
  const api = await open(page);
  await task(page, "VT-TECH-P1").getByTestId("verification-update").click();
  const dialog = page.getByTestId("verification-dialog");
  const outcome = dialog.getByTestId("verification-field-outcome").locator("select");
  await expect(outcome).toBeDisabled();
  await dialog
    .getByTestId("verification-field-status")
    .locator("select")
    .selectOption("report_received");
  await expect(outcome).toBeEnabled();
  await outcome.selectOption("negative");
  await dialog.getByTestId("verification-field-document").locator("select").selectOption({
    label: "valuation-report.pdf · page 1",
  });
  await dialog.getByTestId("verification-reason").fill("Valuation report received");
  await dialog.getByTestId("verification-save").click();
  await expect(dialog).toHaveCount(0);
  const row = task(page, "VT-TECH-P1");
  await expect(row.getByTestId("verification-outcome")).toHaveText("Negative");
  await expect(row.getByTestId("verification-outcome")).toHaveAttribute("data-outcome", "negative");
  await expect(row.getByTestId("verification-document")).toContainText("valuation-report.pdf");
  await expect(page.getByTestId("verifications-outcome")).toHaveText([
    "Negative · 1",
    "Not clear · 1",
  ]);
  expect(api.verificationChanges[0]?.body).toMatchObject({
    status: "report_received",
    outcome: "negative",
    document_id: "lap-doc-valuation",
  });
});

test("the engine's refusal is shown in the box and the verification stays as it was", async ({
  page,
}) => {
  const api = withLapVerifications(withLapOverview(new MockApi()));
  api.on("PATCH", /\/verifications\//, () => ({
    status: 409,
    json: { detail: "an outcome is recorded only once the report is received" },
  }));
  await open(page, api);
  await task(page, "VT-LEGAL-P1").getByTestId("verification-update").click();
  const dialog = page.getByTestId("verification-dialog");
  await dialog.getByTestId("verification-field-remarks").locator("textarea").fill("Checked again");
  await dialog.getByTestId("verification-reason").fill("Remarks after the call");
  await dialog.getByTestId("verification-save").click();
  await expect(dialog.getByTestId("verification-error")).toHaveText(
    "an outcome is recorded only once the report is received",
  );
  await expect(dialog).toBeVisible();
  await dialog.getByTestId("verification-cancel").click();
  await expect(task(page, "VT-LEGAL-P1").getByTestId("verification-remarks")).toContainText(
    "Title chain has a gap",
  );
});

test("a role without the permission to create appraisals reads them but cannot update", async ({
  page,
}) => {
  const api = withLapVerifications(withLapOverview(new MockApi()));
  await signedIn(page, api, MANAGER);
  await page.goto(PATH);
  const update = task(page, "VT-RCU").getByTestId("verification-update");
  await expect(update).toBeDisabled();
  await expect(update).toHaveAttribute(
    "title",
    "Updating a verification needs the permission to create appraisals.",
  );
});

test("a business banking case has no Verifications step, and its address says so", async ({
  page,
}) => {
  const api = new MockApi();
  await signedIn(page, api);
  await page.goto(`/appraisals/${KESTREL}`);
  await expect(page.getByTestId("stage-progress")).toBeVisible();
  await expect(page.getByTestId("stage-verifications")).toHaveCount(0);
  await expect(page.getByTestId("stage-progress")).not.toContainText("Verifications");

  await page.goto(`/appraisals/${KESTREL}/verifications`);
  await expect(page.getByTestId("tab-not-used")).toHaveAttribute("data-step", "verifications");
  await expect(page.getByTestId("tab-not-used")).toContainText(
    "Verifications is used only for a loan against property appraisal.",
  );
  await expect(page.getByTestId("verifications")).toHaveCount(0);
  expect(api.calls.filter((c) => c.key.includes("/verifications"))).toEqual([]);
});

test("on a phone the verifications stack and the page does not scroll sideways", async ({
  page,
}) => {
  await page.setViewportSize({ width: 400, height: 860 });
  await open(page);
  await expect(task(page, "VT-LEGAL-P1")).toBeVisible();
  expect(await scrollsSideways(page)).toBe(false);
});

test("what the report says is shown with its evidence, its awaiting-review marks and the related documents", async ({
  page,
}) => {
  await open(page);
  const legal = task(page, "VT-LEGAL-P1");
  await expect(legal.getByTestId("verification-flagged")).toHaveText("Needs review");
  const panel = page.locator('[data-testid="verification-panel"][data-id="VT-LEGAL-P1"]');
  await expect(panel.getByTestId("verification-read-outcome")).toHaveAttribute(
    "data-outcome",
    "not_clear",
  );
  await expect(panel.getByTestId("verification-read-outcome")).toContainText("Not clear");
  const advocate = panel.locator('[data-testid="report-value"][data-field="advocate"]');
  await expect(advocate).toContainText("Gokhale and Associates, Advocates");
  await expect(advocate).toContainText("page 1");
  // A key field the report does not have is shown as not read, never left out.
  await expect(
    panel.locator('[data-testid="report-value"][data-field="encumbrances_found"]'),
  ).toContainText("Not read");
  // A value a person has still to confirm is marked.
  const opinion = panel.locator('[data-testid="report-value"][data-field="opinion"]');
  await expect(opinion).toHaveAttribute("data-awaiting", "true");
  await expect(opinion.getByTestId("report-awaiting")).toContainText("Awaiting review");
  // The header and the two rows read from the chain of title.
  await expect(
    panel.locator('[data-testid="report-table"][data-table="chain_of_title"] [role="row"]'),
  ).toHaveCount(3);
  await expect(panel.getByTestId("report-related-missing")).toContainText("CERSAI search");
  // The panel hides and shows again.
  await legal.getByTestId("verification-report-toggle").click();
  await expect(panel).toHaveCount(0);
  await legal.getByTestId("verification-report-toggle").click();
  await expect(panel).toBeVisible();
  // A check with no report linked has no panel to open.
  await expect(task(page, "VT-FIO-A1").getByTestId("verification-report-toggle")).toHaveCount(0);
});

test("risk containment shows no list of documents on the screen", async ({ page }) => {
  const api = withLapVerifications(withLapOverview(new MockApi()));
  await open(page, api);
  await expect(task(page, "VT-RCU")).toBeVisible();
  await expect(page.getByTestId("rcu-pack")).toHaveCount(0);
  await expect(task(page, "VT-RCU").getByTestId("verification-report-toggle")).toHaveCount(0);
});

test("the outcome box offers the outcome read from the report and records it only when saved", async ({
  page,
}) => {
  const api = withLapVerifications(withLapOverview(new MockApi()));
  const view = api.lapVerifications.get(LAP_CASE);
  const legal = view?.tasks.find((x) => x.id === "VT-LEGAL-P1");
  if (legal) legal.outcome = null;
  await open(page, api);
  await task(page, "VT-LEGAL-P1").getByTestId("verification-update").click();
  const dialog = page.getByTestId("verification-dialog");
  const outcome = dialog.getByTestId("verification-field-outcome").locator("select");
  await expect(outcome).toHaveValue("not_clear");
  await expect(dialog.getByTestId("verification-outcome-read")).toContainText("Not clear");
  // Only the outcomes of a legal verification are offered.
  await expect(outcome.locator("option")).toHaveText([
    "Not recorded",
    "Clear",
    "Clear with conditions",
    "Not clear",
  ]);
  // Confirming it is a change: the read outcome is not yet the recorded one.
  await dialog.getByTestId("verification-reason").fill("Opinion checked on page 6");
  await dialog.getByTestId("verification-save").click();
  await expect(dialog).toHaveCount(0);
  expect(api.verificationChanges[0]?.body).toMatchObject({ outcome: "not_clear" });
});
