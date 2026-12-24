// The cross-verification board, the Cross-checks tab (FRD F-19, F-16, F-14): every source lined
// up against every other, by area. An overview card per area (identity, turnover, bank accounts,
// existing obligations) says where it stands and opens its section; each section holds the
// area's discrepancies ranked by credit impact within the area, each with its sources side by
// side, the gap on each leg, the rows and pages behind every figure, and a decision with a
// comment; then the area's checks that could not run, those that passed, and the facts behind
// them. Submission is blocked while a blocking discrepancy is open. The board is the engine's
// view: the screen ranks, measures, counts and decides nothing itself.
import { expect, test, type Locator, type Page } from "@playwright/test";
import type { Evidence, FindingSide, SessionUser, SourceColumn, XvItem } from "../src/api/types";
import {
  ANALYST,
  DOCUMENTS,
  ESCALATED_ITEM,
  FINDING_ITEM,
  KESTREL,
  MANAGER,
  SAFFRON,
  XV_DECIDED_AT,
  XV_DOCUMENTS,
  XV_DOCUMENT_TYPES,
  XV_RULES,
  kestrelBoard,
  xvColumn,
  xvDecision,
  xvFinding,
  xvItem,
  xvRow,
  xvSide,
  xvView,
} from "./fixtures/data";
import { MockApi, scrollsSideways, showArea, showAreaOf, signedIn } from "./support/api";

// Times read as the bank's users see them, in India.
test.use({ timezoneId: "Asia/Kolkata" });

const BOARD = `/appraisals/${KESTREL}/cross-verification`;
const AREAS = ["identity", "turnover", "accounts", "obligations"];
const decisionPath = (id: string) =>
  `/api/cases/${KESTREL}/cross-verification/findings/${id}/decision`;

/** A discrepancy on the board: its row in a comparison table, or its card where it has no figures
 * to set side by side (a set of people, a check with columns alone). */
const card = (page: Page, id: string) =>
  page.locator(
    `[data-testid="xv-compare-row"][data-finding="${id}"], [data-testid="xv-compare-block"][data-finding="${id}"], [data-testid="xv-card-${id}"]`,
  );
/** What a discrepancy opens: the detail under its row, or its card. */
const detail = (page: Page, id: string) =>
  page.locator(
    `[data-testid="xv-compare-detail"][data-finding="${id}"], [data-testid="xv-compare-block"][data-finding="${id}"], [data-testid="xv-card-${id}"]`,
  );
/** The control that opens or closes a discrepancy: its row's or its card's. */
const toggle = (c: Locator) => c.getByTestId(/^xv-(compare|card)-toggle$|^xv-block-heading$/);
const areaCard = (page: Page, area: string) => page.getByTestId(`xv-area-card-${area}`);
const section = (page: Page, area: string) => page.getByTestId(`xv-area-${area}`);
const rules = (rows: Locator) => rows.evaluateAll((els) => els.map((e) => e.dataset["rule"]));
const outcomes = (rows: Locator) => rows.evaluateAll((els) => els.map((e) => e.dataset["outcome"]));
const testIds = (els: Locator) =>
  els.evaluateAll((all) => all.map((e) => e.getAttribute("data-testid")));
/** An area card's key figures, in order. */
const keyFigures = (page: Page, area: string) =>
  areaCard(page, area).getByTestId("xv-area-highlight");

async function openBoard(page: Page, api = new MockApi(), user: SessionUser = ANALYST) {
  // The documents the board's evidence points to, each with its configured type.
  api.documents.set(KESTREL, [...DOCUMENTS, ...XV_DOCUMENTS]);
  api.documentTypes = XV_DOCUMENT_TYPES;
  await signedIn(page, api, user);
  await page.goto(BOARD);
  await expect(page.getByTestId("xv-overview")).toBeVisible();
  return api;
}

/** Open a discrepancy, in its area, and return what it opened: the detail under its row, or its
 * card. */
async function expand(page: Page, id: string): Promise<Locator> {
  const c = card(page, id);
  await expect(page.getByTestId("xv-overview")).toBeVisible();
  await showAreaOf(page, c);
  if ((await c.getAttribute("data-expanded")) !== "true") await toggle(c).click();
  await expect(c).toHaveAttribute("data-expanded", "true");
  return detail(page, id);
}

async function decide(
  page: Page,
  id: string,
  decision: "accept" | "dismiss" | "escalate",
  comment: string,
): Promise<Locator> {
  const c = await expand(page, id);
  await c.getByTestId(`xv-decision-${decision}`).check();
  await c.getByTestId("xv-comment").fill(comment);
  await c.getByTestId("xv-save-decision").click();
  return c;
}

/** Kestrel's board with its items changed (`change` returns the items to keep), assembled as
 * the engine would assemble it. */
function boardWith(change: (items: XvItem[]) => XvItem[]) {
  return xvView(KESTREL, change(kestrelBoard().items));
}

test("the header says how many discrepancies need a decision, and nothing about the run", async ({
  page,
}) => {
  await openBoard(page);
  const header = page.getByTestId("xv-header");
  await expect(header).toContainText(`Appraisal ${KESTREL} · Cross-verification`);
  await expect(
    header.getByRole("heading", { name: "Cross-verification", exact: true }),
  ).toBeVisible();
  // Seven discrepancies, one decided: six still need a decision.
  await expect(page.getByTestId("xv-summary-line")).toHaveText("6 discrepancies need a decision.");
  // No run line: its id, its time and how many checks ran are audit detail, not the header's.
  await expect(page.getByTestId("xv-meta-line")).toHaveCount(0);
  await expect(header).not.toContainText("checks across");
  // No way off to the review queue: the case's discrepancies are decided here. The way on is the
  // step's Next bar.
  await expect(page.getByTestId("xv-exception-queue")).toHaveCount(0);
  await expect(header.getByRole("link", { name: "Review queue" })).toHaveCount(0);
  await expect(page.getByTestId("next-step-link")).toHaveAttribute("data-to", "policy");

  // No severity band and no board-wide lists: everything sits in its area.
  await expect(page.getByTestId("xv-band-serious")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Ranked discrepancies" })).toHaveCount(0);
  // No facts panels either: each check carries its own figures, rows and pages.
  await expect(page.getByTestId("xv-facts")).toHaveCount(0);
});

test("the overview has a card per area, in the engine's order, each saying where the area stands", async ({
  page,
}) => {
  await openBoard(page);
  const cards = page.getByTestId("xv-overview").locator("[data-testid^='xv-area-card-']");
  expect(await testIds(cards)).toEqual(AREAS.map((a) => `xv-area-card-${a}`));

  const expected = {
    identity: {
      title: "Identity consistency",
      purpose: "Whether PAN, GSTIN, CIN, name and directors agree across every document.",
      open: "2",
      severity: "2 serious",
      others: "1 could not be checked",
      top: "Entity PAN differs between documents",
    },
    turnover: {
      title: "Financial consistency",
      purpose:
        "Whether audited statements, income tax returns, GST returns and bank credits agree on each year's turnover and profit.",
      open: "1",
      severity: "1 moderate",
      others: "1 of 2 decided · 3 could not be checked",
      top: "GST and bank credits diverge over the months both cover",
    },
    accounts: {
      title: "Bank accounts",
      purpose:
        "Whether every declared account has a statement, and every account on file was declared.",
      open: "1",
      severity: "1 moderate",
      others: null,
      top: "Declared account without a statement",
    },
    obligations: {
      title: "Existing obligations",
      purpose: "Whether declared facilities agree with sanction letters, the bureau and the bank.",
      open: "2",
      severity: "2 serious",
      others: null,
      top: "Instalments to a lender that was not declared",
    },
  };
  for (const [area, want] of Object.entries(expected)) {
    const c = areaCard(page, area);
    await expect(c).toHaveAttribute("data-status", "open");
    await expect(c).toContainText(want.title);
    // The purpose is the section's, not repeated on the card.
    await expect(c).not.toContainText(want.purpose);
    await expect(c.getByTestId("xv-area-open")).toHaveText(want.open);
    await expect(c.getByTestId("xv-area-severity")).toHaveText(want.severity);
    // Decisions made and checks that could not run, only when there are any; never zero counts.
    if (want.others) await expect(c.getByTestId("xv-area-others")).toHaveText(want.others);
    else await expect(c.getByTestId("xv-area-others")).toHaveCount(0);
    await expect(c).not.toContainText(/\b0 (could not|passed|of)/);
    await expect(c.getByTestId("xv-area-top")).toHaveText(want.top);
  }
  await expect(areaCard(page, "turnover")).toContainText("1 open discrepancy");
  await expect(areaCard(page, "identity")).toContainText("2 open discrepancies");
  // Only identity holds an open blocking discrepancy.
  await expect(areaCard(page, "identity").getByTestId("xv-area-blocking")).toHaveText("Blocking");
  for (const area of ["turnover", "accounts", "obligations"])
    await expect(areaCard(page, area).getByTestId("xv-area-blocking")).toHaveCount(0);
});

test("an area card opens its section and focuses its heading", async ({ page }) => {
  await openBoard(page);
  const obligations = section(page, "obligations");
  const heading = obligations.getByRole("heading", { level: 2, name: "Existing obligations" });
  await expect(heading).not.toBeInViewport();
  // Anywhere on the card outside its key figures: here, on its count.
  const obligationsCard = areaCard(page, "obligations");
  const onCount = await obligationsCard.evaluate((el) => {
    const box = el.getBoundingClientRect();
    const count = el.querySelector('[data-testid="xv-area-open"]')!.getBoundingClientRect();
    return { x: count.x - box.x + count.width / 2, y: count.y - box.y + count.height / 2 };
  });
  await obligationsCard.click({ position: onCount });
  await expect(heading).toBeInViewport();
  await expect(heading).toBeFocused();

  // By keyboard too: the card's button, named after the area and where it stands.
  const identity = section(page, "identity");
  const open = areaCard(page, "identity").getByTestId("xv-area-open-section");
  await expect(open).toHaveAccessibleName("Identity consistency (Open discrepancies)");
  await open.focus();
  await page.keyboard.press("Enter");
  await expect(identity.getByRole("heading", { level: 2 })).toBeFocused();
  await expect(identity.getByRole("heading", { level: 2 })).toBeInViewport();
});

test("each area card carries the engine's key figures, the open discrepancies first", async ({
  page,
}) => {
  await openBoard(page);
  const values = (line: Locator) => line.getByTestId("xv-highlight-value");

  // Identity: the two PANs, the bureau's marked; the two CINs; then the GSTIN every source
  // gives. A fourth line (the company name, also agreed) is left out: three at most.
  const identity = keyFigures(page, "identity");
  expect(await rules(identity)).toEqual(["ID-01", "ID-05", "ID-02"]);
  expect(await outcomes(identity)).toEqual(["fail", "fail", "pass"]);
  const pan = identity.nth(0);
  await expect(pan.getByTestId("xv-highlight-label")).toHaveText("PAN");
  await expect(values(pan)).toHaveText(["AAACK1234K", "AAACK1243K"]);
  const facts = pan.getByTestId("xv-highlight-fact");
  await expect(facts.nth(0)).toHaveAttribute("data-differs", "false");
  await expect(facts.nth(0)).toContainText("4 documents and the sourcing message");
  await expect(facts.nth(1)).toHaveAttribute("data-differs", "true");
  await expect(facts.nth(1)).toContainText("Commercial bureau report");
  // An identifier in monospace, so its characters can be compared; the differing one in red.
  await expect(values(pan).nth(1)).toHaveClass(/font-mono/);
  await expect(values(pan).nth(1)).toHaveClass(/text-critical-text/);
  await expect(values(pan).nth(0)).not.toHaveClass(/text-critical-text/);
  await expect(pan.getByTestId("xv-highlight-note")).toHaveCount(0);
  await expect(values(identity.nth(1))).toHaveText([
    "U28999MH2015PTC123456",
    "U28999MH2015PTC123465",
  ]);
  await expect(identity.nth(2)).toContainText("GSTIN");
  await expect(identity.nth(2).getByTestId("xv-highlight-note")).toHaveText(
    "same across 3 sources",
  );

  // Turnover: the open discrepancy, then the decided one, then a check that could not run; the
  // amounts in crores, the smaller marked, and how far apart against the tolerance.
  const turnover = keyFigures(page, "turnover");
  expect(await rules(turnover)).toEqual(["TO-05", "TO-04", "TO-01"]);
  expect(await outcomes(turnover)).toEqual(["fail", "fail", "incomplete"]);
  const window = turnover.nth(0);
  await expect(window.getByTestId("xv-highlight-label")).toHaveText(
    "GST against bank credits · Aug 2025 to Mar 2026",
  );
  await expect(values(window)).toHaveText(["INR 14.80 cr", "INR 17.19 cr"]);
  await expect(values(window).nth(0)).toHaveClass(/text-critical-text/);
  await expect(values(window).nth(0)).not.toHaveClass(/font-mono/);
  await expect(window.getByTestId("xv-highlight-fact").nth(1)).toContainText("Bank credits");
  await expect(window.getByTestId("xv-highlight-note")).toHaveText("13.9% apart · tolerance 10%");
  await expect(values(turnover.nth(1))).toHaveText(["INR 3.00 cr", "INR 30.00 cr"]);
  await expect(turnover.nth(2).getByTestId("xv-highlight-fact")).toHaveCount(0);
  await expect(turnover.nth(2).getByTestId("xv-highlight-note")).toHaveText(
    "GSTR-3B returns for Apr 2025 to Jul 2025 needed",
  );

  // Bank accounts: the account without a statement, then what every other account confirms.
  const accounts = keyFigures(page, "accounts");
  expect(await rules(accounts)).toEqual(["BA-01", "BA-02"]);
  await expect(accounts.nth(0).getByTestId("xv-highlight-label")).toHaveText(
    "Lotuscrest Bank ·5678",
  );
  await expect(accounts.nth(0).getByTestId("xv-highlight-note")).toHaveText(
    "declared, no statement",
  );

  // Existing obligations: the undeclared instalments, then a line per lender of the facilities
  // that do not reconcile; the passed check behind them does not fit.
  const obligations = keyFigures(page, "obligations");
  expect(await rules(obligations)).toEqual(["OB-02", "OB-01", "OB-01"]);
  await expect(obligations.nth(0)).toContainText("ASHWOOD FINSERV");
  await expect(obligations.nth(0).getByTestId("xv-highlight-note")).toHaveText(
    "INR 1.45 lakh a month in the bank statements, not declared",
  );
  const tidewater = obligations.nth(1);
  await expect(tidewater.getByTestId("xv-highlight-label")).toHaveText("Tidewater Finance");
  await expect(values(tidewater)).toHaveText([
    "INR 40.00 lakh",
    "INR 55.00 lakh",
    "INR 55.00 lakh",
  ]);
  await expect(tidewater.getByTestId("xv-highlight-fact")).toHaveText([
    /Declared/,
    /Sanction letter/,
    /Bureau/,
  ]);
  await expect(tidewater.getByTestId("xv-highlight-fact").nth(0)).toHaveAttribute(
    "data-differs",
    "true",
  );
  await expect(tidewater.getByTestId("xv-highlight-note")).toHaveText("27.3% apart · tolerance 5%");
  await expect(obligations.nth(2).getByTestId("xv-highlight-note")).toHaveText(
    "not declared · INR 12.00 lakh in the bureau report",
  );
});

test("a key figure opens its finding: the card of a discrepancy, the row of any other check", async ({
  page,
}) => {
  await openBoard(page);
  // A discrepancy's line scrolls to its card, open as every discrepancy's card is.
  const ob1 = card(page, "fnd-ob1");
  await expect(ob1).toHaveAttribute("data-expanded", "true");
  await expect(ob1).not.toBeInViewport();
  await keyFigures(page, "obligations").nth(2).click();
  await expect(ob1).toHaveAttribute("data-expanded", "true");
  await expect(ob1).toBeInViewport();
  await expect(toggle(ob1)).toBeFocused();
  await expect(section(page, "obligations").locator(card(page, "fnd-ob1"))).toHaveCount(1);

  // A check that could not run: its row, focused.
  await page.getByTestId("xv-overview").scrollIntoViewIfNeeded();
  const to1 = page.locator('[data-testid="xv-incomplete-row"][data-rule="TO-01"]');
  await expect(to1).not.toBeInViewport();
  await keyFigures(page, "turnover").nth(2).click();
  await expect(to1).toBeInViewport();
  await expect(to1).toBeFocused();
  // Marked as the row the line opened, until the reader moves on.
  await expect(to1).toHaveAttribute("data-target", "true");

  // A passed check: the area's passed list opens at its row.
  const passed = section(page, "identity").getByTestId("xv-passed");
  await expect(passed).not.toHaveAttribute("open", "");
  // By keyboard: the card's button, then its key figures in order.
  await areaCard(page, "identity").getByTestId("xv-area-open-section").focus();
  for (let i = 0; i < 3; i++) await page.keyboard.press("Tab");
  await expect(keyFigures(page, "identity").nth(2)).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(passed).toHaveAttribute("open", "");
  const id2 = passed.locator('[data-testid="xv-passed-row"][data-rule="ID-02"]');
  await expect(id2).toBeInViewport();
  await expect(id2).toBeFocused();
  await expect(id2).toHaveAttribute("data-target", "true");
  // The incomplete row lost its mark when the focus left it; this one loses it in turn.
  await expect(to1).not.toHaveAttribute("data-target");
  await page.keyboard.press("Tab");
  await expect(id2).not.toHaveAttribute("data-target");
});

test("a link to a finding opens the board at it: a discrepancy's card, or any other check's row", async ({
  page,
}) => {
  const api = new MockApi();
  api.documents.set(KESTREL, [...DOCUMENTS, ...XV_DOCUMENTS]);
  api.documentTypes = XV_DOCUMENT_TYPES;
  await signedIn(page, api);
  // By its XV reference (the draft CAM's summary): its card open and focused, the other
  // discrepancies' cards open too.
  await page.goto(`${BOARD}?finding=XV-000021-02`);
  const ob1 = card(page, "fnd-ob1");
  await expect(ob1).toHaveAttribute("data-expanded", "true");
  await expect(ob1).toBeInViewport();
  await expect(toggle(ob1)).toBeFocused();
  await expect(card(page, "fnd-id1")).toHaveAttribute("data-expanded", "true");

  // By its finding id (the PD note), a passed check: the passed list opens at its row.
  await page.goto(`${BOARD}?finding=fnd-id2`);
  const passed = section(page, "identity").getByTestId("xv-passed");
  await expect(passed).toHaveAttribute("open", "");
  const id2 = passed.locator('[data-testid="xv-passed-row"][data-rule="ID-02"]');
  await expect(id2).toBeInViewport();
  await expect(id2).toBeFocused();
  await expect(id2).toHaveAttribute("data-target", "true");

  // A finding no longer on the board: the board as it opens without a link.
  await page.goto(`${BOARD}?finding=fnd-gone`);
  await expect(page.getByTestId("xv-overview")).toBeVisible();
  await expect(card(page, "fnd-id1")).toHaveAttribute("data-expanded", "true");
  await expect(passed).not.toHaveAttribute("open", "");
});

test("the key figures follow the decisions, the open discrepancies' first", async ({ page }) => {
  await openBoard(page);
  await decide(page, "fnd-id1", "accept", "The bureau report is wrong; a correction is requested.");
  await expect(card(page, "fnd-id1")).toContainText("Accepted");
  // The PAN, decided, now follows the CIN, still open.
  const identity = keyFigures(page, "identity");
  await expect(identity.getByTestId("xv-highlight-label")).toHaveText(["CIN", "PAN", "GSTIN"]);
  expect(await outcomes(identity)).toEqual(["fail", "fail", "pass"]);
});

test("an area whose findings carry no key figures shows its card without them", async ({
  page,
}) => {
  // Cards stored before the key figures existed: the overview reads as before.
  const api = new MockApi();
  const board = kestrelBoard();
  for (const item of board.items) item.finding.highlights = [];
  api.boards.set(KESTREL, board);
  await openBoard(page, api);
  await expect(page.getByTestId("xv-area-highlights")).toHaveCount(0);
  await expect(page.getByTestId("xv-area-highlight")).toHaveCount(0);
  await expect(areaCard(page, "identity").getByTestId("xv-area-top")).toHaveText(
    "Entity PAN differs between documents",
  );
  const tops = await cardTops(page);
  expect(new Set(tops).size).toBe(1);
});

test("the decided, could-not-be-checked and clear areas read as such", async ({ page }) => {
  const api = new MockApi();
  api.boards.set(
    KESTREL,
    boardWith((items) => {
      for (const item of items) {
        if (item.finding.rule_id === "BA-01") {
          item.adjudicated = true;
          item.decision = xvDecision("accept", "The statement is requested.", XV_DECIDED_AT);
        }
      }
      // Turnover and obligations without discrepancies.
      return items.filter(
        (i) =>
          i.finding.outcome !== "fail" || !["turnover", "obligations"].includes(i.finding.area),
      );
    }),
  );
  await openBoard(page, api);

  // Nothing open: one line on where the area stands, no zero count.
  const accounts = areaCard(page, "accounts");
  await expect(accounts).toHaveAttribute("data-status", "decided");
  await expect(accounts.getByTestId("xv-area-open")).toHaveCount(0);
  await expect(accounts.getByTestId("xv-area-severity")).toHaveCount(0);
  await expect(accounts.getByTestId("xv-area-standing")).toHaveText("Every discrepancy decided");
  await expect(accounts.getByTestId("xv-area-top")).toHaveCount(0);

  // Checks that could not run: never "all checks agree" on their own.
  const turnover = areaCard(page, "turnover");
  await expect(turnover).toHaveAttribute("data-status", "incomplete");
  await expect(turnover.getByTestId("xv-area-standing")).toHaveText("3 could not be checked");
  await expect(turnover.getByTestId("xv-area-others")).toHaveCount(0);

  const obligations = areaCard(page, "obligations");
  await expect(obligations).toHaveAttribute("data-status", "clear");
  await expect(obligations.getByTestId("xv-area-standing")).toHaveText("All checks agree");
  await expect(areaCard(page, "identity")).toHaveAttribute("data-status", "open");

  // A section without discrepancies adds no sentence to say so; the rest of it stays.
  for (const area of ["turnover", "obligations"]) {
    await expect(section(page, area).getByTestId("xv-area-none")).toHaveCount(0);
    await expect(
      section(page, area).locator('[data-testid="xv-compare-row"][data-outcome="fail"]'),
    ).toHaveCount(0);
  }
  await expect(section(page, "turnover").getByTestId("xv-incomplete-row")).toHaveCount(3);
  await expect(section(page, "accounts").getByTestId("xv-area-none")).toHaveCount(0);
  // The top discrepancy now open is the first open one on the board.
  await expect(card(page, "fnd-id1")).toHaveAttribute("data-expanded", "true");
});

test("a name's line by line marks the part that differs", async ({ page }) => {
  // ID-09: inside the match the other identity checks make, each person's first, middle and last
  // name; the cell a row is flagged for stands out, and a part neither name has does not.
  const api = new MockApi();
  api.xvRules = [...XV_RULES.slice(0, 8), ["ID-09", "identity"], ...XV_RULES.slice(8)];
  const board = kestrelBoard();
  const row = (label: string, cells: string[], flagged_cells: number[] = []) => ({
    label,
    cells,
    flagged: flagged_cells.length > 0,
    flagged_cells,
  });
  board.items.push(
    xvItem(
      xvFinding({
        id: "fnd-id9",
        rule_id: "ID-09",
        title: "Names of people agree in full across documents",
        finding_title: "A person's name differs in part between documents",
        area: "identity",
        outcome: "fail",
        severity: "mild",
        blocking: false,
        ref: "XV-000021-09",
        explanation:
          "Names differ in part: Tarun S. Velankar: middle name missing in KYC received.",
        detail: {
          columns: ["Document", "As written", "First name", "Middle name", "Last name"],
          rows: [
            row("Tarun S. Velankar", ["KYC received", "Tarun Velankar", "✓", "Missing", "✓"], [3]),
            row("Tarun S. Velankar", [
              "Commercial bureau report",
              "Tarun S. Velankar",
              "✓",
              "✓",
              "✓",
            ]),
            row("Ishita Barve", ["KYC received", "Ishita Barve", "✓", "", "✓"]),
          ],
        },
      }),
      { review_item_id: "r-id9" },
    ),
  );
  api.boards.set(KESTREL, board);
  await openBoard(page, api);
  const lines = (await expand(page, "fnd-id9")).getByTestId("xv-line-by-line");
  const table = lines.getByTestId("xv-detail-table");
  await expect(table.locator('[data-flagged-cell="true"]')).toHaveText(["Missing"]);
  await expect(table.locator('[data-flagged-cell="true"]')).toHaveClass(/text-critical-text/);
  const none = table.locator("tbody tr").nth(2).locator("td").nth(4);
  await expect(none).toHaveText("—");
  await expect(none).not.toHaveClass(/text-critical-text/);
});

test("a member table opens the page behind each name and each tick or dash", async ({ page }) => {
  // VF-09: a director named by one list and not the other. The name opens every page naming
  // them; the tick opens where that list names them; the dash opens the other list's page, with
  // nobody's line boxed, so the reader sees the name is not on it.
  const api = new MockApi();
  api.xvRules = [...XV_RULES.slice(0, 8), ["VF-09", "identity"], ...XV_RULES.slice(8)];
  const board = kestrelBoard();
  const kyc = {
    document_id: "doc-bank",
    page: 6,
    bbox: [0.1, 0.3, 0.6, 0.32] as [number, number, number, number],
  };
  const list = { document_id: "doc-bs", page: 3 };
  board.items.push(
    xvItem(
      xvFinding({
        id: "fnd-vf9",
        rule_id: "VF-09",
        title: "Directors and promoters",
        area: "identity",
        outcome: "fail",
        severity: "serious",
        blocking: false,
        ref: "XV-000021-09",
        explanation: "Directors and promoters: 1 member with discrepancies.",
        detail: {
          columns: ["DIN", "Director KYC", "Memorandum and articles of association", "Status"],
          rows: [
            {
              label: "Kiran Kumar Veluri",
              cells: ["08350172", "✓", "—", "missing from a list"],
              flagged: true,
              flagged_cells: [2],
              evidence: [kyc],
              cell_evidence: [[kyc], [kyc], [list], []],
            },
          ],
        },
      }),
      { review_item_id: "r-vf9" },
    ),
  );
  api.boards.set(KESTREL, board);
  await openBoard(page, api);
  const table = (await expand(page, "fnd-vf9")).getByTestId("xv-detail-table");
  const viewer = page.getByTestId("evidence-viewer");
  // Three cells with a page; the status has none.
  await expect(table.getByTestId("xv-detail-cell")).toHaveText(["08350172", "✓", "—"]);
  await table.getByTestId("xv-detail-label").click();
  await expect(viewer.getByTestId("viewer-page")).toContainText("Page 6");
  await expect(viewer.getByTestId("viewer-bbox")).toHaveCount(1);
  await page.keyboard.press("Escape");
  await table.getByTestId("xv-detail-cell").nth(1).click();
  await expect(viewer.getByTestId("viewer-page")).toContainText("Page 6");
  await page.keyboard.press("Escape");
  const dash = table.getByTestId("xv-detail-cell").nth(2);
  await expect(dash).toHaveAccessibleName(
    "Open Memorandum and articles of association: it does not name Kiran Kumar Veluri",
  );
  await dash.click();
  await expect(viewer.getByTestId("viewer-page")).toContainText("Page 3");
  await expect(viewer.getByTestId("viewer-bbox")).toHaveCount(0);
});

test("the cards and sections follow the areas the engine sends", async ({ page }) => {
  // The borrowing-authority rules switched back on: their area appears where configuration
  // puts it, with its own card and section.
  const api = new MockApi();
  const [identity, rest] = [XV_RULES.slice(0, 8), XV_RULES.slice(8)];
  api.xvRules = [...identity, ["BR-01", "authority"], ...rest];
  const board = kestrelBoard();
  board.items.push(
    xvItem(
      xvFinding({
        id: "fnd-br1",
        rule_id: "BR-01",
        title: "Board resolution covers the amount requested",
        finding_title: "Board resolution does not cover the amount requested",
        area: "authority",
        outcome: "fail",
        severity: "serious",
        blocking: true,
        ref: "XV-000021-08",
        explanation:
          "The board resolution authorises borrowing up to INR 40.00 lakh; the amount requested is INR 50.00 lakh.",
        columns: [
          xvColumn("limit", "Board resolution limit", 4_000_000, { unit: "inr", differs: true }),
          xvColumn("requested", "Amount requested", 5_000_000, { unit: "inr" }),
        ],
        amount: 1_000_000,
      }),
      { review_item_id: "r-br1" },
    ),
  );
  api.boards.set(KESTREL, board);
  await openBoard(page, api);

  const cards = page.getByTestId("xv-overview").locator("[data-testid^='xv-area-card-']");
  expect(await testIds(cards)).toEqual([
    "xv-area-card-identity",
    "xv-area-card-authority",
    "xv-area-card-turnover",
    "xv-area-card-accounts",
    "xv-area-card-obligations",
  ]);
  const authority = areaCard(page, "authority");
  await expect(authority).toContainText("Borrowing authority");
  await expect(authority.getByTestId("xv-area-blocking")).toBeVisible();
  await expect(authority.getByTestId("xv-area-top")).toHaveText(
    "Board resolution does not cover the amount requested",
  );
  const sections = page.locator("section[data-testid^='xv-area-']");
  expect(await testIds(sections)).toEqual([
    "xv-area-identity",
    "xv-area-authority",
    "xv-area-turnover",
    "xv-area-accounts",
    "xv-area-obligations",
  ]);
  // No figures to set side by side: a card of its own in its section.
  await expect(section(page, "authority").getByTestId("xv-card-fnd-br1")).toHaveCount(1);
  // The greatest blocking gap in rupees now heads the banner, named, not by its reference.
  await expect(page.getByTestId("xv-banner")).toContainText(
    "Board resolution does not cover the amount requested",
  );
  await expect(page.getByTestId("xv-banner")).not.toContainText("XV-000021-08");
  await expect(page.getByTestId("xv-review-now")).toHaveAttribute("data-target", "fnd-br1");
  // Every discrepancy's card is open by default, the banner's among them.
  await expect(card(page, "fnd-id1")).toHaveAttribute("data-expanded", "true");
  await expect(card(page, "fnd-br1")).toHaveAttribute("data-expanded", "true");
});

test("the banner names the engine's first blocking discrepancy, and Review opens it", async ({
  page,
}) => {
  await openBoard(page);
  const banner = page.getByTestId("xv-banner");
  await expect(banner).toHaveText(
    /Submission blocked: 2 serious discrepancies need a decision\s*Entity PAN differs between documents\s*Review/,
  );
  // The engine's first_blocking, by what it is: no reference, explanation or policy here.
  await expect(banner).not.toContainText("XV-000021-03");
  await expect(banner).not.toContainText("Credit policy");
  const now = page.getByTestId("xv-review-now");
  await expect(now).toHaveAttribute("data-target", "fnd-id1");

  const id1 = card(page, "fnd-id1");
  // Every discrepancy opens by default: close it and move away, then let the banner bring it back.
  await expect(id1).toHaveAttribute("data-expanded", "true");
  await toggle(id1).click();
  await expect(id1).toHaveAttribute("data-expanded", "false");
  // Another area's card hides it; Review switches back to its area.
  await showArea(page, "obligations");
  await expect(id1).not.toBeInViewport();
  await now.click();
  await expect(id1).toHaveAttribute("data-expanded", "true");
  await expect(id1).toBeInViewport();
  await expect(toggle(id1)).toBeFocused();
  await expect(detail(page, "fnd-id1").getByTestId("xv-adjudication")).toBeVisible();
  // The row it opened sits in its area.
  await expect(section(page, "identity").locator(card(page, "fnd-id1"))).toHaveCount(1);
});

test("the banner says blocking when an open blocking discrepancy is not serious", async ({
  page,
}) => {
  const api = new MockApi();
  api.boards.set(
    KESTREL,
    boardWith((items) => {
      for (const item of items) {
        if (item.finding.rule_id === "ID-01" || item.finding.rule_id === "ID-05") {
          item.adjudicated = true;
          item.decision = xvDecision("accept", "The registrar's record settles it.", XV_DECIDED_AT);
        }
        if (item.finding.rule_id === "BA-01") item.finding.blocking = true;
      }
      return items;
    }),
  );
  await openBoard(page, api);
  const banner = page.getByTestId("xv-banner");
  await expect(banner).toContainText("Submission blocked: 1 blocking discrepancy needs a decision");
  await expect(banner).toContainText("Declared account without a statement");
  await expect(page.getByTestId("xv-review-now")).toHaveAttribute("data-target", "fnd-ba1");
  await expect(card(page, "fnd-ba1")).toContainText("Blocks submission");
  await expect(card(page, "fnd-id1")).not.toContainText("Blocks submission");
  await expect(areaCard(page, "accounts").getByTestId("xv-area-blocking")).toBeVisible();
  await expect(areaCard(page, "identity").getByTestId("xv-area-blocking")).toHaveCount(0);
  await expect(areaCard(page, "identity")).toHaveAttribute("data-status", "decided");
  // Every discrepancy opens by default, decided or not: the banner's (BA-01), the first on the
  // board (ID-01, decided) and the turnover one (TO-05).
  for (const id of ["fnd-to5", "fnd-ba1", "fnd-id1"])
    await expect(card(page, id)).toHaveAttribute("data-expanded", "true");
  await expect(
    page.locator('[data-testid="xv-compare-row"][data-outcome="fail"]').first(),
  ).toHaveAttribute("data-finding", "fnd-id1");
});

test("each section lists its discrepancies in the engine's order, every one open", async ({
  page,
}) => {
  await openBoard(page);
  const sections = page.locator("section[data-testid^='xv-area-']");
  expect(await testIds(sections)).toEqual(AREAS.map((a) => `xv-area-${a}`));

  // Each section: its heading, and its discrepancies in the engine's order within the area, in
  // the tables of the checks that found them. No counts line under the heading.
  const expected: Record<string, { heading: string; ranked: string[] }> = {
    identity: { heading: "Identity consistency", ranked: ["ID-01", "ID-05"] },
    turnover: { heading: "Financial consistency", ranked: ["TO-05", "TO-04"] },
    accounts: { heading: "Bank accounts", ranked: ["BA-01"] },
    obligations: { heading: "Existing obligations", ranked: ["OB-02", "OB-01"] },
  };
  for (const [area, want] of Object.entries(expected)) {
    const s = section(page, area);
    await showArea(page, area);
    await expect(s.getByRole("heading", { level: 2 })).toHaveText(want.heading);
    await expect(s.getByTestId("xv-area-counts")).toHaveCount(0);
    const fails = s.locator(
      '[data-testid="xv-compare-row"][data-outcome="fail"], [data-testid="xv-compare-block"][data-outcome="fail"]',
    );
    expect(await rules(fails)).toEqual(want.ranked);
  }
  await expect(section(page, "identity")).toContainText(
    "Whether PAN, GSTIN, CIN, name and directors agree across every document.",
  );

  // Every discrepancy is open, its evidence and decision under its row.
  for (const id of ["fnd-id1", "fnd-id5", "fnd-to5", "fnd-to4", "fnd-ba1", "fnd-ob2", "fnd-ob1"])
    await expect(card(page, id)).toHaveAttribute("data-expanded", "true");

  // A row: what was checked, how serious, whether it blocks or is decided; what was found is in
  // its detail. No reference or rule code anywhere on it.
  const id1 = card(page, "fnd-id1");
  await expect(id1).toContainText("Entity PAN consistent across documents");
  await expect(id1.getByTestId("xv-compare-result")).toContainText("Serious");
  await expect(id1.getByTestId("xv-compare-result")).toContainText("Blocks submission");
  await expect(id1).not.toContainText("XV-000021-03");
  await expect(id1).not.toContainText("ID-01");
  await expect(detail(page, "fnd-id1")).toContainText("Entity PAN differs between documents");
  await expect(card(page, "fnd-ob2")).not.toContainText("Blocks submission");
  await expect(card(page, "fnd-ob1")).toContainText("Escalated");
  await expect(card(page, "fnd-to5")).toContainText("Aug 2025 to Mar 2026");
  await expect(card(page, "fnd-to5")).not.toContainText("TO-05");
  const to4 = card(page, "fnd-to4");
  await expect(to4.getByTestId("xv-compare-result")).toContainText("Dismissed");
  await expect(to4.getByTestId("xv-compare-result")).toContainText("Mild");
});

test("a check of amounts is a block a year, its sources side by side, a sum's months a click away", async ({
  page,
}) => {
  // As the engine now writes a turnover year: a block per source, with its provenance and what it
  // covers; the GSTR-3B and bank figures each the sum of twelve months, every month with its page.
  const months = Array.from({ length: 12 }, (_, i) => {
    const m = (i + 3) % 12;
    return `${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][m]} ${i < 9 ? 2025 : 2026}`;
  });
  const monthly = (base: number, doc: string) =>
    months.map((m, i) => xvRow([m, base + i * 100_000], [{ document_id: doc, page: i + 1 }]));
  const sum = (rows: ReturnType<typeof monthly>) =>
    rows.reduce((t, r) => t + (r.cells[1] as number), 0);
  const gstRows = monthly(14_000_000, "doc-gstr3b");
  const bankRows = monthly(14_050_000, "doc-bank");
  // A month of credits is added from every credit counted in it: April from two on one page and
  // one on the next.
  bankRows[0] = xvRow(
    ["Apr 2025", 3, bankRows[0]!.cells[1] as number],
    [
      { document_id: "doc-bank", page: 3, bbox: [0.06, 0.2, 0.94, 0.21] },
      { document_id: "doc-bank", page: 3, bbox: [0.06, 0.3, 0.94, 0.31] },
      { document_id: "doc-bank", page: 4, bbox: [0.06, 0.4, 0.94, 0.41] },
    ],
  );
  const gst = sum(gstRows);
  const bank = sum(bankRows);
  const vf5 = xvItem(
    xvFinding({
      id: "fnd-vf5",
      rule_id: "VF-05",
      title: "Turnover · 2025-26",
      compares: "Turnover",
      area: "turnover",
      outcome: "pass",
      severity: "serious",
      blocking: true,
      scope: "2025-26",
      tolerance: "1%",
      explanation: "Values are consistent.",
      sides: [
        xvSide("Audited financial statements", gst, [{ document_id: "doc-bs", page: 4 }]),
        xvSide("GSTR-3B", gst, []),
        xvSide("Bank statement", bank, []),
      ],
      columns: [
        xvColumn("audited_financial_statements", "Audited financial statements", gst, {
          unit: "inr",
          coverage: "Year ended 31 Mar 2026",
          evidence: [{ document_id: "doc-bs", page: 4 }],
        }),
        xvColumn("gstr_3b", "GSTR-3B", gst, {
          unit: "inr",
          provenance: ["independent"],
          coverage: "12 monthly returns, Apr 2025 to Mar 2026",
          // Every line the sum was added from, April first.
          evidence: gstRows.flatMap((r) => r.evidence ?? []),
          row_columns: ["Month", "Amount"],
          rows: [...gstRows, xvRow(["Total 2025-26", gst], [], "total")],
        }),
        xvColumn("bank_statement", "Bank statement", bank, {
          unit: "inr",
          provenance: ["independent"],
          coverage: "12 months, Apr 2025 to Mar 2026",
          evidence: bankRows.flatMap((r) => r.evidence ?? []),
          row_columns: ["Month", "Amount"],
          rows: [...bankRows, xvRow(["Total 2025-26", bank], [], "total")],
        }),
      ],
      gaps: [
        {
          label: "Gap between GSTR-3B and Bank statement",
          amount: bank - gst,
          pct: 0.4,
          base: "Bank statement",
          legs: "GSTR-3B against Bank statement",
          breached: false,
        },
        {
          label: "Gap between Audited financial statements and Bank statement",
          amount: 0,
          pct: 0,
          base: "Bank statement",
          legs: "Audited financial statements against Bank statement",
          breached: false,
          tolerance: "5%",
        },
      ],
      gap_tolerance: "1%",
    }),
  );
  const api = new MockApi();
  // The newer check among the configured rules, in the turnover area.
  const rules = [...XV_RULES, ["VF-05", "turnover"]] as typeof XV_RULES;
  api.xvRules = rules;
  api.boards.set(
    KESTREL,
    xvView(
      KESTREL,
      [...kestrelBoard().items.filter((i) => i.finding.area !== "turnover"), vf5],
      undefined,
      rules,
    ),
  );
  await openBoard(page, api);
  await showArea(page, "turnover");

  const block = card(page, "fnd-vf5");
  await expect(block).toHaveAttribute("data-testid", "xv-compare-block");
  await expect(block.getByTestId("xv-block-heading")).toHaveText(
    "FY 2025-26 · latest completed year",
  );
  await expect(block.getByTestId("xv-compare-result")).toHaveText("Agrees");
  // Three sources side by side: the same height on the page, left to right.
  const columns = block.locator('[data-testid^="xv-column-"][data-differs]');
  await expect(columns).toHaveCount(3);
  // The sources agree: each box is green and says so.
  await expect(block.locator('[data-testid^="xv-column-"][data-standing="agrees"]')).toHaveCount(3);
  await expect(block.getByTestId("xv-column-gstr_3b")).toContainText("Agrees");
  const boxes = await columns.evaluateAll((els) =>
    els.map((e) => {
      const b = e.getBoundingClientRect();
      return { x: Math.round(b.x), y: Math.round(b.y) };
    }),
  );
  expect(new Set(boxes.map((b) => b.y)).size).toBe(1);
  expect(boxes.map((b) => b.x)).toEqual([...boxes.map((b) => b.x)].sort((x, y) => x - y));
  const gstBlock = block.getByTestId("xv-column-gstr_3b");
  await expect(gstBlock).toContainText("GSTR-3B");
  await expect(gstBlock).toContainText("Independent");
  await expect(gstBlock).toContainText("12 monthly returns, Apr 2025 to Mar 2026");
  await expect(block.getByTestId("xv-column-audited_financial_statements")).toContainText(
    "Year ended 31 Mar 2026",
  );
  // The gap within its limit, on one line.
  await expect(block.getByTestId("xv-gap-row")).toContainText("limit 1%");
  // A source held to a limit of its own says it beside its leg; the others share the one after.
  await expect(block.getByTestId("xv-leg-limit")).toHaveCount(1);
  await expect(block.getByTestId("xv-leg-limit")).toContainText("5%");

  // The months behind the sum, on request: each with its page, then the total the block shows.
  await expect(block.getByTestId("xv-evidence-panel")).toHaveCount(0);
  await expect(gstBlock.getByTestId("xv-open-evidence")).toHaveText("Rows (12)");
  await gstBlock.getByTestId("xv-open-evidence").click();
  const panel = block.getByTestId("xv-evidence-panel");
  await expect(panel.locator('[data-kind="row"]')).toHaveCount(12);
  await expect(panel.locator('[data-kind="row"]').first()).toContainText("Apr 2025");
  await expect(panel.locator('[data-kind="row"]').last()).toContainText("Mar 2026");
  await expect(panel.locator('[data-kind="total"]')).toContainText(
    gst.toLocaleString("en-IN", { maximumFractionDigits: 2 }),
  );
  await panel.locator('[data-kind="row"]').nth(2).click();
  await expect(page.getByTestId("evidence-viewer").getByTestId("viewer-page")).toContainText(
    "Page 3",
  );
  await page.keyboard.press("Escape");
  // A month added from several credits opens all of them, every line highlighted on its page.
  await gstBlock.getByTestId("xv-open-evidence").click();
  await block.getByTestId("xv-column-bank_statement").getByTestId("xv-open-evidence").click();
  await panel.locator('[data-kind="row"]').first().click();
  const viewer = page.getByTestId("evidence-viewer");
  // Every credit highlighted on its page (two on page 3, one on page 4), the viewer stepping
  // between the pages.
  await expect(viewer.getByTestId("viewer-evidence-count")).toHaveText("Evidence 1 of 2");
  await expect(viewer.getByTestId("viewer-page")).toContainText("Page 3");
  await expect(viewer.getByTestId("viewer-bbox")).toHaveCount(3);
  await viewer.getByTestId("viewer-evidence-next").click();
  await expect(viewer.getByTestId("viewer-evidence-count")).toHaveText("Evidence 2 of 2");
  await expect(viewer.getByTestId("viewer-page")).toContainText("Page 4");
  await page.keyboard.press("Escape");

  // A sum's page link opens every page it was added from, not the first line.
  const gstTrace = gstBlock.getByTestId("xv-trace");
  await expect(gstTrace).toHaveText("12 pages");
  await gstTrace.click();
  await expect(viewer.getByTestId("viewer-evidence-count")).toHaveText("Evidence 1 of 12");
  await page.keyboard.press("Escape");
  await expect(
    block.getByTestId("xv-column-audited_financial_statements").getByTestId("xv-trace"),
  ).toHaveText("Page 4");

  // Side by side, each sum's pane steps through all its pages, every line on each highlighted.
  await block.getByTestId("xv-compare").click();
  const panes = page.getByTestId("evidence-compare").getByTestId("compare-pane");
  await expect(panes).toHaveCount(3);
  await expect(panes.nth(1).getByTestId("compare-page")).toHaveText("Evidence 1 of 12 · Page 1");
  const bankPane = panes.nth(2);
  await expect(bankPane.getByTestId("compare-page")).toContainText("Evidence 1 of");
  await expect(bankPane.getByTestId("viewer-bbox")).toHaveCount(2);
  await bankPane.getByTestId("compare-next").click();
  await expect(bankPane.getByTestId("compare-page")).toContainText("Evidence 2 of");
  await page.keyboard.press("Escape");

  // On a phone the sources stack, one under another.
  await page.setViewportSize({ width: 375, height: 812 });
  const stacked = await columns.evaluateAll((els) => els.map((e) => e.getBoundingClientRect().y));
  expect(stacked[1]!).toBeGreaterThan(stacked[0]!);
  expect(stacked[2]!).toBeGreaterThan(stacked[1]!);
});

test("a source for reference and a required source that states nothing are shown, never judged", async ({
  page,
}) => {
  // VF-07 compares the audited statements with the ITR; the ITR's gross total income is shown for
  // reference, and in the earlier year the ITR states nothing.
  const afs = xvSide("Audited financial statements", 97_195_000, [
    { document_id: "doc-bs", page: 12 },
  ]);
  const itr = xvSide("Income tax return", 97_195_000, [{ document_id: "doc-itr", page: 2 }]);
  const gti = xvSide("ITR gross total income", 99_000_000, [{ document_id: "doc-itr", page: 2 }], {
    role: "reference",
  });
  const year = (id: string, scope: string, sides: FindingSide[], columns: SourceColumn[]) =>
    xvItem(
      xvFinding({
        id,
        rule_id: "VF-07",
        title: `Profit before tax · ${scope}`,
        compares: "Profit before tax",
        area: "turnover",
        outcome: "pass",
        severity: "moderate",
        blocking: false,
        scope,
        explanation: "",
        sides,
        columns,
      }),
    );
  const rules = [...XV_RULES, ["VF-07", "turnover"]] as typeof XV_RULES;
  const api = new MockApi();
  api.xvRules = rules;
  api.boards.set(
    KESTREL,
    xvView(
      KESTREL,
      [
        ...kestrelBoard().items.filter((i) => i.finding.area !== "turnover"),
        year(
          "p-2425",
          "2024-25",
          [afs, gti, xvSide("Income tax return", null, [], { role: "unstated" })],
          [],
        ),
        year(
          "p-2526",
          "2025-26",
          [afs, itr, gti],
          [
            xvColumn("audited_financial_statements", afs.label, afs.value, { unit: "inr" }),
            xvColumn("income_tax_return", itr.label, itr.value, { unit: "inr" }),
            xvColumn("gti", gti.label, gti.value, { unit: "inr", role: "reference" }),
          ],
        ),
      ],
      undefined,
      rules,
    ),
  );
  await openBoard(page, api);
  await showArea(page, "turnover");
  const check = section(page, "turnover").locator(
    '[data-testid="xv-compare-table"][data-rule="VF-07"]',
  );
  // Every configured source is named on the card.
  await expect(check).toContainText(
    "Audited financial statements, Income tax return, ITR gross total income",
  );
  // The latest year: the two compared sources agree; the reference is neutral and says so.
  const block = check.getByTestId("xv-compare-block");
  await expect(block.locator('[data-testid^="xv-column-"][data-standing="agrees"]')).toHaveCount(2);
  const reference = block.getByTestId("xv-column-gti");
  await expect(reference).toHaveAttribute("data-standing", "none");
  await expect(reference).toContainText("For reference");
  await expect(reference).not.toContainText("Agrees");
  // The earlier year: the reference cell is not coloured, the ITR's cell is empty, and the column
  // is marked in the table's head.
  const earlier = check.getByTestId("xv-other-periods");
  await expect(earlier.getByTestId("xv-reference")).toHaveCount(1);
  await expect(
    earlier.locator('[data-testid="xv-compare-cell"][data-standing="agrees"]'),
  ).toHaveCount(1);
});

test("a check of amounts is one card: the latest completed year first, its other periods below", async ({
  page,
}) => {
  // The engine's three Turnover windows, oldest first: an earlier year, the latest completed
  // year, and the year to date; the earlier year a discrepancy.
  const period = (
    id: string,
    scope: string,
    outcome: XvItem["finding"]["outcome"],
    a: number | null,
    b: number,
    gstEvidence: Evidence[] = [{ document_id: "doc-gstr3b", page: 1 }],
  ) =>
    xvItem(
      xvFinding({
        id,
        rule_id: "VF-05",
        title: `Turnover · ${scope}`,
        compares: "Turnover",
        area: "turnover",
        outcome,
        severity: "serious",
        blocking: true,
        scope,
        explanation: outcome === "fail" ? "Turnover (2024-25) gap of 9.0% exceeds tolerance." : "",
        sides: [
          xvSide("Audited financial statements", a, [{ document_id: "doc-bs", page: 4 }]),
          xvSide("GSTR-3B", b, gstEvidence),
        ],
      }),
    );
  // The year to date is added from several returns: three lines over two pages.
  const ytdLines: Evidence[] = [
    { document_id: "doc-gstr3b", page: 1, bbox: [0.06, 0.2, 0.94, 0.21] },
    { document_id: "doc-gstr3b", page: 1, bbox: [0.06, 0.3, 0.94, 0.31] },
    { document_id: "doc-gstr3b", page: 2, bbox: [0.06, 0.4, 0.94, 0.41] },
  ];
  const rules = [...XV_RULES, ["VF-05", "turnover"]] as typeof XV_RULES;
  const api = new MockApi();
  api.xvRules = rules;
  api.boards.set(
    KESTREL,
    xvView(
      KESTREL,
      [
        ...kestrelBoard().items.filter((i) => i.finding.area !== "turnover"),
        period("t-2425", "2024-25", "fail", 200_000_000, 182_000_000),
        period("t-2526", "2025-26", "pass", 174_340_000, 174_340_000),
        period("t-ytd", "Apr–Nov 2026", "not_applicable", null, 100_160_000, ytdLines),
      ],
      undefined,
      rules,
    ),
  );
  await openBoard(page, api);
  await showArea(page, "turnover");
  const check = section(page, "turnover").locator(
    '[data-testid="xv-compare-table"][data-rule="VF-05"]',
  );
  // The check's name and the sources it compares head the card; a discrepancy in another period
  // is named there.
  await expect(check.getByTestId("xv-check-title")).toHaveText("Turnover");
  await expect(check).toContainText("Audited financial statements, GSTR-3B");
  await expect(check).toContainText("Discrepancy in FY 2024-25");
  // The latest completed year in full, first.
  await expect(check.getByTestId("xv-block-heading")).toHaveText(
    "FY 2025-26 · latest completed year",
  );
  await expect(check.getByTestId("xv-compare-block")).toHaveAttribute("data-finding", "t-2526");
  // The other periods below: the year to date, then the earlier year.
  const others = check.getByTestId("xv-other-periods").getByTestId("xv-compare-row");
  expect(await others.evaluateAll((els) => els.map((e) => e.dataset["finding"]))).toEqual([
    "t-ytd",
    "t-2425",
  ]);
  await expect(others.nth(0)).toContainText("Apr–Nov 2026");
  await expect(others.nth(1)).toContainText("FY 2024-25");
  // The latest year agrees: its sources are green. A period not checked colours nothing.
  await expect(
    check
      .getByTestId("xv-compare-block")
      .locator('[data-testid^="xv-column-"][data-standing="agrees"]'),
  ).toHaveCount(2);
  await expect(
    others.nth(0).locator('[data-testid="xv-compare-cell"]:not([data-standing="none"])'),
  ).toHaveCount(0);
  // The earlier year's discrepancy is open, its decision under it; the year to date opens on
  // request to its sources as blocks.
  await expect(others.nth(1)).toHaveAttribute("data-expanded", "true");
  await expect(detail(page, "t-2425").getByTestId("xv-adjudication")).toBeVisible();
  await expect(others.nth(0)).toHaveAttribute("data-expanded", "false");
  // A summed figure in the table opens every line it was added from, not the first: all three
  // highlighted, the viewer stepping between their two pages.
  await others.nth(0).getByTestId("xv-compare-page").click();
  const viewer = page.getByTestId("evidence-viewer");
  await expect(viewer.getByTestId("viewer-evidence-count")).toHaveText("Evidence 1 of 2");
  await expect(viewer.getByTestId("viewer-bbox")).toHaveCount(3);
  await viewer.getByTestId("viewer-evidence-next").click();
  await expect(viewer.getByTestId("viewer-page")).toContainText("Page 2");
  await page.keyboard.press("Escape");
  await others.nth(0).getByTestId("xv-compare-toggle").click();
  await expect(
    detail(page, "t-ytd").locator('[data-testid^="xv-column-"][data-differs]'),
  ).toHaveCount(1);
});

test("an open discrepancy lines up the sources, the gap on each leg and the limit", async ({
  page,
}) => {
  await openBoard(page);
  const columns = (c: Locator) => c.locator('[data-testid^="xv-column-"][data-differs]');

  // Obligations: an undeclared lender's annual outflow, no percentage tolerance.
  const ob2 = await expand(page, "fnd-ob2");
  // No rule line: what the rule compares sits, closed, under How this was checked.
  await expect(ob2.getByTestId("xv-rule-line")).toHaveCount(0);
  await expect(ob2).not.toContainText("owner");
  await expect(columns(ob2)).toHaveCount(2);
  const instalments = ob2.getByTestId("xv-column-instalments");
  await expect(instalments).toHaveAttribute("data-differs", "true");
  await expect(instalments).toHaveAttribute("data-standing", "differs");
  await expect(instalments).toContainText("Instalments in bank statements");
  await expect(instalments).toContainText("Borrower-supplied");
  await expect(instalments).toContainText("Apr 2025 to Mar 2026 · Lotuscrest Bank ·1234");
  await expect(instalments.getByTestId("xv-column-value")).toHaveText(
    "ASHWOOD FINSERV, Tidewater Finance",
  );
  await expect(ob2.getByTestId("xv-column-declaration")).toContainText("Declared");
  const leg = ob2.getByTestId("xv-gap-leg");
  await expect(leg).toHaveAttribute("data-breached", "true");
  await expect(leg).toContainText(
    "Annual outflow to ASHWOOD FINSERV (INR 1.45 lakh a month), not declared",
  );
  await expect(leg).toContainText("INR 17.40 lakh");
  await expect(ob2.getByTestId("xv-tolerance-line")).toHaveCount(0);

  // Turnover: the gap as a share of the larger figure, and the bank's tolerance it breaches.
  const to5 = await expand(page, "fnd-to5");
  await expect(to5.getByTestId("xv-column-gst").getByTestId("xv-column-value")).toHaveText(
    "INR 14.80 cr",
  );
  await expect(to5.getByTestId("xv-column-gst")).toContainText("Aug 2025 to Mar 2026 · 8 returns");
  await expect(to5.getByTestId("xv-column-bank").getByTestId("xv-column-value")).toHaveText(
    "INR 17.19 cr",
  );
  await expect(to5.getByTestId("xv-gap-leg")).toContainText("Gap against GST outward supplies");
  await expect(to5.getByTestId("xv-gap-leg")).toContainText("INR 2.39 cr · 13.9% of bank credits");
  await expect(to5.getByTestId("xv-gap-row")).toHaveText(
    "Gap against GST outward supplies: INR 2.39 cr · 13.9% of bank credits; limit 10%",
  );

  // Identity, more than four documents: a column per group that agrees, the characters that
  // differ from the value most sources give marked, the difference in words, the policy.
  const id1 = await expand(page, "fnd-id1");
  // One quiet line over its sources: the reference it keeps (the draft memo quotes it) and the
  // policy it rests on, beside the way to compare the pages. Nothing on how the rule is written.
  await expect(id1.getByTestId("xv-reference")).toHaveText(
    "Reference XV-000021-03 · Credit policy 3.2: identity of the borrower",
  );
  await expect(id1.getByTestId("xv-how-checked")).toHaveCount(0);
  await expect(columns(id1)).toHaveCount(2);
  const group = id1.getByTestId("xv-column-group-0");
  await expect(group).toContainText(
    "Company PAN, GSTR-3B (PAN within the GSTIN), Income tax return, Declaration of existing facilities, Sourcing message",
  );
  await expect(group).toContainText("4 documents and the sourcing message");
  const bureau = id1.getByTestId("xv-column-group-1");
  await expect(bureau).toHaveAttribute("data-differs", "true");
  await expect(bureau).toContainText("Independent");
  await expect(bureau.getByTestId("xv-column-value")).toHaveText("AAACK1243K");
  await expect(bureau.getByTestId("xv-diff")).toHaveText(["43"]);
  await expect(group.getByTestId("xv-diff")).toHaveCount(0);
  await expect(id1.getByTestId("xv-gap-row")).toHaveCount(0);
  await expect(id1.getByTestId("xv-mismatch")).toHaveText(
    "Commercial bureau report gives AAACK1243K; the other 5 sources give AAACK1234K.",
  );

  // Identity, four documents: a column each.
  const id5 = await expand(page, "fnd-id5");
  await expect(columns(id5)).toHaveCount(4);
  const moa = id5.getByTestId("xv-column-statement-1");
  await expect(moa).toHaveAttribute("data-differs", "true");
  await expect(moa.getByTestId("xv-column-value")).toHaveText("U28999MH2015PTC123465");
  await expect(moa.getByTestId("xv-diff")).toHaveText(["65"]);
  await expect(id5.getByTestId("xv-column-statement-0").getByTestId("xv-diff")).toHaveCount(0);
  await expect(id5.getByTestId("xv-column-statement-2")).toContainText("Independent");
  await expect(id5.getByTestId("xv-column-statement-3")).toContainText("Declared");
  await expect(id5.getByTestId("xv-mismatch")).toHaveText(
    "Memorandum and articles of association gives U28999MH2015PTC123465; the other 3 sources give U28999MH2015PTC123456.",
  );

  // The legs breached against the facility limit, on one line; a lender not declared at all has
  // no percentage and states its problem in its own words.
  const ob1 = await expand(page, "fnd-ob1");
  const legs = ob1.getByTestId("xv-gap-leg");
  await expect(legs).toHaveCount(3);
  await expect(legs.nth(2)).toHaveAttribute("data-breached", "true");
  await expect(legs.nth(2)).toContainText("Lotuscrest Bank: not declared: INR 12.00 lakh");
  await expect(ob1.getByTestId("xv-tolerance-line")).toHaveText("; limit 5%");
});

test("a source's evidence lists the rows behind its figure, totals and exclusions apart", async ({
  page,
}) => {
  await openBoard(page);
  const to5 = await expand(page, "fnd-to5");
  const bank = to5.getByTestId("xv-column-bank");
  await expect(to5.getByTestId("xv-evidence-panel")).toHaveCount(0);
  await bank.getByTestId("xv-open-evidence").click();
  await expect(bank).toHaveAttribute("data-active", "true");
  await expect(bank.getByTestId("xv-open-evidence")).toHaveText("Hide rows");
  const panel = to5.getByTestId("xv-evidence-panel");
  await expect(panel).toHaveAttribute("data-column", "bank");
  await expect(panel.getByRole("columnheader")).toHaveText([
    "Month",
    "Account",
    "Credits",
    "Excluded credits",
    "Page",
  ]);
  await expect(panel.locator('[data-kind="row"]')).toHaveCount(8);
  await expect(panel.locator('[data-kind="row"]').nth(1)).toContainText("Sep 2025");
  await expect(panel.locator('[data-kind="row"]').nth(1)).toContainText("2,31,00,000");
  await expect(panel.locator('[data-kind="row"]').nth(1)).toContainText("20,00,000");
  const total = panel.locator('[data-kind="total"]');
  await expect(total).toContainText("Total Aug 2025 to Mar 2026");
  await expect(total).toContainText("17,54,00,000");
  await expect(total).toContainText("35,00,000");
  // The credits left out of the count follow, each with its date, account and narration.
  await expect(panel).toContainText("Excluded from the count");
  const excluded = panel.locator('[data-kind="excluded"]');
  await expect(excluded).toHaveCount(2);
  await expect(excluded.first()).toContainText("12 Sep 2025");
  await expect(excluded.first()).toContainText(
    "Transfer between the borrower's own accounts: NEFT CR OWN ACCOUNT TRANSFER",
  );
  await expect(excluded.first()).toContainText("20,00,000");

  // Another source's evidence replaces it; its own toggle closes it.
  const gst = to5.getByTestId("xv-column-gst");
  await gst.getByTestId("xv-open-evidence").click();
  await expect(panel).toHaveAttribute("data-column", "gst");
  await expect(bank).toHaveAttribute("data-active", "false");
  await expect(panel.getByRole("columnheader")).toHaveText([
    "Period",
    "Filed",
    "3.1(a)+(b)+(c) outward supplies",
    "Page",
  ]);
  await expect(panel.locator('[data-kind="row"]')).toHaveCount(8);
  await expect(panel.locator('[data-kind="total"]')).toContainText(
    "Aggregate Aug 2025 to Mar 2026",
  );
  await expect(panel.locator('[data-kind="excluded"]')).toHaveCount(0);
  await gst.getByTestId("xv-open-evidence").click();
  await expect(panel).toHaveCount(0);
});

test("a source's page link opens the page its figure was read from", async ({ page }) => {
  const api = await openBoard(page);
  const ob2 = await expand(page, "fnd-ob2");
  await ob2.getByTestId("xv-column-instalments").getByTestId("xv-trace").click();
  const viewer = page.getByTestId("evidence-viewer");
  await expect(viewer.getByTestId("viewer-type")).toHaveText("Bank statement");
  await expect(viewer.getByTestId("viewer-page")).toHaveText("Page 7 · pages 3–9");
  await expect
    .poll(() => api.called("GET", `/api/cases/${KESTREL}/documents/doc-bank/pages/7`).length)
    .toBeGreaterThan(0);
  await page.keyboard.press("Escape");
  await expect(viewer).toHaveCount(0);

  // Each source opens its own document, not the first column's or the first side's.
  await ob2.getByTestId("xv-column-declaration").getByTestId("xv-trace").click();
  await expect(viewer.getByTestId("viewer-type")).toHaveText("Declaration of existing facilities");
  await expect(viewer.getByTestId("viewer-page")).toHaveText("Page 1");
  await page.keyboard.press("Escape");
  const id1 = await expand(page, "fnd-id1");
  await id1.getByTestId("xv-column-group-1").getByTestId("xv-trace").click();
  await expect(viewer.getByTestId("viewer-type")).toHaveText("Commercial bureau report");
  await expect(viewer.getByTestId("viewer-page")).toHaveText("Page 1 · pages 1–4");
  await page.keyboard.press("Escape");
  // A group of documents opens the first of them.
  await id1.getByTestId("xv-column-group-0").getByTestId("xv-trace").click();
  await expect(viewer.getByTestId("viewer-type")).toHaveText("Company PAN");
  await page.keyboard.press("Escape");
  await expect(viewer).toHaveCount(0);
});

test("every evidence row opens its own page, by click or from its page button", async ({
  page,
}) => {
  await openBoard(page);
  const viewer = page.getByTestId("evidence-viewer");
  const to5 = await expand(page, "fnd-to5");
  await to5.getByTestId("xv-column-bank").getByTestId("xv-open-evidence").click();
  const panel = to5.getByTestId("xv-evidence-panel");
  await panel.locator('[data-kind="excluded"]').last().click();
  await expect(viewer.getByTestId("viewer-page")).toHaveText("Page 8 · pages 3–9");
  await page.keyboard.press("Escape");
  await expect(viewer).toHaveCount(0);
  // A total has no page of its own.
  await expect(panel.locator('[data-kind="total"]').getByTestId("xv-evidence-page")).toHaveCount(0);

  await to5.getByTestId("xv-column-gst").getByTestId("xv-open-evidence").click();
  const december = panel.locator('[data-kind="row"]').nth(4);
  await expect(december).toContainText("Dec 2025");
  const pageButton = december.getByTestId("xv-evidence-page");
  // An eye on its own; the page is in its label.
  await expect(pageButton).toHaveText("");
  await expect(pageButton).toHaveAccessibleName("Open page 2");
  await pageButton.focus();
  await page.keyboard.press("Enter");
  await expect(viewer.getByTestId("viewer-type")).toHaveText("GSTR-3B");
  await expect(viewer.getByTestId("viewer-page")).toHaveText("Page 2 · pages 1–2");
  await page.keyboard.press("Escape");

  // The rows of a group of documents each open their own document, not the column's first.
  const id1 = await expand(page, "fnd-id1");
  await id1.getByTestId("xv-column-group-0").getByTestId("xv-open-evidence").click();
  const rows = id1.getByTestId("xv-evidence-panel").getByTestId("xv-evidence-row");
  const opens: [string, string, string][] = [
    ["Income tax return", "Income tax return", "Page 1 · pages 1–3"],
    ["Declaration of existing facilities", "Declaration of existing facilities", "Page 1"],
    ["GSTR-3B (PAN within the GSTIN)", "GSTR-3B", "Page 1 · pages 1–2"],
  ];
  for (const [document, type, at] of opens) {
    await rows.filter({ hasText: document }).click();
    await expect(viewer.getByTestId("viewer-type")).toHaveText(type);
    await expect(viewer.getByTestId("viewer-page")).toHaveText(at);
    await page.keyboard.press("Escape");
    await expect(viewer).toHaveCount(0);
  }
  // The sourcing message has no page.
  await expect(
    rows.filter({ hasText: "Sourcing message" }).getByTestId("xv-evidence-page"),
  ).toHaveCount(0);
});

test("the pages of the sources open side by side", async ({ page }) => {
  await openBoard(page);
  const id5 = await expand(page, "fnd-id5");
  await id5.getByTestId("xv-compare").click();
  const compare = page.getByTestId("evidence-compare");
  const panes = compare.getByTestId("compare-pane");
  // Three at most, the one that differs among them, in the card's order.
  await expect(panes).toHaveCount(3);
  await expect(panes.nth(2)).toContainText("Commercial bureau report: U28999MH2015PTC123456");
  await expect(panes.nth(0)).toContainText("Certificate of incorporation: U28999MH2015PTC123456");
  await expect(panes.nth(1)).toContainText(
    "Memorandum and articles of association: U28999MH2015PTC123465",
  );
  await expect(panes.nth(1).getByTestId("compare-page")).toHaveText("Page 2 · pages 1–12");
  await page.keyboard.press("Escape");
  await expect(compare).toHaveCount(0);
  // A source without a page of its own (the accounts named in the sourcing message) leaves a
  // single page: nothing to compare.
  const ba1 = await expand(page, "fnd-ba1");
  await expect(ba1.getByTestId("xv-compare")).toHaveCount(0);
});

test("a decision needs a choice and a comment of at least three characters", async ({ page }) => {
  const api = await openBoard(page);
  const id1 = await expand(page, "fnd-id1");
  const form = id1.getByTestId("xv-adjudication");
  await expect(form.getByRole("radiogroup")).toBeVisible();
  await expect(form.getByRole("radio")).toHaveCount(3);
  await expect(form).toContainText("A valid finding; it stays on the query list");
  await expect(form).toContainText("Not a valid finding");
  await expect(form).toContainText("Hand to the Credit Manager; stays open and blocking");
  const save = form.getByTestId("xv-save-decision");
  await expect(save).toBeDisabled();
  await form.getByTestId("xv-comment").fill("The bureau misreads two digits of the PAN.");
  await expect(save).toBeDisabled();
  await form.getByTestId("xv-decision-dismiss").check();
  await expect(save).toBeEnabled();
  // Spaces do not count.
  await form.getByTestId("xv-comment").fill("  ok  ");
  await expect(save).toBeDisabled();
  await form.getByTestId("xv-comment").fill("     ");
  await expect(save).toBeDisabled();
  expect(api.called("POST", decisionPath("fnd-id1"))).toHaveLength(0);
  await form.getByTestId("xv-comment").fill("Yes");
  await expect(save).toBeEnabled();
});

test("accepting, dismissing and escalating update the card, its area, the header and the banner", async ({
  page,
}) => {
  const api = await openBoard(page);
  const banner = page.getByTestId("xv-banner");
  const summary = page.getByTestId("xv-summary-line");
  const identity = areaCard(page, "identity");
  const progress = () => api.called("GET", `/api/cases/${KESTREL}/progress`).length;
  const progressBefore = progress();

  // Accept: recorded on the card; the area and the board count one open discrepancy fewer.
  const accepted = "The bureau report is wrong; the PAN card and the returns agree.";
  const id1 = await decide(page, "fnd-id1", "accept", accepted);
  await expect(page.getByText("Decision recorded").first()).toBeVisible();
  const recorded = id1.getByTestId("xv-recorded-decision");
  await expect(recorded).toHaveAttribute("data-decision", "accept");
  await expect(recorded).toContainText("Accepted");
  await expect(recorded).toContainText("Ananya Krishnan · 09 Oct 2026, 15:15");
  await expect(recorded).toContainText(accepted);
  await expect(card(page, "fnd-id1")).not.toContainText("Blocks submission");
  await expect(card(page, "fnd-id1").getByTestId("xv-compare-result")).toContainText("Accepted");
  expect(api.called("POST", decisionPath("fnd-id1")).map((c) => c.body)).toEqual([
    { decision: "accept", comment: accepted },
  ]);
  await expect(identity.getByTestId("xv-area-open")).toHaveText("1");
  await expect(identity.getByTestId("xv-area-severity")).toHaveText("1 serious");
  await expect(identity.getByTestId("xv-area-others")).toHaveText(
    "1 of 2 decided · 1 could not be checked",
  );
  await expect(identity.getByTestId("xv-area-top")).toHaveText("CIN differs between documents");
  await expect(summary).toHaveText("5 discrepancies need a decision.");
  // The banner moves on to the next blocking discrepancy.
  await expect(banner).toContainText("Submission blocked: 1 serious discrepancy needs a decision");
  await expect(banner).toContainText("CIN differs between documents");
  await expect(page.getByTestId("xv-review-now")).toHaveAttribute("data-target", "fnd-id5");
  // The stage progress refreshes with it, without reloading the page.
  await expect.poll(progress).toBeGreaterThan(progressBefore);

  // Escalate: the discrepancy stays open and blocking, now with the Credit Manager.
  const escalated = "The registrar's record is needed to settle the CIN.";
  const id5 = await decide(page, "fnd-id5", "escalate", escalated);
  const note = id5.getByTestId("xv-escalation-note");
  await expect(note).toContainText(
    "Escalated to the Credit Manager by Ananya Krishnan · 09 Oct 2026, 15:15",
  );
  await expect(note).toContainText(escalated);
  await expect(card(page, "fnd-id5")).toContainText("Escalated");
  await expect(card(page, "fnd-id5")).toContainText("Blocks submission");
  await expect(id5.getByTestId("xv-waiting-manager")).toBeVisible();
  expect(api.called("POST", decisionPath("fnd-id5")).map((c) => c.body)).toEqual([
    { decision: "escalate", comment: escalated },
  ]);
  await expect(identity.getByTestId("xv-area-open")).toHaveText("1");
  await expect(identity.getByTestId("xv-area-blocking")).toBeVisible();
  await expect(summary).toHaveText("5 discrepancies need a decision.");
  await expect(banner).toContainText("1 serious discrepancy needs a decision");

  // Dismiss: the area's only discrepancy decided.
  const ba1 = await decide(page, "fnd-ba1", "dismiss", "Closed in March; the letter is on file.");
  await expect(ba1.getByTestId("xv-recorded-decision")).toHaveAttribute("data-decision", "dismiss");
  await expect(card(page, "fnd-ba1")).toContainText("Dismissed");
  const accounts = areaCard(page, "accounts");
  await expect(accounts).toHaveAttribute("data-status", "decided");
  await expect(accounts.getByTestId("xv-area-open")).toHaveCount(0);
  await expect(accounts.getByTestId("xv-area-standing")).toHaveText("Every discrepancy decided");
  await expect(section(page, "accounts")).toHaveAttribute("data-status", "decided");
  await expect(summary).toHaveText("4 discrepancies need a decision.");
});

test("deciding every blocking discrepancy clears the banner; the Next bar leads on", async ({
  page,
}) => {
  await openBoard(page);
  await decide(page, "fnd-id1", "accept", "The bureau report is wrong; a correction is requested.");
  await expect(card(page, "fnd-id1")).toContainText("Accepted");
  await expect(page.getByTestId("xv-banner")).toBeVisible();
  await decide(
    page,
    "fnd-id5",
    "dismiss",
    "A typing slip in the memorandum; the certificate governs.",
  );
  await expect(page.getByTestId("xv-banner")).toHaveCount(0);
  await expect(page.getByTestId("xv-area-blocking")).toHaveCount(0);
  await expect(areaCard(page, "identity")).toHaveAttribute("data-status", "decided");
  // The serious discrepancies that do not block stay open.
  await expect(areaCard(page, "obligations").getByTestId("xv-area-severity")).toHaveText(
    "2 serious",
  );
  await page.getByTestId("next-step-link").click();
  await expect(page).toHaveURL(new RegExp(`/appraisals/${KESTREL}/policy$`));
});

test("an escalated discrepancy is read-only for the analyst until the Credit Manager decides", async ({
  page,
}) => {
  const api = new MockApi();
  api.review.push(structuredClone(ESCALATED_ITEM));
  await openBoard(page, api);
  const ob1 = await expand(page, "fnd-ob1");
  const note = ob1.getByTestId("xv-escalation-note");
  await expect(note).toContainText(
    "Escalated to the Credit Manager by Ananya Krishnan · 08 Oct 2026, 16:50",
  );
  await expect(note).toContainText("the Credit Manager should decide");
  await expect(ob1.getByTestId("xv-decision-accept")).toBeDisabled();
  await expect(ob1.getByTestId("xv-decision-dismiss")).toBeDisabled();
  await expect(ob1.getByTestId("xv-decision-escalate")).toHaveCount(0);
  await expect(ob1.getByTestId("xv-comment")).toBeDisabled();
  await expect(ob1.getByTestId("xv-save-decision")).toBeDisabled();
  await expect(ob1.getByTestId("xv-waiting-manager")).toHaveText("Waiting for the Credit Manager");

  // The review queue says so too.
  await page.goto("/review");
  const row = page.getByTestId("review-row").filter({ has: page.getByTestId("review-escalated") });
  await expect(row).toHaveCount(1);
  await expect(row.getByTestId("review-escalated")).toHaveText("Escalated");
  await expect(row.getByTestId("decide-waiting")).toBeDisabled();
  await expect(row).toContainText("Waiting for the Credit Manager");
  await expect(row.getByTestId("decide")).toHaveCount(0);
});

test("the Credit Manager decides an escalated discrepancy on the board", async ({ page }) => {
  const api = new MockApi();
  api.review.push(structuredClone(ESCALATED_ITEM));
  await signedIn(page, api, MANAGER);
  await page.goto("/review");
  const row = page.getByTestId("review-row").filter({ has: page.getByTestId("review-escalated") });
  await expect(row.getByTestId("decide")).toBeEnabled();
  await expect(row.getByTestId("decide-waiting")).toHaveCount(0);

  await page.goto(BOARD);
  const ob1 = await expand(page, "fnd-ob1");
  await expect(ob1.getByTestId("xv-waiting-manager")).toHaveCount(0);
  // Already with the Credit Manager: accept or dismiss, not escalate again.
  await expect(ob1.getByTestId("xv-decision-escalate")).toHaveCount(0);
  const comment = "The sanction letter governs: INR 55 lakh; a corrected declaration is requested.";
  await ob1.getByTestId("xv-decision-accept").check();
  await ob1.getByTestId("xv-comment").fill(comment);
  await ob1.getByTestId("xv-save-decision").click();
  const recorded = ob1.getByTestId("xv-recorded-decision");
  await expect(recorded).toContainText("Accepted");
  await expect(recorded).toContainText("Meenal Kulkarni · 09 Oct 2026, 15:15");
  // The escalation stays on the record beside the decision.
  await expect(ob1.getByTestId("xv-escalation-note")).toContainText("Ananya Krishnan");
  await expect(card(page, "fnd-ob1")).not.toContainText("Escalated");
  expect(api.called("POST", decisionPath("fnd-ob1")).map((c) => c.body)).toEqual([
    { decision: "accept", comment },
  ]);
  const obligations = areaCard(page, "obligations");
  await expect(obligations.getByTestId("xv-area-severity")).toHaveText("1 serious");
  await expect(obligations.getByTestId("xv-area-others")).toHaveText("1 of 2 decided");

  // Decided, it leaves the open review queue: once the queue has loaded, its other items are
  // there and the escalated one is not.
  expect(api.review.find((r) => r.id === "r-ob1")).toMatchObject({
    status: "decided",
    decision: "confirm",
    reason: comment,
  });
  await page.goto("/review");
  await expect(page.getByTestId("review-row")).toHaveCount(2);
  await expect(page.getByTestId("review-row").filter({ hasText: "OB-01" })).toHaveCount(0);
  await expect(page.getByTestId("review-escalated")).toHaveCount(0);
});

test.describe("in the review queue, a discrepancy is decided with a comment", () => {
  const HINT =
    "Every decision on a discrepancy is recorded with a comment of at least 3 characters, whether it is confirmed or waived.";

  test("an escalated one needs the comment to confirm as well as to waive", async ({ page }) => {
    const api = new MockApi();
    api.review.push(structuredClone(ESCALATED_ITEM));
    await signedIn(page, api, MANAGER);
    await page.goto("/review");
    const row = page
      .getByTestId("review-row")
      .filter({ has: page.getByTestId("review-escalated") });
    await row.getByTestId("decide").click();
    const dialog = page.getByTestId("decision-dialog");
    const reason = dialog.getByTestId("decision-reason");
    const record = dialog.getByTestId("record-decision");
    // Confirm is chosen: the comment is asked for all the same.
    await expect(dialog.getByRole("radio", { name: "Confirm" })).toBeChecked();
    await expect(dialog).toContainText("Comment (required)");
    await expect(dialog.getByTestId("decision-reason-hint")).toHaveText(HINT);
    await expect(record).toBeDisabled();
    await reason.fill("ok");
    await expect(record).toBeDisabled();
    await reason.fill("  ok   ");
    await expect(record).toBeDisabled();
    // Waive asks for it too.
    await dialog.getByText("Waive", { exact: true }).click();
    await expect(record).toBeDisabled();
    await reason.fill("The declaration is corrected; the sanction letter governs.");
    await expect(record).toBeEnabled();
    await dialog.getByText("Confirm", { exact: true }).click();
    await expect(record).toBeEnabled();
    expect(api.called("POST", "/api/review/r-ob1/decision")).toHaveLength(0);

    await record.click();
    await expect(dialog).toHaveCount(0);
    expect(api.called("POST", "/api/review/r-ob1/decision").map((c) => c.body)).toEqual([
      {
        decision: "confirm",
        reason: "The declaration is corrected; the sanction letter governs.",
        value: null,
      },
    ]);
    // Confirmed in the queue, it is accepted on the board.
    await page.goto(BOARD);
    const ob1 = await expand(page, "fnd-ob1");
    await expect(ob1.getByTestId("xv-recorded-decision")).toContainText("Accepted");
    await expect(ob1.getByTestId("xv-recorded-decision")).toContainText(
      "The declaration is corrected; the sanction letter governs.",
    );
  });

  test("one that was never escalated needs the comment too", async ({ page }) => {
    const api = new MockApi();
    api.review.push(structuredClone(FINDING_ITEM));
    await signedIn(page, api);
    await page.goto("/review");
    await page.getByTestId("kind-finding").click();
    await page.getByTestId("decide").click();
    const dialog = page.getByTestId("decision-dialog");
    const reason = dialog.getByTestId("decision-reason");
    const record = dialog.getByTestId("record-decision");
    await expect(dialog.getByRole("radio", { name: "Confirm" })).toBeChecked();
    await expect(dialog).toContainText("Comment (required)");
    await expect(dialog).not.toContainText("Reason (optional)");
    await expect(dialog.getByTestId("decision-reason-hint")).toHaveText(HINT);
    await expect(record).toBeDisabled();
    await reason.fill("ok");
    await expect(record).toBeDisabled();
    await dialog.getByText("Waive", { exact: true }).click();
    await expect(record).toBeDisabled();
    await dialog.getByText("Confirm", { exact: true }).click();
    await reason.fill("Equipment lease instalments, now declared.");
    await expect(record).toBeEnabled();
    expect(api.called("POST", "/api/review/r-finding/decision")).toHaveLength(0);
    await record.click();
    await expect(dialog).toHaveCount(0);
    expect(api.called("POST", "/api/review/r-finding/decision").map((c) => c.body)).toEqual([
      { decision: "confirm", reason: "Equipment lease instalments, now declared.", value: null },
    ]);
    // Confirmed in the queue, it is accepted on the board, with the comment.
    await page.goto(BOARD);
    const ob2 = await expand(page, "fnd-ob2");
    await expect(ob2.getByTestId("xv-recorded-decision")).toContainText("Accepted");
    await expect(ob2.getByTestId("xv-recorded-decision")).toContainText(
      "Equipment lease instalments, now declared.",
    );
    await expect(ob2.getByTestId("xv-no-comment")).toHaveCount(0);
  });

  test("the engine's refusal shows in the dialog", async ({ page }) => {
    const api = new MockApi();
    api.review.push(structuredClone(FINDING_ITEM));
    await signedIn(page, api);
    await page.goto("/review");
    await page.getByTestId("kind-finding").click();
    await page.getByTestId("decide").click();
    const dialog = page.getByTestId("decision-dialog");
    const error = dialog.getByTestId("decision-error");
    await dialog.getByTestId("decision-reason").fill("Equipment lease instalments, now declared.");
    // Escalated by someone else since the queue loaded: the Credit Manager decides it now.
    api.review.find((r) => r.id === "r-finding")!.escalated = true;
    await dialog.getByTestId("record-decision").click();
    await expect(error).toHaveText("an escalated discrepancy is decided by the Credit Manager");
    await expect(dialog).toBeVisible();
    // Typing clears it.
    await dialog.getByTestId("decision-reason").fill("Equipment lease instalments, declared now.");
    await expect(error).toHaveCount(0);
    // A comment the engine refuses: its words, as given.
    api.review.find((r) => r.id === "r-finding")!.escalated = false;
    api.on("POST", /^\/api\/review\/r-finding\/decision$/, () => ({
      status: 422,
      json: { detail: "a comment is required for every decision on a discrepancy" },
    }));
    await dialog.getByTestId("record-decision").click();
    await expect(error).toHaveText("a comment is required for every decision on a discrepancy");
    await expect(dialog.locator("[data-testid^='state-']")).toHaveCount(0);
    expect(api.review.find((r) => r.id === "r-finding")).toMatchObject({ status: "open" });
  });

  test("a decision recorded without a comment says so on the board", async ({ page }) => {
    // Recorded in the queue before every decision on a discrepancy needed a comment.
    const api = new MockApi();
    api.boards.set(
      KESTREL,
      boardWith((items) => {
        const ob2 = items.find((i) => i.finding.id === "fnd-ob2")!;
        ob2.adjudicated = true;
        ob2.decision = xvDecision("accept", "", XV_DECIDED_AT);
        return items;
      }),
    );
    await openBoard(page, api);
    const ob2 = await expand(page, "fnd-ob2");
    await expect(ob2.getByTestId("xv-recorded-decision")).toContainText("Accepted");
    await expect(ob2.getByTestId("xv-no-comment")).toHaveText(
      "No comment was recorded with this decision.",
    );
  });
});

test("a refusal says why on the card, and the board then shows what changed meanwhile", async ({
  page,
}) => {
  const api = await openBoard(page);
  const items = api.boards.get(KESTREL)!.items;
  const meanwhile = (id: string) => items.find((i) => i.finding.id === id)!;
  const boardReads = () => api.called("GET", `/api/cases/${KESTREL}/cross-verification`).length;
  const summary = page.getByTestId("xv-summary-line");

  // Escalated by someone else since the board loaded: only the Credit Manager may decide it.
  meanwhile("fnd-ba1").escalation = xvDecision("escalate", "For the manager.", XV_DECIDED_AT);
  let reads = boardReads();
  const ba1 = await decide(page, "fnd-ba1", "dismiss", "The account was closed in March.");
  await expect(ba1.getByTestId("xv-decision-error")).toHaveText(
    "an escalated discrepancy is decided by the Credit Manager",
  );
  await expect.poll(boardReads).toBeGreaterThan(reads);
  // The board now shows the escalation, and the card waits for the Credit Manager.
  await expect(ba1.getByTestId("xv-escalation-note")).toContainText("For the manager.");
  await expect(card(page, "fnd-ba1")).toContainText("Escalated");
  await expect(ba1.getByTestId("xv-waiting-manager")).toBeVisible();
  await expect(ba1.getByTestId("xv-save-decision")).toBeDisabled();
  await expect(ba1.getByTestId("xv-recorded-decision")).toHaveCount(0);
  await expect(summary).toHaveText("6 discrepancies need a decision.");
  await expect(areaCard(page, "accounts").getByTestId("xv-area-open")).toHaveText("1");

  // Decided by someone else since the board loaded.
  Object.assign(meanwhile("fnd-to5"), {
    adjudicated: true,
    decision: xvDecision("accept", "Exports under LUT explain it.", XV_DECIDED_AT, MANAGER),
  });
  reads = boardReads();
  const to5 = await decide(page, "fnd-to5", "accept", "GST leaves out the exports.");
  await expect(to5.getByTestId("xv-decision-error")).toHaveText(
    "this discrepancy has already been decided",
  );
  await expect.poll(boardReads).toBeGreaterThan(reads);
  // The decision made meanwhile replaces the form, the refusal still said above it; the
  // analyst's own was never recorded.
  const recorded = to5.getByTestId("xv-recorded-decision");
  await expect(recorded).toContainText("Meenal Kulkarni");
  await expect(recorded).toContainText("Exports under LUT explain it.");
  await expect(recorded).not.toContainText("GST leaves out the exports.");
  await expect(to5.getByTestId("xv-adjudication")).toHaveCount(0);
  await expect(card(page, "fnd-to5")).toContainText("Accepted");
  expect(api.called("POST", decisionPath("fnd-to5"))).toHaveLength(1);
  // The header and the area count it, as the engine does.
  await expect(summary).toHaveText("5 discrepancies need a decision.");
  const turnover = areaCard(page, "turnover");
  await expect(turnover).toHaveAttribute("data-status", "decided");
  await expect(turnover.getByTestId("xv-area-standing")).toHaveText("Every discrepancy decided");
});

test("a request refused because its check ran meanwhile: the board shows the check as it stands", async ({
  page,
}) => {
  const api = await openBoard(page);
  const boardReads = () => api.called("GET", `/api/cases/${KESTREL}/cross-verification`).length;
  const row = page.locator('[data-testid="xv-incomplete-row"][data-rule="ID-04"]');
  await expect(row.getByTestId("xv-add-query")).toBeVisible();
  // The director KYC arrived and the check ran again since the board loaded: it passed.
  const id4 = api.boards.get(KESTREL)!.items.find((i) => i.finding.id === "fnd-id4")!;
  Object.assign(id4.finding, {
    outcome: "pass",
    explanation: "The same 2 person(s) in 3 sources.",
    missing: [],
    request: null,
  });
  const reads = boardReads();
  await row.getByTestId("xv-add-query").click();
  await expect.poll(boardReads).toBeGreaterThan(reads);
  // Nothing went on the query list; the check now sits with the passed ones.
  await expect(row).toHaveCount(0);
  await expect(section(page, "identity").getByTestId("xv-incomplete")).toHaveCount(0);
  // Nothing left that could not be checked, and no zero count to say so.
  await expect(areaCard(page, "identity").getByTestId("xv-area-others")).toHaveCount(0);
  expect((api.queries.get(KESTREL) ?? []).some((q) => q.source_ref?.startsWith("ID-04"))).toBe(
    false,
  );
});

test("an error the engine did not word for the reader shows as the designed state", async ({
  page,
}) => {
  const api = await openBoard(page);
  // The service fails while a decision is recorded.
  api.on("POST", /\/cross-verification\/findings\/fnd-ba1\/decision$/, () => ({
    status: 500,
    json: {},
  }));
  const ba1 = await decide(page, "fnd-ba1", "dismiss", "The account was closed in March.");
  const error = ba1.getByTestId("xv-decision-error");
  await expect(error.getByTestId("state-failed")).toContainText("Something went wrong");
  await expect(error).not.toContainText("Internal Server Error");
  // Unreachable while a request goes on the query list.
  await page.route("**/cross-verification/findings/fnd-id4/query", (route) => route.abort());
  const id4 = page.locator('[data-testid="xv-incomplete-row"][data-rule="ID-04"]');
  await showArea(page, "identity");
  await id4.getByTestId("xv-add-query").click();
  const queryError = id4.getByTestId("xv-query-error");
  await expect(queryError.getByTestId("state-unreachable")).toContainText(
    "The service is not reachable",
  );
  await expect(queryError).not.toContainText("Failed to fetch");
  // A role without the permission reads as such, not as the engine's log line.
  api.on("POST", /\/cross-verification\/findings\/fnd-to1\/query$/, () => ({
    status: 403,
    json: { detail: "role 'credit_analyst' lacks 'review.decide'" },
  }));
  const to1 = page.locator('[data-testid="xv-incomplete-row"][data-rule="TO-01"]');
  await showArea(page, "turnover");
  await to1.getByTestId("xv-add-query").click();
  await expect(to1.getByTestId("xv-query-error").getByTestId("state-forbidden")).toContainText(
    "Not part of your role",
  );
  await expect(to1.getByTestId("xv-query-error")).not.toContainText("lacks");
});

test("without review.decide the decisions are read-only", async ({ page }) => {
  const reader = {
    ...ANALYST,
    permissions: ANALYST.permissions.filter((p) => p !== "review.decide"),
  };
  await openBoard(page, new MockApi(), reader);
  const ob2 = await expand(page, "fnd-ob2");
  await expect(ob2.getByTestId("xv-read-only")).toHaveText("Waiting for a reviewer's decision.");
  await expect(ob2.getByRole("radio")).toHaveCount(0);
  await expect(ob2.getByTestId("xv-save-decision")).toHaveCount(0);
  await expect(page.getByTestId("xv-add-query")).toHaveCount(0);
});

test("each area lists its checks that could not run and what would complete them", async ({
  page,
}) => {
  const api = await openBoard(page);
  const identity = section(page, "identity").getByTestId("xv-incomplete");
  const turnover = section(page, "turnover").getByTestId("xv-incomplete");
  await showArea(page, "identity");
  await expect(identity.getByRole("heading")).toHaveText("Could not be checked (1)");
  await showArea(page, "turnover");
  await expect(turnover.getByRole("heading")).toHaveText("Could not be checked (3)");
  expect(await rules(identity.getByTestId("xv-incomplete-row"))).toEqual(["ID-04"]);
  expect(await rules(turnover.getByTestId("xv-incomplete-row"))).toEqual([
    "TO-01",
    "TO-02",
    "TO-03",
  ]);
  // Hidden where every check ran.
  await expect(section(page, "accounts").getByTestId("xv-incomplete")).toHaveCount(0);
  await expect(section(page, "obligations").getByTestId("xv-incomplete")).toHaveCount(0);
  const row = (rule: string) =>
    page.locator(`[data-testid="xv-incomplete-row"][data-rule="${rule}"]`);

  // What it compares, why it could not run, and what would complete it.
  const to1 = row("TO-01");
  await expect(to1).toContainText("Audited turnover against GST outward supplies · FY 2025-26");
  await expect(to1).toContainText("GST outward supplies covers 8 of 12 months");
  await expect(to1.getByTestId("xv-request")).toHaveText(
    "To complete it, provide GSTR-3B returns for Apr 2025 to Jul 2025.",
  );
  await to1.getByTestId("xv-add-query").click();
  await expect(to1.getByTestId("xv-on-query-list")).toHaveText("On the query list");
  await expect(to1.getByTestId("xv-add-query")).toHaveCount(0);
  expect(
    api.called("POST", `/api/cases/${KESTREL}/cross-verification/findings/fnd-to1/query`),
  ).toHaveLength(1);
  await expect(row("TO-02").getByTestId("xv-on-query-list")).toBeVisible();

  // A document not on file: the request, and the way to add documents.
  await showArea(page, "identity");
  await expect(row("ID-04").getByTestId("xv-request")).toHaveText(
    "To complete it, provide the director KYC.",
  );
  await expect(row("ID-04").getByTestId("xv-add-query")).toBeVisible();
  await expect(row("ID-04").getByTestId("xv-add-documents")).toHaveAttribute(
    "href",
    `/appraisals/${KESTREL}/documents`,
  );

  // Waiting for a person's review: nothing to ask for; the value opens at its page.
  const to3 = row("TO-03");
  await showArea(page, "turnover");
  await expect(to3.getByTestId("xv-request")).toHaveCount(0);
  await expect(to3.getByTestId("xv-add-query")).toHaveCount(0);
  await to3.getByTestId("xv-awaiting-review").click();
  const viewer = page.getByTestId("evidence-viewer");
  await expect(viewer.getByTestId("viewer-page")).toHaveText("Page 7 · pages 3–9");
  await expect(viewer.getByTestId("viewer-value")).toHaveText("41,02,300");
  await page.keyboard.press("Escape");

  // The request is on the pre-login query list.
  await page.goto(`/appraisals/${KESTREL}/completeness#queries`);
  await expect(page.getByTestId("query-list")).toContainText(
    "Please provide GSTR-3B returns for Apr 2025 to Jul 2025, so that the check “Audited turnover against GST outward supplies” can be completed.",
  );
});

test("each area keeps its passed checks closed, with the checks that did not apply and why", async ({
  page,
}) => {
  await openBoard(page);
  const identity = section(page, "identity").getByTestId("xv-passed");
  await expect(identity).not.toHaveAttribute("open", "");
  const summary = identity.locator("summary");
  await expect(summary).toContainText("Passed (4)");
  await expect(summary).toContainText("Not applicable (1)");
  await expect(identity.getByTestId("xv-passed-row").first()).toBeHidden();
  await summary.click();
  expect(await rules(identity.getByTestId("xv-passed-row"))).toEqual([
    "ID-02",
    "ID-03",
    "ID-06",
    "ID-07",
  ]);
  await expect(identity.locator('[data-testid="xv-passed-row"][data-rule="ID-02"]')).toHaveText(
    "GSTIN consistent across documents · Consistent across 3 sources.",
  );
  await expect(identity.getByTestId("xv-not-applicable-row")).toHaveText([
    "Directors in the memorandum are accounted for · No director is named in the memorandum.",
  ]);

  // Hidden where nothing passed and everything applied.
  await expect(section(page, "turnover").getByTestId("xv-passed")).toHaveCount(0);

  const obligations = section(page, "obligations").getByTestId("xv-passed");
  await showArea(page, "obligations");
  await expect(obligations.locator("summary")).toHaveText("Passed (1)");
  await obligations.locator("summary").click();
  await expect(obligations.getByTestId("xv-passed-row")).toHaveText([
    "Borrowings in the books are serviced in the bank · FY 2025-26 · The borrowings in the books are serviced in the bank statements.",
  ]);
  await expect(section(page, "accounts").getByTestId("xv-passed").locator("summary")).toHaveText(
    "Passed (1)",
  );
});

test("a set that agrees shows its members in the area, not in the passed list", async ({
  page,
}) => {
  const api = new MockApi();
  api.boards.set(
    KESTREL,
    boardWith((items) => {
      for (const item of items) {
        if (item.finding.rule_id === "ID-06")
          item.finding.detail = {
            columns: ["DIN", "Memorandum and articles of association", "Status"],
            rows: [
              {
                label: "Meera Iyer",
                cells: ["01234567", "✓", "agrees"],
                flagged: false,
                flagged_cells: [],
              },
              {
                label: "Arjun Rao",
                cells: ["07654321", "✓", "agrees"],
                flagged: false,
                flagged_cells: [],
              },
            ],
          };
      }
      return items;
    }),
  );
  await openBoard(page, api);
  const members = section(page, "identity").locator(
    '[data-testid="xv-agreed-members"][data-rule="ID-06"]',
  );
  await expect(members).toBeVisible();
  await expect(members).toContainText("Director identifiers agree");
  await expect(members).not.toContainText("disagree");
  await expect(members).toContainText("Agrees");
  await expect(members.locator("tbody tr")).toHaveCount(2);
  await expect(members).toContainText("Meera Iyer");
  const passed = section(page, "identity").getByTestId("xv-passed");
  await expect(passed.locator("summary")).toContainText("Passed (3)");
  await passed.locator("summary").click();
  expect(await rules(passed.getByTestId("xv-passed-row"))).toEqual(["ID-02", "ID-03", "ID-07"]);
});

test("no area repeats its checks in a facts panel, and the board reads no facts", async ({
  page,
}) => {
  const api = await openBoard(page);
  for (const area of AREAS) {
    await showArea(page, area);
    await expect(section(page, area).getByTestId("xv-facts")).toHaveCount(0);
  }
  // The credits left out of the bank figure are with it, under its rows.
  const to5 = await expand(page, "fnd-to5");
  await to5.getByTestId("xv-column-bank").getByTestId("xv-open-evidence").click();
  await expect(to5.getByTestId("xv-evidence-panel")).toContainText("Excluded from the count");
  expect(api.called("GET", `/api/cases/${KESTREL}/facts`)).toHaveLength(0);
});

test("a board without discrepancies says so and leaves the draft open", async ({ page }) => {
  const api = new MockApi();
  api.boards.set(
    KESTREL,
    boardWith((items) => items.filter((i) => i.finding.outcome !== "fail")),
  );
  await openBoard(page, api);
  // No discrepancy, but the checks that could not run are said, not hidden.
  await expect(page.getByTestId("xv-summary-line")).toHaveText(
    "No discrepancies found; 4 check(s) could not run.",
  );
  await expect(page.getByTestId("xv-banner")).toHaveCount(0);
  const statuses = {
    identity: "incomplete",
    turnover: "incomplete",
    accounts: "clear",
    obligations: "clear",
  };
  for (const [area, status] of Object.entries(statuses)) {
    await expect(areaCard(page, area)).toHaveAttribute("data-status", status);
    await expect(areaCard(page, area).getByTestId("xv-area-open")).toHaveCount(0);
    // An area with a check that could not run says how many, never "all checks agree".
    await expect(areaCard(page, area).getByTestId("xv-area-standing")).toHaveText(
      status === "incomplete" ? /^\d+ could not be checked$/ : "All checks agree",
    );
  }
  await expect(page.locator('[data-expanded="true"]')).toHaveCount(0);
  await expect(page.getByTestId("next-step-link")).toHaveAttribute("data-to", "policy");
});

test("before any check has run, the board says so", async ({ page }) => {
  await signedIn(page, new MockApi());
  await page.goto(`/appraisals/${SAFFRON}/cross-verification`);
  await expect(page.getByTestId("xv-summary-line")).toHaveText("No checks have run yet.");
  await expect(page.getByTestId("xv-board")).toContainText("No checks yet");
  await expect(page.getByTestId("xv-meta-line")).toHaveCount(0);
  await expect(page.getByTestId("xv-banner")).toHaveCount(0);
  await expect(page.getByTestId("xv-overview")).toHaveCount(0);
});

/** Every card open, with the evidence of one of its sources, the line-by-line tables, and in
 * every area the passed checks and the facts. */
async function openEverything(page: Page) {
  const evidence: [string, string][] = [
    ["fnd-ob2", "instalments"],
    ["fnd-ob1", "bureau"],
    ["fnd-id1", "group-0"],
    ["fnd-id5", "statement-1"],
    ["fnd-to5", "bank"],
    ["fnd-ba1", "declared"],
    ["fnd-to4", "audited"],
  ];
  for (const [id, column] of evidence) {
    const c = await expand(page, id);
    await c.getByTestId(`xv-column-${column}`).getByTestId("xv-open-evidence").click();
    await expect(c.getByTestId("xv-evidence-panel")).toBeVisible();
  }
  // One area's section at a time: open the rest of each in turn, the page never scrolling sideways.
  for (const area of AREAS) {
    await showArea(page, area);
    const s = section(page, area);
    for (const lines of await s.getByTestId("xv-line-by-line").all()) {
      if ((await lines.getAttribute("open")) === null) await lines.locator("summary").click();
      await expect(lines.getByTestId("xv-detail-table")).toBeVisible();
    }
    for (const passed of await s.getByTestId("xv-passed").all())
      await passed.locator("summary").click();
    expect(await scrollsSideways(page), `the ${area} section scrolls sideways`).toBe(false);
  }
}

type CardLayout = {
  y: number;
  height: number;
  /** Where the top finding and the key figures start (null when the card has none). */
  top: number | null;
  figures: number | null;
  /** Whether every key figure sits inside the card. */
  inside: boolean;
};

/** Each area card, in order, measured at once and only once the page has stopped moving: the
 * case header and the scroll bar arrive after the board, and both move or reflow the cards. */
async function overviewLayout(page: Page): Promise<CardLayout[]> {
  const measure = () =>
    page.getByTestId("xv-overview").evaluate((overview) =>
      Array.from(overview.querySelectorAll("[data-testid^='xv-area-card-']"), (card) => {
        const box = card.getBoundingClientRect();
        const start = (testId: string) => {
          const el = card.querySelector(`[data-testid="${testId}"]`);
          return el ? Math.round(el.getBoundingClientRect().y) : null;
        };
        const lines = Array.from(card.querySelectorAll('[data-testid="xv-area-highlight"]'));
        return {
          y: Math.round(box.y),
          height: Math.round(box.height),
          top: start("xv-area-top"),
          figures: start("xv-area-highlights"),
          inside: lines.every((line) => {
            const b = line.getBoundingClientRect();
            return (
              b.left >= box.left - 0.5 &&
              b.right <= box.right + 0.5 &&
              b.top >= box.top - 0.5 &&
              b.bottom <= box.bottom + 0.5
            );
          }),
        };
      }),
    );
  let last = "";
  await expect
    .poll(
      async () => {
        const now = JSON.stringify(await measure());
        const settled = now === last;
        last = now;
        return settled;
      },
      { intervals: [100, 200, 300, 500] },
    )
    .toBe(true);
  return JSON.parse(last) as CardLayout[];
}

/** The vertical position of each area card, in order. */
async function cardTops(page: Page): Promise<number[]> {
  return (await overviewLayout(page)).map((c) => c.y);
}

test.describe("at 1366 px, beside the side menu", () => {
  test.use({ viewport: { width: 1366, height: 768 } });

  test("the four area cards share a row, and nothing scrolls sideways", async ({ page }) => {
    await openBoard(page);
    await expect(page.getByTestId("case-nav")).toBeVisible();
    const tops = await cardTops(page);
    expect(new Set(tops).size).toBe(1);
    expect(await scrollsSideways(page)).toBe(false);
    await openEverything(page);
    expect(await scrollsSideways(page)).toBe(false);
  });

  test("the cards keep one height, their parts level, the key figures inside", async ({ page }) => {
    await openBoard(page);
    const cards = await overviewLayout(page);
    expect(new Set(cards.map((c) => c.height)).size).toBe(1);
    // The top findings and the key figures start level across the row.
    expect(new Set(cards.map((c) => c.top)).size).toBe(1);
    expect(new Set(cards.map((c) => c.figures)).size).toBe(1);
    expect(cards.map((c) => c.inside)).toEqual([true, true, true, true]);
    expect(await scrollsSideways(page)).toBe(false);
  });
});

test.describe("on a narrower screen", () => {
  test.use({ viewport: { width: 1024, height: 768 } });

  test("the area cards go two by two", async ({ page }) => {
    await openBoard(page);
    const [a, b, c, d] = await cardTops(page);
    expect(a).toBe(b);
    expect(c).toBe(d);
    expect(c!).toBeGreaterThan(a!);
    expect(await scrollsSideways(page)).toBe(false);
  });
});

test.describe("at phone width", () => {
  test.use({ viewport: { width: 375, height: 812 }, isMobile: true, hasTouch: true });

  test("the board stacks without scrolling sideways", async ({ page }) => {
    await openBoard(page);
    // One area card under another, each with its key figures inside it.
    for (const area of AREAS) await expect(keyFigures(page, area).first()).toBeVisible();
    const cards = await overviewLayout(page);
    const tops = cards.map((c) => c.y);
    expect([...tops].sort((x, y) => x - y)).toEqual(tops);
    expect(new Set(tops).size).toBe(4);
    expect(cards.map((c) => c.inside)).toEqual([true, true, true, true]);
    expect(await scrollsSideways(page)).toBe(false);
    await openEverything(page);
    expect(await scrollsSideways(page)).toBe(false);
    // The sources stack: the second column sits below the first.
    const ob2 = detail(page, "fnd-ob2");
    await showArea(page, "obligations");
    const first = await ob2.getByTestId("xv-column-instalments").boundingBox();
    const second = await ob2.getByTestId("xv-column-declaration").boundingBox();
    expect(second!.y).toBeGreaterThanOrEqual(first!.y + first!.height - 1);
  });
});

test("each turnover check of amounts is blocks a period, built from its values when the engine gave no blocks", async ({
  page,
}) => {
  // One turnover check of each outcome; the screen shows what the engine decided and measures
  // nothing itself.
  const turnover = (
    id: string,
    rule_id: string,
    outcome: XvItem["finding"]["outcome"],
    tolerance: string | null,
    a: number | string,
    b: number | string,
  ) =>
    xvItem(
      xvFinding({
        id,
        rule_id,
        title: `${rule_id} comparison`,
        area: "turnover",
        outcome,
        severity: "moderate",
        blocking: false,
        explanation: outcome === "incomplete" ? "GST outward supplies cover 7 of 12 months." : "",
        scope: "FY 2025-26",
        tolerance,
        sides: [
          xvSide("Audited financial statements", a, [{ document_id: "doc-bs", page: 4 }]),
          xvSide("GST outward supplies", b, []),
        ],
      }),
    );
  const api = new MockApi();
  api.boards.set(
    KESTREL,
    boardWith((items) => [
      ...items.filter((i) => i.finding.area !== "turnover"),
      turnover("t-fail", "TO-01", "fail", "1%", 118_000_000, 68_600_000),
      turnover("t-pass", "TO-02", "pass", "1%", 117_600_000, 117_000_000),
      turnover("t-incomplete", "TO-03", "incomplete", "1%", 118_000_000, 68_250_000),
      turnover("t-exact", "TO-05", "pass", null, "FY 2025-26", "FY 2025-26"),
      turnover("t-na", "TO-04", "not_applicable", null, "", ""),
    ]),
  );
  await openBoard(page, api);
  await showArea(page, "turnover");
  const area = section(page, "turnover");
  // A table or blocks per check that stated a figure, in the engine's order; one with nothing
  // stated (the check that did not apply) is left out.
  expect(await rules(area.getByTestId("xv-compare-table"))).toEqual([
    "TO-01",
    "TO-03",
    "TO-02",
    "TO-05",
  ]);
  // Amounts are blocks, built from the values the check recorded; text (two year labels) a table.
  const blocks = area.getByTestId("xv-compare-block");
  expect(await rules(blocks)).toEqual(["TO-01", "TO-03", "TO-02"]);
  expect(await outcomes(blocks)).toEqual(["fail", "incomplete", "pass"]);
  const block = (rule: string) =>
    area.locator(`[data-testid="xv-compare-block"][data-rule="${rule}"]`);
  await expect(block("TO-01").getByTestId("xv-column-value")).toHaveText([
    "INR 11.80 cr",
    "INR 6.86 cr",
  ]);
  await expect(block("TO-01").getByTestId("xv-compare-result")).toContainText("Differs");
  await expect(block("TO-02").getByTestId("xv-compare-result")).toHaveText("Agrees");
  await expect(block("TO-03").getByTestId("xv-compare-result")).toHaveText("Not compared");
  await expect(
    area
      .locator('[data-testid="xv-compare-row"][data-rule="TO-05"]')
      .getByTestId("xv-compare-result"),
  ).toHaveText("Agrees");

  // The discrepancy's decision is in its block; a check that could not be compared says why, with
  // nothing to decide.
  await expect(block("TO-01").getByTestId("xv-adjudication")).toBeVisible();
  await expect(block("TO-03")).toContainText("GST outward supplies cover 7 of 12 months.");
  await expect(block("TO-03").getByTestId("xv-adjudication")).toHaveCount(0);
});

test("one area at a time: its card selects it, and a key figure switches to its area", async ({
  page,
}) => {
  await openBoard(page);
  // No tab strip: the area cards choose the section; the top discrepancy's area first.
  await expect(page.getByTestId("xv-area-tabs")).toHaveCount(0);
  await expect(areaCard(page, "identity")).toHaveAttribute("data-active", "true");
  await expect(section(page, "identity")).toBeVisible();
  await expect(section(page, "turnover")).toBeHidden();
  await areaCard(page, "turnover").getByTestId("xv-area-open-section").click();
  await expect(section(page, "turnover")).toBeVisible();
  await expect(section(page, "identity")).toBeHidden();
  await expect(areaCard(page, "turnover")).toHaveAttribute("data-active", "true");
  await expect(areaCard(page, "identity")).toHaveAttribute("data-active", "false");
  // A key figure in another area switches to it before opening its finding.
  await keyFigures(page, "identity").first().click();
  await expect(areaCard(page, "identity")).toHaveAttribute("data-active", "true");
  await expect(section(page, "identity")).toBeVisible();
});

test("nothing on the board names a rule, a run or an owner; a reference only on its own line", async ({
  page,
}) => {
  await openBoard(page);
  for (const area of AREAS) {
    await showArea(page, area);
    // The visible text, leaving out closed disclosures and a discrepancy's reference line: the one
    // place a reference is shown, because the draft memo quotes it.
    const text = await page.getByTestId("xv-board").evaluate((board) => {
      const clone = board.cloneNode(true) as HTMLElement;
      clone
        .querySelectorAll(
          'details:not([open]) > :not(summary), [hidden], [data-testid="xv-reference"]',
        )
        .forEach((e) => e.remove());
      return clone.innerText;
    });
    expect(text, `rule codes in ${area}`).not.toMatch(/\b[A-Z]{2,3}-\d{2}\b(?!-)/);
    expect(text, `references in ${area}`).not.toMatch(/\bX[VR]-\d{6}/);
    expect(text, `placeholders in ${area}`).not.toMatch(/not yet assigned/i);
    expect(text, `ISO dates in ${area}`).not.toMatch(/\b\d{4}-\d{2}-\d{2}\b/);
    expect(text, `the old verb in ${area}`).not.toMatch(/adjudicat/i);
  }
});
