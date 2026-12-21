// The opening Workbench reads its in-flight appraisals one page at a time (GET /api/dashboard), with the counts
// over every appraisal, and counts readiness in one request instead of one per appraisal.
import { expect, test } from "@playwright/test";
import type { CaseSummary } from "../src/api/types";
import { MockApi, signedIn } from "./support/api";

/** `n` more appraisals in progress, newest first, as the engine lists them. */
function more(api: MockApi, n: number): CaseSummary[] {
  const base = api.cases[0]!;
  const added = Array.from({ length: n }, (_, i) => ({
    ...base,
    id: `BBG-2026-${String(900 + i).padStart(6, "0")}`,
    borrower: `Paging Borrower ${i + 1} Pvt Ltd`,
    stage: "Documents" as const,
    open_review_items: 0,
  }));
  api.cases = [...added.reverse(), ...api.cases];
  return api.cases;
}

test("the Workbench pages through the appraisals in flight", async ({ page }) => {
  const api = new MockApi();
  const all = more(api, 22);
  const open = all.filter((c) => c.stage !== "Completed");
  await signedIn(page, api);

  await page.goto("/");
  const shown = page.getByTestId("workbench-page");
  const table = page.getByRole("table");
  await expect(shown).toHaveText(`1–10 of ${open.length}`);
  await expect(page.getByTestId("workbench-page-prev")).toBeDisabled();
  await expect(page.getByTestId("counter-in-progress-value")).toHaveText(String(open.length));
  await expect(table.getByText(open[0]!.borrower, { exact: true })).toBeVisible();
  await expect(page.getByText(open[10]!.borrower, { exact: true })).toHaveCount(0);

  await page.getByTestId("workbench-page-next").click();
  await expect(shown).toHaveText(`11–20 of ${open.length}`);
  await expect(table.getByText(open[10]!.borrower, { exact: true })).toBeVisible();
  await expect(page.getByText(open[0]!.borrower, { exact: true })).toHaveCount(0);

  await page.getByTestId("workbench-page-next").click();
  await expect(shown).toHaveText(`21–${open.length} of ${open.length}`);
  await expect(page.getByTestId("workbench-page-next")).toBeDisabled();

  // A filter starts again at the first page.
  await page.getByRole("button", { name: "With review items" }).click();
  const flagged = open.filter((c) => c.open_review_items > 0).length;
  await expect(shown).toHaveText(`1–${flagged} of ${flagged}`);

  // The Workbench asks for pages and one readiness count, never a checklist per appraisal.
  const keys = api.calls.map((c) => c.key);
  expect(keys.filter((k) => /^GET \/api\/cases\/[^/]+\/checklist$/.test(k))).toHaveLength(0);
  expect(api.called("GET", "/api/dashboard/readiness").length).toBeGreaterThan(0);
});

test("the Workbench's readiness counts arrive in one request", async ({ page }) => {
  const api = new MockApi();
  await signedIn(page, api);
  await page.goto("/");
  const counts = api.dashboardReadiness();
  await expect(page.getByTestId("counter-ready-value")).toHaveText(String(counts.ready));
  await expect(page.getByTestId("portfolio")).toContainText(String(counts.blocking));
  expect(api.called("GET", "/api/dashboard/readiness")).toHaveLength(1);
});
