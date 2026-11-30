// The Overview, a stand-up view of the case, the same for a case created or not: the case progress
// (where the case stands through every step, and the one thing to do next), then document readiness
// folded into one line that opens to whether it can go to credit review, the counts and every
// document under its section, then what waits for a decision.
// The requirement list itself lives on the Files and Document readiness steps.
import { expect, test, type Page } from "@playwright/test";
import { KESTREL, MANAGER, SAFFRON } from "./fixtures/data";
import { MockApi, signedIn } from "./support/api";

test.use({ viewport: { width: 1440, height: 900 } });

async function overview(page: Page, api = new MockApi(), caseId = KESTREL) {
  await signedIn(page, api);
  await page.goto(`/appraisals/${caseId}`);
  await expect(page.getByTestId("case-progress")).toBeVisible();
  return api;
}

/** Open the folded document readiness. */
async function openReadiness(page: Page) {
  await page.getByTestId("journey-folded").locator("summary").click();
  await expect(page.getByTestId("journey-readiness")).toBeVisible();
}

/** The engine says the case is not created yet. */
function notCreated(api: MockApi, caseId = KESTREL) {
  api.on("GET", new RegExp(`^/api/cases/${caseId}/progress$`), () => ({
    json: {
      ...api.progress(caseId),
      gate: {
        open: false,
        can_open: false,
        open_exceptions: 0,
        blocking_open: 2,
        score_pct: 58,
        gate_pct: 85,
        blockers: ["blocking"],
      },
    },
  }));
  return api;
}

const scoreOf = async (page: Page, testId: string) =>
  /(\d+(?:\.\d)?)%/.exec((await page.getByTestId(testId).textContent()) ?? "")?.[1];

test("the Overview opens on the case progress, with document readiness folded under it", async ({
  page,
}) => {
  await overview(page);
  const folded = page.getByTestId("journey-folded");
  await expect(folded).toContainText("2 of 9 requirements satisfied");
  await expect(page.getByTestId("journey-readiness")).toBeHidden();
  await openReadiness(page);
  const status = page.getByTestId("journey-verdict");
  await expect(status).toHaveAttribute("data-state", "not_ready");
  await expect(status).toContainText(
    /Not ready for credit review: .*85% review gate, \d+ blocking/,
  );
  // The same score as the case header.
  expect(await scoreOf(page, "journey-verdict")).toBe(
    await scoreOf(page, "header-readiness-score"),
  );
  // A stand-up view: the status, document readiness and what waits; no requirement list here.
  await expect(page.getByTestId("journey-readiness")).toBeVisible();
  await expect(page.getByTestId("waiting-decision")).toBeVisible();
  await expect(page.getByTestId("document-checklist")).toHaveCount(0);
  await expect(page.getByTestId("journey-item")).toHaveCount(0);
});

test("document readiness opens on its counts: every requirement once, the rest by why", async ({
  page,
}) => {
  await overview(page);
  await openReadiness(page);
  const panel = page.getByTestId("readiness-panel-readiness");
  await expect(panel).toBeVisible();
  await expect(panel.getByTestId("document-readiness-total")).toHaveText("2 / 9");
  await expect(panel.getByTestId("document-readiness-satisfied")).toContainText(/2\s*Satisfied/);
  await expect(panel.getByTestId("document-readiness-not_satisfied")).toContainText(
    /7\s*Not satisfied/,
  );
  await expect(panel.getByTestId("document-readiness-breakdown")).toContainText(
    "Of the 7 not satisfied",
  );
  await expect(panel.getByTestId("document-readiness-missing")).toContainText(/Missing\s*2/);
  await expect(panel.getByTestId("document-readiness-insufficient")).toContainText(
    /Insufficient\s*4/,
  );
  await expect(panel.getByTestId("document-readiness-in_review")).toContainText(/In review\s*1/);
  await expect(panel.getByTestId("document-readiness-blocking")).toHaveText(
    "Blocking credit review: 2",
  );
  // Figures to read, not filters: nothing below them to filter.
  await expect(panel.getByRole("button")).toHaveCount(0);
});

test("document readiness and document status are shown one under the other", async ({ page }) => {
  await overview(page);
  await openReadiness(page);
  const readiness = page.getByTestId("readiness-panel-readiness");
  const status = page.getByTestId("readiness-panel-status");
  await expect(readiness).toContainText("Document readiness");
  await expect(status).toContainText("Document status");
  await expect(readiness).toBeVisible();
  await expect(status.getByTestId("document-status-item").first()).toBeVisible();
  // No tabs: both at once, the counts first and the documents under them.
  await expect(page.getByRole("tablist")).toHaveCount(0);
  const top = async (l: typeof readiness) => (await l.boundingBox())!.y;
  expect(await top(status)).toBeGreaterThan(await top(readiness));
  // Each as wide as the other.
  expect((await status.boundingBox())!.width).toBe((await readiness.boundingBox())!.width);
});

test("document status names every document under its section, with its mark and its word", async ({
  page,
}) => {
  await overview(page);
  await openReadiness(page);
  const sections = page.getByTestId("document-status-section");
  expect(await sections.evaluateAll((els) => els.map((e) => e.dataset["section"]))).toEqual([
    "Constitution and KYC",
    "Financials",
    "Banking and operations",
    "Collateral and security",
  ]);
  await expect(page.getByTestId("document-status-item")).toHaveCount(9);
  const rows = sections
    .filter({ hasText: "Constitution and KYC" })
    .getByTestId("document-status-item");
  expect(await rows.evaluateAll((els) => els.map((e) => e.dataset["status"]))).toEqual([
    "satisfied",
    "insufficient",
    "missing",
  ]);
  await expect(rows.nth(0)).toContainText("Certificate of incorporation");
  await expect(rows.nth(0)).toContainText("Satisfied");
  await expect(rows.nth(2)).toContainText("KYC of directors");
  await expect(rows.nth(2)).toContainText("Missing");
  await expect(rows.nth(2)).toContainText("Blocks credit review");
  // Every row has its mark; no section says "x of y satisfied" instead of naming them.
  for (const marks of await page
    .getByTestId("document-status-item")
    .evaluateAll((els) => els.map((e) => e.querySelectorAll("svg").length)))
    expect(marks).toBe(1);
  await expect(page.getByTestId("journey-readiness")).not.toContainText(/\d+ of \d+ satisfied/);
});

test("the Overview and the Document readiness step count the same requirements", async ({
  page,
}) => {
  await overview(page);
  await openReadiness(page);
  await expect(page.getByTestId("document-readiness-total")).toHaveText("2 / 9");
  await page.goto(`/appraisals/${KESTREL}/completeness`);
  await expect(page.getByTestId("checklist-filter-all")).toHaveText("All (9)");
  await expect(page.getByTestId("checklist-filter-not_satisfied")).toHaveText("Not satisfied (7)");
  await expect(page.getByTestId("checklist-filter-satisfied")).toHaveText("Satisfied (2)");
  await expect(page.getByTestId("checklist-filter-blocking")).toHaveText(
    "Blocks credit review (2)",
  );
});

test("a case ready for credit says so", async ({ page }) => {
  await overview(page, new MockApi(), SAFFRON);
  await openReadiness(page);
  const status = page.getByTestId("journey-verdict");
  await expect(status).toHaveAttribute("data-state", "ready");
  await expect(status).toContainText("Ready for credit review");
  await expect(page.getByTestId("document-readiness-total")).toHaveText("9 / 9");
  await expect(page.getByTestId("journey-readiness")).toContainText(
    "Every requirement is satisfied.",
  );
});

test("a provisional checklist says so over the counts", async ({ page }) => {
  const api = new MockApi();
  api.checklists.set(KESTREL, { ...api.checklists.get(KESTREL)!, provisional: true });
  await overview(page, api);
  await openReadiness(page);
  await expect(page.getByTestId("journey-provisional")).toContainText("provisional");
  await expect(page.getByTestId("document-readiness-total")).toBeVisible();
});

test("on a phone the counts and the documents fit, and nothing scrolls sideways", async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await overview(page);
  await openReadiness(page);
  await expect(page.getByTestId("document-readiness-total")).toHaveText("2 / 9");
  await page.getByTestId("document-status-item").first().scrollIntoViewIfNeeded();
  await expect(page.getByTestId("document-status-item").first()).toBeVisible();
  const sideways = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(sideways).toBe(false);
});

test("before the case is created, the steps after the documents wait for it", async ({ page }) => {
  await overview(page, notCreated(new MockApi()));
  const card = page.getByTestId("case-progress");
  const docs = card.locator('[data-row="completeness"]');
  await expect(docs).toHaveAttribute("data-state", "open");
  await expect(docs).toContainText("2 of 9 requirements satisfied");
  await expect(docs.getByTestId("case-progress-blocking")).toHaveText("· 2 block credit review");
  for (const key of ["crossVerification", "policy", "outputs", "rating", "submission"]) {
    const row = card.locator(`[data-row="${key}"]`);
    await expect(row).toHaveAttribute("data-state", "waiting");
    await expect(row).toContainText("After the case is created");
  }
  await expect(card.getByTestId("case-progress-next")).toHaveAttribute("data-to", "completeness");
  await expect(card.getByTestId("case-progress-next")).toHaveText("Next: complete the documents");
  // One way on: the card's, not a second bar under it.
  await expect(page.getByTestId("next-step")).toHaveCount(0);
  await expect(page.getByTestId("journey-folded-blocking")).toHaveText("· 2 block credit review");
});

test("before any document is in, the case progress waits for documents instead of scoring 0", async ({
  page,
}) => {
  const api = notCreated(new MockApi());
  api.documents.set(KESTREL, []);
  await overview(page, api);
  const docs = page.getByTestId("case-progress").locator('[data-row="completeness"]');
  await expect(docs).toContainText("Waiting for documents");
  await expect(page.getByTestId("case-progress-next")).toHaveAttribute("data-to", "documents");
  await expect(page.getByTestId("case-progress-next")).toHaveText("Next: upload the documents");
  // No counts until there is something to count.
  await expect(page.getByTestId("journey-folded")).toHaveCount(0);
  const header = page.getByTestId("header-readiness");
  await expect(header).toHaveAttribute("data-state", "waiting-documents");
  await expect(header).toContainText("Waiting for documents");
  await expect(header).not.toContainText("%");
  await expect(page.getByTestId("header-blocking")).toHaveCount(0);
});

test("while the documents are read, the case progress says so and counts them", async ({
  page,
}) => {
  const api = notCreated(new MockApi());
  const docs = api.documents.get(KESTREL)!;
  api.documents.set(KESTREL, [{ ...docs[0]!, status: "received" }, ...docs.slice(1)]);
  await overview(page, api);
  const row = page.getByTestId("case-progress").locator('[data-row="completeness"]');
  await expect(row).toHaveAttribute("data-state", "waiting");
  await expect(row).toContainText(new RegExp(`Reading the documents \\(\\d+ of ${docs.length}\\)`));
  await expect(page.getByTestId("journey-folded")).toHaveCount(0);
  await expect(page.getByTestId("header-readiness")).toContainText(
    new RegExp(`Reading documents · \\d+ of ${docs.length}`),
  );
  await expect(page.getByTestId("header-blocking")).toHaveCount(0);
});

test("when the checklist cannot be read the Overview says so and offers a retry", async ({
  page,
}) => {
  const api = new MockApi();
  api.on("GET", new RegExp(`^/api/cases/${KESTREL}/checklist$`), () => ({
    status: 500,
    json: { detail: "down" },
  }));
  await signedIn(page, api);
  await page.goto(`/appraisals/${KESTREL}`);
  const notice = page.getByTestId("journey-verdict");
  await expect(notice).toHaveAttribute("data-state", "error", { timeout: 15_000 });
  await expect(notice.getByRole("button")).toBeVisible();
});

test("the case trail reads as milestones by day: who emailed whom, and one line per upload sitting", async ({
  page,
}) => {
  await overview(page);
  const trail = page.getByTestId("case-trail");
  await expect(trail).toContainText("Case trail");
  await expect(trail.getByTestId("trail-day")).toHaveCount(2);
  const items = trail.getByTestId("trail-item");
  await expect(items).toHaveCount(5);
  await expect(items.first()).toHaveAttribute("data-kind", "message.send");
  await expect(items.first()).toContainText("Ananya Krishnan emailed accounts@kestrel.example");
  await expect(items.first()).toContainText("“Documents needed for your application”");
  await expect(items.nth(1)).toContainText("Ananya Krishnan decided Uncertain split: Confirm");
  // The upload and the processing that read it are one line that names the files, even with the stage change
  // logged between them.
  await expect(items.nth(2)).toHaveAttribute("data-kind", "upload");
  await expect(items.nth(2)).toContainText("Arjun Deshpande uploaded 4 files, all read");
  await expect(items.nth(2)).toContainText("pan.pdf, gst.pdf, itr.pdf +1 more");
  await expect(items.nth(3)).toContainText("Moved from Intake to Documents");
  await expect(items.last()).toContainText("Arjun Deshpande created the appraisal");
  await expect(trail).not.toContainText("system");
});

test("the case trail says so when nothing has been recorded", async ({ page }) => {
  const api = new MockApi().on("GET", new RegExp(`^/api/cases/${KESTREL}/trail$`), () => ({
    json: { entries: [], next_before: null },
  }));
  await overview(page, api);
  await expect(page.getByTestId("case-trail")).toContainText(
    "Nothing has been recorded on this appraisal yet.",
  );
  await expect(page.getByTestId("trail-more")).toHaveCount(0);
});

test("the info button opens a milestone's details: the email's full text, every file of an upload", async ({
  page,
}) => {
  await overview(page);
  const items = page.getByTestId("case-trail").getByTestId("trail-item");
  const email = items.first();
  await expect(email.getByTestId("trail-details")).toHaveCount(0);
  await email.getByTestId("trail-info").click();
  await expect(email.getByTestId("trail-info")).toHaveAttribute("aria-expanded", "true");
  const details = email.getByTestId("trail-details");
  await expect(details).toContainText("accounts@kestrel.example");
  await expect(details).toContainText("Please send the audited financials for FY 2024-25.");
  await expect(details).toContainText("Ananya Krishnan");

  const upload = items.nth(2);
  await upload.getByTestId("trail-info").click();
  await expect(upload.getByTestId("trail-detail-file")).toHaveCount(4);
  await expect(upload.getByTestId("trail-details")).toContainText("bank.pdf");
  await expect(upload.getByRole("link", { name: "Open Files" })).toBeVisible();
  // Closing it again hides it.
  await upload.getByTestId("trail-info").click();
  await expect(upload.getByTestId("trail-details")).toHaveCount(0);
});

test("an unanswered email offers a reminder, drafted from it; once sent it heads the trail", async ({
  page,
}) => {
  const api = await overview(page);
  const trail = page.getByTestId("case-trail");
  const email = trail.getByTestId("trail-item").first();
  await expect(email.getByTestId("trail-follow-up")).toHaveAttribute("data-state", "awaiting");
  await expect(email.getByTestId("trail-follow-up")).toContainText("Awaiting the customer's reply");
  await email.getByTestId("trail-remind").click();

  const dialog = page.getByTestId("trail-reminder");
  await expect(dialog.getByTestId("reminder-to")).toHaveValue("accounts@kestrel.example");
  await expect(dialog.getByTestId("reminder-subject")).toHaveValue(
    "Reminder: Documents needed for your application",
  );
  await expect(dialog.getByTestId("reminder-body")).toHaveValue(
    /This is a reminder of our email of/,
  );
  await expect(dialog.getByTestId("reminder-body")).toHaveValue(
    /Please send the audited financials for FY 2024-25\./,
  );
  await dialog.getByTestId("reminder-send").click();
  await expect(dialog).toBeHidden();

  const sent = api.calls.filter((c) => c.key === `POST /api/cases/${KESTREL}/messages`);
  expect(sent).toHaveLength(1);
  expect(sent[0]!.body).toMatchObject({
    to: "accounts@kestrel.example",
    subject: "Reminder: Documents needed for your application",
  });
  const items = trail.getByTestId("trail-item");
  await expect(items.first()).toContainText("Ananya Krishnan emailed accounts@kestrel.example");
  await expect(items.first()).toContainText("Reminder: Documents needed for your application");
  // The first email is now followed up, so it offers no second reminder.
  await expect(items.nth(1).getByTestId("trail-follow-up")).toHaveAttribute(
    "data-state",
    "followed",
  );
  await expect(items.nth(1).getByTestId("trail-remind")).toHaveCount(0);
});

test("an email followed by files from the customer says so, and a role that cannot send offers no reminder", async ({
  page,
}) => {
  const api = new MockApi();
  api.user = MANAGER;
  api.trail.entries.unshift({
    seq: 20,
    at: "2026-10-04T09:00:00+00:00",
    actor: "arjun-deshpande",
    actor_name: "Arjun Deshpande",
    case_id: KESTREL,
    action: "files.uploaded",
    detail: { files: ["F-9", "F-10"], file_names: ["fs-2025.pdf", "fs-2024.pdf"] },
  } as (typeof api.trail.entries)[number]);
  await overview(page, api);
  const email = page
    .getByTestId("case-trail")
    .locator('[data-testid="trail-item"][data-kind="message.send"]');
  await expect(email.getByTestId("trail-follow-up")).toHaveAttribute("data-state", "answered");
  await expect(email.getByTestId("trail-follow-up")).toContainText(
    "Customer sent 2 file(s) after this",
  );

  api.trail.entries.shift();
  await page.reload();
  await expect(email.getByTestId("trail-follow-up")).toHaveAttribute("data-state", "awaiting");
  await expect(email.getByTestId("trail-remind")).toHaveCount(0);
});
