// The Files tab: a person's corrections on a document. Its period, as read or as a person set it, and setting it
// where none was found; and the types the document's pages are read as, one or more, each a document of its own over
// the same pages, shown as one row, with where the reading again stands. Every change goes to the engine with its
// reason.
import { expect, test, type Page } from "@playwright/test";
import { DOCUMENTS, KESTREL, RM } from "./fixtures/data";
import { MockApi, signedIn } from "./support/api";

function withCorrections(api: MockApi, extra: typeof DOCUMENTS = []) {
  const docs = [...DOCUMENTS, ...extra].map((d) => {
    if (d.id === "doc-bank")
      return {
        ...d,
        period: { start: null, end: null, status: "not_found" as const, source: null, note: null },
      };
    // The registration page is also read as the first page of the bank statement's file part.
    if (d.id === "doc-gst") return { ...d, pages: [...d.pages, { ...d.pages[0]!, n: 3 }] };
    return d;
  });
  api.documents.set(KESTREL, docs);
  const sent: { url: string; body: unknown }[] = [];
  api.on("PUT", new RegExp(`^/api/cases/${KESTREL}/documents/doc-bank/types$`), (req) => {
    sent.push({ url: req.url(), body: req.postDataJSON() });
    return { json: { job_id: "job-1" } };
  });
  api.on("PUT", new RegExp(`^/api/cases/${KESTREL}/documents/doc-bank/period$`), (req) => {
    sent.push({ url: req.url(), body: req.postDataJSON() });
    return { json: { job_id: null } };
  });
  return { api, sent };
}

async function openBank(page: Page, api: MockApi, user = api.user) {
  await signedIn(page, api, user);
  await page.goto(`/appraisals/${KESTREL}/documents`);
  const row = page.locator("[data-testid='tree-document'][data-document-id='doc-bank']");
  await row.getByTestId("document-toggle").click();
  return row;
}

test("a period not found is said so and a person sets it with a reason", async ({ page }) => {
  const { api, sent } = withCorrections(new MockApi());
  const row = await openBank(page, api);
  const period = row.getByTestId("document-period");
  await expect(period).toHaveAttribute("data-status", "not_found");
  await expect(period).toContainText("Not found on the document");
  await row.getByTestId("period-set-open").click();
  await expect(row.getByTestId("period-save")).toBeDisabled();
  await row.getByTestId("period-start").fill("2025-04-01");
  await row.getByTestId("period-end").fill("2026-03-31");
  await row.getByTestId("period-reason").fill("Printed in the statement's header.");
  await row.getByTestId("period-save").click();
  await expect
    .poll(() => sent.map((s) => s.body))
    .toEqual([
      { start: "2025-04-01", end: "2026-03-31", reason: "Printed in the statement's header." },
    ]);
});

test("the pages are not listed one by one; the change of type names the pages it reads", async ({
  page,
}) => {
  const { api } = withCorrections(new MockApi());
  const row = await openBank(page, api);
  await expect(row.getByTestId("document-page")).toHaveCount(0);
  await row.getByTestId("type-change-open").click();
  await expect(row.getByTestId("type-change-pages")).toContainText(
    "Read again from p3–9 of the file.",
  );
});

test("a document is given a second type with a reason, and the pages are read again", async ({
  page,
}) => {
  const { api, sent } = withCorrections(new MockApi());
  const row = await openBank(page, api);
  await row.getByTestId("type-change-open").click();
  const option = (id: string) =>
    row.locator(`[data-testid='type-change-option'][data-type-id='${id}']`);
  await expect(option("bank_statement")).toBeChecked();
  await expect(row.getByTestId("type-change-save")).toBeDisabled();
  await row.getByTestId("type-change-filter").fill("ITR");
  // The type already chosen stays in sight whatever the filter says.
  await expect(row.getByTestId("type-change-option")).toHaveCount(2);
  await option("itr_ack").check();
  await expect(row.getByTestId("type-change-save")).toBeDisabled();
  await row.getByTestId("type-change-reason").fill("The return's acknowledgement is bound in.");
  await row.getByTestId("type-change-save").click();
  await expect(row.getByTestId("type-change-save")).toHaveCount(0);
  expect(sent.map((s) => s.body)).toEqual([
    {
      type_ids: ["bank_statement", "itr_ack"],
      reason: "The return's acknowledgement is bound in.",
    },
  ]);
});

test("documents read from the same pages, one per type, are one row naming every type", async ({
  page,
}) => {
  const bank = DOCUMENTS.find((d) => d.id === "doc-bank")!;
  const second = {
    ...bank,
    id: "doc-bank-itr",
    classification: { ...bank.classification!, types: ["itr_ack"] },
  };
  const { api } = withCorrections(new MockApi(), [second]);
  const row = await openBank(page, api);
  await expect(row.getByTestId("document-type")).toContainText(
    "Bank statement + ITR acknowledgement",
  );
  await expect(
    page.locator("[data-testid='tree-document'][data-document-id='doc-bank-itr']"),
  ).toHaveCount(0);
  // The change of type is said once for the row.
  await expect(row.getByTestId("type-change-open")).toHaveCount(1);
});

test("a role that cannot decide sees the period and the pages without the actions", async ({
  page,
}) => {
  const { api } = withCorrections(new MockApi());
  const row = await openBank(page, api, RM);
  await expect(row.getByTestId("document-period")).toBeVisible();
  await expect(row.getByTestId("period-set-open")).toHaveCount(0);
  await expect(row.getByTestId("type-change-open")).toHaveCount(0);
});

const READING = {
  state: "reading" as const,
  types: ["bank_statement", "itr_ack"],
  job_id: "job-1",
};

test("while the pages are read again the row says so, and the type cannot be changed again", async ({
  page,
}) => {
  const bank = DOCUMENTS.find((d) => d.id === "doc-bank")!;
  const { api } = withCorrections(new MockApi());
  api.documents.set(
    KESTREL,
    api.documents.get(KESTREL)!.map((d) => (d.id === bank.id ? { ...d, type_change: READING } : d)),
  );
  const row = await openBank(page, api);
  const status = row.getByTestId("type-change-status");
  await expect(status).toHaveAttribute("data-state", "reading");
  await expect(status).toContainText("Reading again as Bank statement + ITR acknowledgement");
  await expect(row.getByTestId("type-change-locked")).toBeVisible();
  await expect(row.getByTestId("type-change-open")).toHaveCount(0);
  // Read to the end: the row stops saying so, and says once what the pages are now read as.
  api.documents.set(
    KESTREL,
    api.documents.get(KESTREL)!.map((d) => (d.id === bank.id ? { ...d, type_change: null } : d)),
  );
  await expect(page.getByText("Read again as Bank statement + ITR acknowledgement")).toBeVisible({
    timeout: 10_000,
  });
  await expect(status).toHaveCount(0);
  await expect(row.getByTestId("type-change-open")).toBeVisible();
});

test("pages that could not be read again say so on the row, and the type can be changed again", async ({
  page,
}) => {
  const bank = DOCUMENTS.find((d) => d.id === "doc-bank")!;
  const { api } = withCorrections(new MockApi());
  api.documents.set(
    KESTREL,
    api.documents
      .get(KESTREL)!
      .map((d) =>
        d.id === bank.id ? { ...d, type_change: { ...READING, state: "failed" as const } } : d,
      ),
  );
  const row = await openBank(page, api);
  await expect(row.getByTestId("type-change-status")).toHaveAttribute("data-state", "failed");
  await expect(row.getByTestId("type-change-status")).toContainText("Not read again as");
  await expect(row.getByTestId("type-change-open")).toBeVisible();
});
