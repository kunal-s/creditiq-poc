// Loan against property: the query list on Document readiness (L-08, L-14.3). An item that dropped out
// because it no longer applies is shown as "No longer needed", apart from one that was met
// ("Resolved"); neither is in the list sent to the customer. Business banking's list shows only
// "Resolved" (tc16-query-list.spec.ts, pipeline-trust.spec.ts). Every name here is fictional.
import { expect, test, type Page } from "@playwright/test";
import type { QueryItem } from "../src/api/types";
import { LAP_CASE, withLapCase } from "./fixtures/lapChecklist";
import { MockApi, signedIn } from "./support/api";

function query(id: string, text: string, extra: Partial<QueryItem> = {}): QueryItem {
  return {
    id,
    case_id: LAP_CASE,
    group: "documents_needed",
    text,
    source_kind: "checklist",
    source_ref: id,
    resolved: false,
    no_longer_needed: false,
    evidence: [],
    ...extra,
  };
}

const OPEN = [
  query("lap_pan_individual:a1", "PAN card of Nisha Kale, or Form 60 where there is no PAN."),
  query("lap_title_deed:p1", "Registered sale or conveyance deed of Property 1 (Pune 411038)."),
];
const MET = query("lap_itr:a1", "Income tax returns of Nisha Kale.", { resolved: true });
const GONE = [
  query("pan_entity", "PAN card of the borrowing entity.", {
    resolved: true,
    no_longer_needed: true,
  }),
  query("kyc_promoters", "KYC of every director, partner or proprietor.", {
    resolved: true,
    no_longer_needed: true,
  }),
];

async function openList(page: Page, items: QueryItem[]) {
  const api = withLapCase(new MockApi());
  api.queries.set(LAP_CASE, items);
  await signedIn(page, api);
  await page.goto(`/appraisals/${LAP_CASE}/completeness`);
  const list = page.getByTestId("query-list");
  await expect(list).toBeVisible();
  return list;
}

test("an item that no longer applies is counted and listed apart from one that was met", async ({
  page,
}) => {
  const list = await openList(page, [...OPEN, MET, ...GONE]);
  await expect(list).toContainText("2 open · 1 resolved · 2 no longer needed");
  const resolved = list.getByTestId("query-group-resolved");
  await expect(resolved).toContainText("Resolved · 1");
  await expect(resolved.getByTestId("query-item")).toHaveCount(1);
  const gone = list.getByTestId("query-group-no-longer-needed");
  await expect(gone).toContainText("No longer needed · 2");
  await expect(gone.getByTestId("query-item")).toHaveCount(2);
  await expect(gone.getByTestId("query-item").first()).toHaveAttribute(
    "data-no-longer-needed",
    "true",
  );
  await expect(gone.getByTestId("query-item").first()).toContainText("No longer needed");
  await expect(resolved.getByTestId("query-item")).toHaveAttribute(
    "data-no-longer-needed",
    "false",
  );
  await expect(resolved.getByTestId("query-item")).not.toContainText("No longer needed");
});

test("the open requests are numbered and exclude what no longer applies", async ({ page }) => {
  const list = await openList(page, [...OPEN, MET, ...GONE]);
  const asked = list.getByTestId("query-group-documents_needed");
  await expect(asked).toContainText("Documents needed · 2");
  await expect(asked.getByTestId("query-item")).toHaveCount(2);
  await expect(asked).not.toContainText("borrowing entity");
});

test("with nothing open, requests that no longer apply fold into one line", async ({ page }) => {
  const list = await openList(page, GONE);
  const folded = list.getByTestId("query-group-resolved");
  await expect(folded).toContainText("2 requests no longer needed");
  await expect(folded.getByTestId("query-item").first()).toBeHidden();
  await folded.getByText("Show", { exact: true }).click();
  await expect(folded.getByTestId("query-item").first()).toBeVisible();
  await expect(list.getByRole("button", { name: "Copy as email" })).toHaveCount(0);
});

test("a list with nothing that no longer applies reads as business banking's does", async ({
  page,
}) => {
  const list = await openList(page, [...OPEN, MET]);
  await expect(list).toContainText("2 open · 1 resolved");
  await expect(list).not.toContainText("no longer needed");
  await expect(list.getByTestId("query-group-no-longer-needed")).toHaveCount(0);
});
