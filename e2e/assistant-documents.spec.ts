// The case assistant asked about one document (board task 5): the "+" beside the question box lists the appraisal's
// documents by type, then those not identified; the choice shows as a chip above the box and goes to the service in the
// context, so it is a conversation of its own. A page an answer names opens the document there, "not confirmed" is
// marked, and any answer can be drafted into an email. The service is answered in the browser (no service, no model),
// as in e2e/assistant.spec.ts; the engine is the mock one.
import { expect, test, type Page, type Route } from "@playwright/test";
import { DOCUMENTS, KESTREL, RM, XV_DOCUMENTS, XV_DOCUMENT_TYPES } from "./fixtures/data";
import { MockApi, signedIn } from "./support/api";

const SERVICE = "http://localhost:8202";
const CORS = {
  "access-control-allow-origin": "*",
  "access-control-allow-headers": "authorization,content-type",
  "access-control-allow-methods": "GET,POST",
};

const ABOUT = {
  session_id: "s_1",
  turn_id: "t_1",
  terminal: "answer",
  text: "The type of this document was not identified, so nothing in it is confirmed. It prints Total current assets 651.00 (page 10, not confirmed).",
  use_case: "ask_document",
  format: "text",
  columns: [],
  rows: [],
  sources: [{ tool: "get_document_content", fetched_at: "2026-12-14T10:00:00" }],
  follow_ups: [],
};

const FIGURES = {
  ...ABOUT,
  text: "Balance sheet (bank stmt apr-mar.pdf) figures are for FY 2025-26.",
  use_case: "document_figures",
  format: "table",
  columns: ["label", "period", "amount", "page", "status"],
  rows: [
    {
      label: "Inventories",
      period: "FY 2025-26",
      amount: "2,16,00,000",
      page: "2",
      status: "confirmed",
    },
    {
      label: "Current liabilities",
      period: "FY 2025-26",
      amount: "3,21,00,000",
      page: "3",
      status: "not confirmed",
    },
  ],
};

const DRAFT = {
  ...ABOUT,
  use_case: "draft_email_from_answer",
  format: "draft",
  text: "Draft - not sent\nSubject: Your balance sheet\n\nDear [Name],\n\nThe balance sheet shows inventories of 2,16,00,000 (page 2). Please reply by [Date].\n\nKind regards,\n[Your name]",
  follow_ups: ["Send it"],
};

// How a bank statement's figures moved: the table is the service's own (laid out month by month by code), with only the
// columns its rows fill, and the key figures under the sentence.
const TREND = {
  ...ABOUT,
  text: "Credits peaked at 13.10 lakh in May 2025 and the closing balance moved from 4.56 lakh to 4.81 lakh. The June figures are not confirmed.\n\n- Period: **3 months, Apr 2025 to Jun 2025**\n- Credits in all: **36.50 lakh**\n- Cheques returned: **2** (**May 2025: 2**)",
  use_case: "document_trend",
  format: "table",
  columns: [
    "month",
    "credits",
    "debits",
    "closing_balance",
    "returned_cheques",
    "working",
    "page",
    "status",
  ],
  rows: [
    ["Apr 2025", "12.35 lakh", "11.20 lakh", "4.56 lakh", "0", "4", "confirmed"],
    ["May 2025", "13.10 lakh", "12.00 lakh", "5.66 lakh", "2", "6", "confirmed"],
    ["Jun 2025", "11.05 lakh", "11.90 lakh", "4.81 lakh", "0", "8", "not confirmed"],
  ].map(([month, credits, debits, closing, returned, page, status]) => ({
    month,
    credits,
    debits,
    closing_balance: closing,
    returned_cheques: returned,
    working: "12 credits and 30 debits added up; closing balance as printed on 2025-04-30",
    page,
    status,
  })),
  sources: [{ tool: "get_document_trend", fetched_at: "2026-12-14T10:00:00" }],
  // The pictures of the same months, as the service lays them out.
  charts: [
    {
      id: "flows",
      kind: "columns",
      categories: ["Apr 2025", "May 2025", "Jun 2025"],
      series: [
        { key: "credits", values: [12.35, 13.1, 11.05] },
        { key: "debits", values: [11.2, 12.0, 11.9] },
      ],
      unit: " lakh",
      decimals: 2,
    },
    {
      id: "balance",
      kind: "line",
      categories: ["Apr 2025", "May 2025", "Jun 2025"],
      series: [{ key: "closing_balance", values: [4.56, 5.66, 4.81] }],
      unit: " lakh",
      decimals: 2,
    },
    { id: "broken", kind: "columns", categories: ["Apr 2025"], series: "not a list" },
  ],
};

// Statements year on year: one bar for each line that moved by a percentage.
const YEARS = {
  ...ABOUT,
  text: "Revenue from operations rose and total borrowings fell.",
  use_case: "document_trend",
  format: "table",
  columns: ["label", "earlier", "later", "change", "change_percent"],
  rows: [
    {
      label: "Revenue from operations",
      earlier: "FY 2024-25: 21.99 cr",
      later: "FY 2025-26: 24.16 cr",
      change: "+2.17 cr",
      change_percent: "+9.9%",
    },
    {
      label: "Total borrowings",
      earlier: "FY 2024-25: 3.18 cr",
      later: "FY 2025-26: 2.83 cr",
      change: "−0.35 cr",
      change_percent: "−11.0%",
    },
  ],
  sources: [{ tool: "get_document_trend", fetched_at: "2026-12-14T10:00:00" }],
  charts: [
    {
      id: "change",
      kind: "change",
      unit: "%",
      decimals: 1,
      items: [
        {
          label: "Revenue from operations",
          value: 9.9,
          text: "+9.9%",
          detail: "FY 2024-25: 21.99 cr to FY 2025-26: 24.16 cr",
        },
        {
          label: "Total borrowings",
          value: -11.0,
          text: "−11.0%",
          detail: "FY 2024-25: 3.18 cr to FY 2025-26: 2.83 cr",
        },
      ],
    },
  ],
};

const sse = (events: [string, unknown][]) =>
  events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join("");

/** Answer the service with the replies in turn; remember each message and context the page sent. */
async function service(page: Page, replies: unknown[]) {
  const sent: { message: string; context: Record<string, string> }[] = [];
  await page.route(`${SERVICE}/**`, async (route: Route) => {
    const request = route.request();
    if (request.method() === "OPTIONS") return route.fulfill({ status: 204, headers: CORS });
    if (!request.url().endsWith("/chat")) {
      return route.fulfill({ status: 404, headers: CORS, body: "{}" });
    }
    sent.push(request.postDataJSON() as { message: string; context: Record<string, string> });
    return route.fulfill({
      status: 200,
      headers: { ...CORS, "content-type": "text/event-stream" },
      body: sse([
        ["session", { session_id: `s_${sent.length}` }],
        ["result", replies[Math.min(sent.length, replies.length) - 1]],
      ]),
    });
  });
  return sent;
}

async function openPanel(page: Page, tab = "documents") {
  await page.goto(`/appraisals/${KESTREL}/${tab}`);
  await page.getByTestId("assistant-launcher").click();
  const panel = page.getByTestId("copilot-panel");
  await expect(panel).toBeVisible();
  return panel;
}

async function choose(page: Page, group: string, file: string) {
  const panel = page.getByTestId("copilot-panel");
  await panel.getByTestId("copilot-attach").click();
  const menu = panel.getByTestId("copilot-attach-menu");
  await expect(menu).toBeVisible();
  await menu
    .getByTestId("copilot-attach-group")
    .filter({ has: page.getByText(group, { exact: true }) })
    .getByTestId("copilot-attach-option")
    .filter({ hasText: file })
    .click();
  await expect(menu).toHaveCount(0);
}

test("the + lists the appraisal's documents by type, then those not identified, each with its file and pages", async ({
  page,
}) => {
  await signedIn(page, new MockApi());
  await service(page, []);
  const panel = await openPanel(page);
  const plus = panel.getByTestId("copilot-attach");
  await expect(plus).toHaveAccessibleName("Ask about one document");
  await plus.click();
  const menu = panel.getByTestId("copilot-attach-menu");
  await expect(menu.getByText("Choose a document")).toBeVisible();
  const groups = menu.getByTestId("copilot-attach-group");
  await expect(groups.locator("p")).toHaveText([
    "Balance sheet",
    "Bank statement",
    "GST registration",
    "PAN (individual)",
    "Not identified",
  ]);
  await expect(groups.last().getByTestId("copilot-attach-option")).toHaveText("merged_docs.pdfp10");
  await expect(groups.nth(1).getByTestId("copilot-attach-option")).toHaveText(
    "merged_docs.pdfp3–9",
  );
  // Escape closes the list and leaves the panel open.
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
  await expect(panel).toBeVisible();
});

test("an analyst asks about a document nobody identified: its id goes in the context, 'not confirmed' is marked and a page opens the document there", async ({
  page,
}) => {
  await signedIn(page, new MockApi());
  const sent = await service(page, [ABOUT]);
  const panel = await openPanel(page);
  await choose(page, "Not identified", "merged_docs.pdf");

  const chip = panel.getByTestId("copilot-attached");
  await expect(chip).toContainText("Asking about");
  await expect(chip).toContainText("merged_docs.pdf");
  await expect(chip).toContainText("p10");
  // A new conversation about the document, with its own starting questions.
  await panel.getByRole("button", { name: "What is this document?" }).click();
  await expect(panel).toContainText("The type of this document was not identified");
  expect(sent[0]).toMatchObject({
    message: "What is this document?",
    context: { case_id: KESTREL, document_id: "doc-unc" },
  });
  await expect(panel.getByTestId("copilot-mark")).toHaveText("not confirmed");

  const link = panel.getByTestId("copilot-page-link");
  await expect(link).toHaveText("page 10");
  await expect(link).toHaveAccessibleName("Open page 10");
  await link.click();
  const viewer = page.getByTestId("evidence-viewer");
  await expect(viewer).toBeVisible();
  await expect(viewer).toContainText("Not identified");
});

test("a document's figures: each page opens the document, an unconfirmed figure is marked, and the answer drafts into an email", async ({
  page,
}) => {
  await signedIn(page, new MockApi());
  const sent = await service(page, [FIGURES, DRAFT]);
  const panel = await openPanel(page, "policy");
  await choose(page, "Balance sheet", "bank stmt apr-mar.pdf");
  const box = panel.getByRole("textbox", { name: "Ask about this appraisal" });
  await box.fill("List the financial figures in this document");
  await box.press("Enter");

  const rows = panel.getByTestId("copilot-row");
  await expect(rows).toHaveCount(2);
  await expect(rows.first().getByRole("term")).toHaveText(["Year", "Amount", "Page", "Status"]);
  await expect(rows.nth(1)).toContainText("Current liabilities");
  await expect(rows.nth(1).getByText("not confirmed", { exact: true })).toBeVisible();
  await rows.nth(1).getByTestId("copilot-page-link").click();
  await expect(page.getByTestId("evidence-viewer")).toBeVisible();
  await page
    .getByTestId("evidence-viewer")
    .getByRole("button", { name: "Close the evidence viewer" })
    .last()
    .click();
  await expect(page.getByTestId("evidence-viewer")).toHaveCount(0);

  const draft = panel.getByTestId("copilot-answer-action");
  await expect(draft).toHaveText("Draft an email from this answer");
  await draft.click();
  await expect(panel.getByTestId("copilot-draft")).toContainText("Dear [Name],");
  await expect(panel.getByRole("button", { name: "Send it" })).toBeVisible();
  await expect(panel.getByTestId("copilot-answer-action")).toHaveCount(0); // a draft is not drafted again
  expect(sent.map((s) => s.message)).toEqual([
    "List the financial figures in this document",
    "Draft an email from this answer",
  ]);
  expect(sent[1]?.context).toEqual({ case_id: KESTREL, document_id: "doc-bs" });
});

test("the starting questions follow the chosen document's type: a bank statement's, a tax return's, one not identified", async ({
  page,
}) => {
  const api = new MockApi();
  api.documents.set(KESTREL, [...DOCUMENTS, ...XV_DOCUMENTS.filter((d) => d.id === "doc-itr")]);
  api.documentTypes = XV_DOCUMENT_TYPES;
  await signedIn(page, api);
  await service(page, []);
  const panel = await openPanel(page);
  // The starting questions: the buttons listed above an empty conversation.
  const offered = panel.getByRole("listitem").getByRole("button");

  await choose(page, "Bank statement", "merged_docs.pdf");
  await expect(offered).toHaveText([
    "How did the monthly credits, debits and balance move?",
    "Were any cheques returned, and in which months?",
    "Whose account is this, and what period does it cover?",
  ]);

  await choose(page, "Income tax return", "f-itr");
  await expect(offered).toHaveText([
    "Which assessment year is this return for, and what total income does it show?",
    "What tax was due on this income, and how much was paid?",
    "Which form was filed, and on what date?",
  ]);

  await choose(page, "Not identified", "merged_docs.pdf");
  await expect(offered).toHaveText([
    "What is this document?",
    "List the financial figures in this document",
    "How did its figures change from the year before?",
    "What is the current ratio in this document?",
  ]);
});

test("a bank statement's months: the table, its working and key figures render, and a month's page opens the statement there", async ({
  page,
}) => {
  await signedIn(page, new MockApi());
  const sent = await service(page, [TREND]);
  const panel = await openPanel(page, "policy");
  await choose(page, "Bank statement", "merged_docs.pdf");
  await panel
    .getByRole("button", { name: "How did the monthly credits, debits and balance move?" })
    .click();

  const rows = panel.getByTestId("copilot-row");
  await expect(rows).toHaveCount(3);
  await expect(rows.first().getByRole("term")).toHaveText([
    "Credits",
    "Debits",
    "Closing balance",
    "Cheques returned",
    "Working",
    "Page",
    "Status",
  ]);
  await expect(rows.nth(1)).toContainText("May 2025");
  await expect(rows.nth(1)).toContainText("13.10 lakh");
  await expect(rows.first()).toContainText("closing balance as printed on 2025-04-30");
  await expect(rows.nth(2).getByText("not confirmed", { exact: true })).toBeVisible();
  await expect(panel.getByText("Cheques returned:")).toBeVisible();
  await expect(panel.getByText("36.50 lakh", { exact: true })).toBeVisible();
  expect(sent[0]).toMatchObject({
    message: "How did the monthly credits, debits and balance move?",
    context: { case_id: KESTREL, document_id: "doc-bank" },
  });

  // The months are also drawn: credits and debits side by side, the balance as a line; a chart that is not shaped as
  // expected is left out. The readout names the latest month until the pointer is on another.
  const charts = panel.getByTestId("copilot-chart");
  await expect(charts).toHaveCount(2);
  await expect(charts.first().getByRole("img")).toHaveAccessibleName(
    "Chart: Credits and debits by month. The same figures are in the table below.",
  );
  await expect(charts.first().getByTestId("copilot-chart-band")).toHaveCount(3);
  const readout = charts.first().getByTestId("copilot-chart-readout");
  await expect(readout).toHaveText("Jun 2025Credits11.05 lakhDebits11.90 lakh");
  await charts.first().getByTestId("copilot-chart-band").nth(1).hover();
  await expect(readout).toHaveText("May 2025Credits13.10 lakhDebits12.00 lakh");
  await expect(charts.nth(1)).toContainText("Closing balance by month");
  await expect(charts.nth(1).getByTestId("copilot-chart-readout")).toContainText("4.81 lakh");

  await rows.nth(2).getByTestId("copilot-page-link").click();
  await expect(page.getByTestId("evidence-viewer")).toBeVisible();
});

test("statements year on year: each line that moved by a percentage has a bar, a rise and a fall on either side of zero", async ({
  page,
}) => {
  await signedIn(page, new MockApi());
  await service(page, [YEARS]);
  const panel = await openPanel(page, "policy");
  await choose(page, "Balance sheet", "bank stmt apr-mar.pdf");
  const box = panel.getByRole("textbox", { name: "Ask about this appraisal" });
  await box.fill("How did its figures change from the year before?");
  await box.press("Enter");

  const chart = panel.getByTestId("copilot-chart");
  await expect(chart).toHaveCount(1);
  await expect(chart).toContainText("Change from the earlier year");
  const items = chart.getByTestId("copilot-chart-item");
  await expect(items).toHaveText(["Revenue from operations+9.9%", "Total borrowings−11.0%"]);
  await expect(items.first()).toHaveAttribute(
    "title",
    "FY 2024-25: 21.99 cr to FY 2025-26: 24.16 cr",
  );
  // The chart sits above the rows it is a picture of.
  await expect(panel.getByTestId("copilot-row")).toHaveCount(2);
  const top = async (id: string) =>
    (await panel.getByTestId(id).first().boundingBox())?.y ?? Number.NaN;
  expect(await top("copilot-chart")).toBeLessThan(await top("copilot-row"));
});

test("another document starts a new conversation; removing the chip returns to the appraisal's", async ({
  page,
}) => {
  await signedIn(page, new MockApi());
  const sent = await service(page, [ABOUT, ABOUT, ABOUT]);
  const panel = await openPanel(page);
  await choose(page, "Not identified", "merged_docs.pdf");
  await panel.getByRole("button", { name: "What is this document?" }).click();
  await expect(panel.getByTestId("copilot-mark")).toBeVisible();

  await choose(page, "GST registration", "merged_docs.pdf");
  await expect(panel.getByTestId("copilot-attached")).toContainText("p1–2");
  await expect(panel.getByTestId("copilot-mark")).toHaveCount(0); // the earlier answers stay with their document
  await panel.getByRole("button", { name: "What is this document?" }).click();
  await expect(panel.getByTestId("copilot-mark")).toBeVisible();
  expect(sent[1]?.context).toEqual({ case_id: KESTREL, document_id: "doc-gst" });

  await panel.getByRole("button", { name: "Ask about the whole appraisal" }).click();
  await expect(panel.getByTestId("copilot-attached")).toHaveCount(0);
  await expect(panel.getByRole("button", { name: "Why was a document rejected?" })).toBeVisible();
  await panel.getByRole("button", { name: "Why was a document rejected?" }).click();
  await expect.poll(() => sent.length).toBe(3);
  expect(sent[2]?.context).toEqual({ case_id: KESTREL });
});

test("a user who cannot read the extracted data is not offered the +", async ({ page }) => {
  await signedIn(page, new MockApi(), RM);
  await service(page, []);
  const panel = await openPanel(page);
  await expect(panel.getByRole("textbox", { name: "Ask about this appraisal" })).toBeVisible();
  await expect(panel.getByTestId("copilot-attach")).toHaveCount(0);
});

for (const width of [320, 400, 768]) {
  test(`the list and the chip fit a ${width}px screen`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await signedIn(page, new MockApi());
    await service(page, []);
    const panel = await openPanel(page);
    await panel.getByTestId("copilot-attach").click();
    const menu = panel.getByTestId("copilot-attach-menu");
    await expect(menu).toBeVisible();
    const box = await menu.boundingBox();
    expect(box && box.x >= 0 && box.x + box.width <= width).toBe(true);
    await menu.getByTestId("copilot-attach-option").filter({ hasText: "bank stmt" }).click();
    const chip = panel.getByTestId("copilot-attached");
    await expect(chip).toBeVisible();
    const chipBox = await chip.boundingBox();
    expect(chipBox && chipBox.x + chipBox.width <= width).toBe(true);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true);
  });
}
