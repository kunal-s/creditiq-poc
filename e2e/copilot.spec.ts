// The Copilot on an open case: the button in the case header, the panel beside the case, answers with their
// confidence and sources, follow-ups and new chats, refusals, and the previous chats (read only). The case
// assistant is answered in the browser (e2e/support/copilot.ts): no service and no model run.
import { expect, test, type Page } from "@playwright/test";
import { KESTREL } from "./fixtures/data";
import { MockApi, signedIn } from "./support/api";
import { copilotReply, MockCopilot, pastTurn } from "./support/copilot";

async function openCopilot(page: Page, copilot: MockCopilot) {
  await copilot.install(page);
  await signedIn(page, new MockApi());
  await page.goto(`/appraisals/${KESTREL}`);
  await page.getByTestId("case-header").getByTestId("copilot-launcher").click();
  await expect(page.getByTestId("copilot-panel")).toBeVisible();
}

async function ask(page: Page, question: string) {
  await page.getByTestId("copilot-input").fill(question);
  await page.getByTestId("copilot-input").press("Enter");
}

const lastTurn = (page: Page) => page.getByTestId("copilot-turn").last();

test("the Copilot opens from the case header, names the case, and closes with Escape", async ({
  page,
}) => {
  const copilot = new MockCopilot();
  await openCopilot(page, copilot);
  const launcher = page.getByTestId("copilot-launcher");
  await expect(launcher).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByTestId("copilot-asking-about")).toContainText(`Asking about ${KESTREL}`);
  await expect(page.getByTestId("copilot-welcome")).toBeVisible();
  await expect(page.getByTestId("copilot-suggestion")).toHaveCount(5);
  await expect(page.getByTestId("copilot-input")).toBeFocused();

  await page.getByTestId("copilot-suggestion").first().click();
  await expect(page.getByTestId("copilot-input")).toHaveValue(
    "What was revenue from operations in each year?",
  );
  expect(copilot.asked).toHaveLength(0); // a suggestion is only put in the box

  await page.keyboard.press("Escape");
  await expect(page.getByTestId("copilot-panel")).toBeHidden();
  await expect(launcher).toBeFocused();
  await expect(launcher).toHaveAttribute("aria-expanded", "false");
});

test("a question is answered with its confidence, sources and how it was worked out", async ({
  page,
}) => {
  const copilot = new MockCopilot();
  copilot.answer({ json: copilotReply() });
  await openCopilot(page, copilot);
  await ask(page, "What was the revenue in each year?");

  const answer = lastTurn(page).getByTestId("copilot-answer");
  await expect(answer).toHaveAttribute("data-confidence", "high");
  await expect(lastTurn(page).getByTestId("copilot-question")).toHaveText(
    "What was the revenue in each year?",
  );
  await expect(answer.getByTestId("copilot-answer-text")).toContainText("₹45,00,00,000 (45.00 cr)");
  await expect(answer.getByTestId("copilot-confidence")).toHaveText("High confidence");
  await expect(answer.getByTestId("copilot-cannot")).toHaveCount(0);
  await expect(answer.getByTestId("copilot-source")).toHaveText([
    "Audited financial statements",
    "Bank statement",
  ]);
  await expect(answer.getByTestId("copilot-source-page")).toHaveText(["p. 4", "p. 7"]);

  await answer.getByTestId("copilot-worked-out").locator("summary").click();
  await expect(answer.getByTestId("copilot-worked-out")).toContainText(
    "Revenue from operations, read from the audited statements of both years.",
  );
  await expect(answer.getByTestId("copilot-worked-out")).toContainText(
    "Read: Financial statements · 2 steps",
  );

  expect(copilot.asked).toEqual([
    { case_id: KESTREL, question: "What was the revenue in each year?", chat_id: null },
  ]);
  const call = copilot.calls.find((c) => c.method === "POST");
  expect(call?.auth).toMatch(/^Bearer \S+/);
  await expect(page.getByTestId("copilot-input")).toHaveValue("");
});

test("a source opens the document at its page", async ({ page }) => {
  const copilot = new MockCopilot();
  copilot.answer({ json: copilotReply() });
  await openCopilot(page, copilot);
  await ask(page, "What was the revenue in each year?");
  await lastTurn(page).locator('[data-testid="copilot-source-page"][data-page="7"]').click();
  const viewer = page.getByTestId("evidence-viewer");
  await expect(viewer).toBeVisible();
  await expect(viewer.getByTestId("viewer-page")).toContainText("7");

  // Escape closes the viewer first and leaves the Copilot open; the next Escape closes the Copilot.
  await page.keyboard.press("Escape");
  await expect(viewer).toBeHidden();
  await expect(page.getByTestId("copilot-panel")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("copilot-panel")).toBeHidden();
});

test("a follow-up continues the chat, and New chat starts another", async ({ page }) => {
  const copilot = new MockCopilot();
  copilot.answer(
    { json: copilotReply({ chat_id: "c_7" }) },
    { json: copilotReply({ chat_id: "c_7", message_id: "m_2", answer: "FY2026 was higher." }) },
    { json: copilotReply({ chat_id: "c_8", message_id: "m_3" }) },
  );
  await openCopilot(page, copilot);
  await ask(page, "What was the revenue in each year?");
  await expect(lastTurn(page)).toHaveAttribute("data-state", "answered");
  await ask(page, "Which year was higher?");
  await expect(lastTurn(page).getByTestId("copilot-answer-text")).toHaveText("FY2026 was higher.");
  await expect(page.getByTestId("copilot-turn")).toHaveCount(2);

  await page.getByTestId("copilot-new-chat").click();
  await expect(page.getByTestId("copilot-welcome")).toBeVisible();
  await ask(page, "Were any cheques returned?");
  await expect(lastTurn(page)).toHaveAttribute("data-state", "answered");
  expect(copilot.asked.map((b) => b["chat_id"])).toEqual([null, "c_7", null]);
});

test("a chat the assistant no longer keeps starts afresh on the next try", async ({ page }) => {
  const copilot = new MockCopilot();
  copilot.answer(
    { json: copilotReply({ chat_id: "c_5" }) },
    { status: 404, json: { error: "chat_not_found", message: "That chat was not found." } },
    { json: copilotReply({ chat_id: "c_6", message_id: "m_2" }) },
  );
  await openCopilot(page, copilot);
  await ask(page, "What was the revenue in each year?");
  await expect(lastTurn(page)).toHaveAttribute("data-state", "answered");
  await ask(page, "Which year was higher?");
  const failed = lastTurn(page).getByTestId("copilot-failed");
  await expect(failed).toHaveAttribute("data-code", "chat_not_found");
  await failed.getByTestId("copilot-retry").click();
  await expect(lastTurn(page)).toHaveAttribute("data-state", "answered");
  expect(copilot.asked.map((b) => b["chat_id"])).toEqual([null, "c_5", null]);
});

test("the tabs answer to the arrow keys, and the panel reopens on the tab last used", async ({
  page,
}) => {
  const copilot = new MockCopilot();
  await openCopilot(page, copilot);
  await page.getByTestId("copilot-tab-ask").focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByTestId("copilot-tab-previous")).toHaveAttribute("aria-selected", "true");
  await expect(page.getByTestId("copilot-previous")).toBeVisible();
  await expect(page.getByTestId("copilot-input")).toHaveCount(0);
  await expect(page.getByRole("tabpanel")).toHaveCount(1); // the view not chosen is not shown

  await page.getByTestId("copilot-close").click();
  await page.getByTestId("copilot-launcher").click();
  await expect(page.getByTestId("copilot-tab-previous")).toBeFocused();
});

test("closing and reopening the panel keeps the conversation", async ({ page }) => {
  const copilot = new MockCopilot();
  copilot.answer({ json: copilotReply() });
  await openCopilot(page, copilot);
  await ask(page, "What was the revenue in each year?");
  await expect(lastTurn(page)).toHaveAttribute("data-state", "answered");
  await page.getByTestId("copilot-input").fill("A question not yet sent");
  await page.getByTestId("copilot-close").click();
  await expect(page.getByTestId("copilot-panel")).toBeHidden();
  await page.getByTestId("copilot-launcher").click();
  await expect(page.getByTestId("copilot-turn")).toHaveCount(1);
  await expect(page.getByTestId("copilot-input")).toHaveValue("A question not yet sent");
});

test("medium, low and cannot-be-given answers each say so", async ({ page }) => {
  const copilot = new MockCopilot();
  copilot.answer(
    {
      json: copilotReply({
        confidence: "medium",
        notes: ["Some figures were missing: current_assets: no value."],
      }),
    },
    {
      json: copilotReply({
        confidence: "low",
        warning:
          "Some figures in this answer could not be matched to the case data. Check them against the documents.",
      }),
    },
    {
      json: copilotReply({
        cannot_answer: true,
        answer: "The DSCR cannot be given: the case has no repayment schedule.",
        sources: [],
      }),
    },
  );
  await openCopilot(page, copilot);

  await ask(page, "What is the current ratio?");
  const medium = lastTurn(page).getByTestId("copilot-answer");
  await expect(medium.getByTestId("copilot-confidence")).toHaveText("Medium confidence");
  await expect(medium.getByTestId("copilot-notes")).toContainText("Some figures were missing");

  await ask(page, "What is the cash share of credits?");
  const low = lastTurn(page).getByTestId("copilot-answer");
  await expect(low.getByTestId("copilot-confidence")).toHaveText("Low confidence");
  await expect(low.getByTestId("copilot-warning")).toContainText("could not be matched");

  await ask(page, "What is the DSCR?");
  const cannot = lastTurn(page).getByTestId("copilot-answer");
  await expect(cannot).toHaveAttribute("data-cannot", "true");
  await expect(cannot.getByTestId("copilot-cannot")).toHaveText("Cannot be given");
  await expect(cannot.getByTestId("copilot-confidence")).toHaveCount(0); // nothing to be sure of
  await expect(cannot.getByTestId("copilot-sources")).toHaveCount(0);
});

test("a refused question shows the service's words and can be asked again", async ({ page }) => {
  const copilot = new MockCopilot();
  copilot.answer(
    {
      status: 429,
      json: {
        error: "too_many_questions",
        message: "Too many questions in a short time. Please wait a minute and ask again.",
      },
    },
    { json: copilotReply() },
  );
  await openCopilot(page, copilot);
  await ask(page, "What was the revenue in each year?");
  const failed = lastTurn(page).getByTestId("copilot-failed");
  await expect(failed).toContainText("Too many questions in a short time.");
  await expect(failed).toHaveAttribute("data-code", "too_many_questions");
  await failed.getByTestId("copilot-retry").click();
  await expect(lastTurn(page)).toHaveAttribute("data-state", "answered");
  await expect(page.getByTestId("copilot-turn")).toHaveCount(1);
  expect(copilot.asked.map((b) => b["question"])).toEqual([
    "What was the revenue in each year?",
    "What was the revenue in each year?",
  ]);
});

test("one question at a time: Send waits for the answer", async ({ page }) => {
  const copilot = new MockCopilot();
  copilot.answer({ json: copilotReply(), delayMs: 1200 });
  await openCopilot(page, copilot);
  await ask(page, "What was the revenue in each year?");
  await expect(lastTurn(page).getByTestId("copilot-thinking")).toHaveText("Reading the case…");
  await page.getByTestId("copilot-input").fill("Another question");
  await expect(page.getByTestId("copilot-send")).toBeDisabled();
  await expect(page.getByTestId("copilot-new-chat")).toBeDisabled();
  await expect(lastTurn(page)).toHaveAttribute("data-state", "answered");
  await expect(page.getByTestId("copilot-send")).toBeEnabled();
  expect(copilot.asked).toHaveLength(1);
});

test("previous chats are listed newest first and open to read only", async ({ page }) => {
  const copilot = new MockCopilot();
  copilot.chats = [
    {
      chat_id: "c_9",
      started_at: "2026-12-22T09:30:00+00:00",
      last_at: "2026-12-22T09:31:00+00:00",
      turns: 2,
      first_question: "What was the revenue in each year?",
    },
    {
      chat_id: "c_3",
      started_at: "2026-12-20T11:00:00+00:00",
      last_at: "2026-12-20T11:00:30+00:00",
      turns: 1,
      first_question: "Were any cheques returned?",
    },
  ];
  copilot.pastChats.set("c_9", {
    chat_id: "c_9",
    case_id: KESTREL,
    started_at: "2026-12-22T09:30:00+00:00",
    turns: [
      pastTurn(),
      {
        message_id: "m_10",
        asked_at: "2026-12-22T09:31:00+00:00",
        question: "And the year before?",
        error: "model_unavailable",
        message: "I could not complete an answer just now. Please try again.",
      },
    ],
  });
  await openCopilot(page, copilot);
  await page.getByTestId("copilot-tab-previous").click();
  await expect(page.getByTestId("copilot-tab-previous")).toHaveAttribute("aria-selected", "true");
  const chats = page.getByTestId("copilot-chat");
  await expect(chats).toHaveCount(2);
  await expect(chats.first()).toContainText("What was the revenue in each year?");
  await expect(chats.first()).toContainText("2 questions");
  await expect(chats.last()).toContainText("1 question");

  await chats.first().click();
  const past = page.getByTestId("copilot-past-chat");
  await expect(past).toContainText("Read only");
  await expect(past.getByTestId("copilot-past-turn")).toHaveCount(2);
  await expect(past.getByTestId("copilot-confidence")).toHaveText("High confidence");
  await expect(past.getByTestId("copilot-past-failed")).toHaveText(
    "I could not complete an answer just now. Please try again.",
  );
  await expect(page.getByTestId("copilot-input")).toHaveCount(0); // nothing to ask here

  await page.getByTestId("copilot-back").click();
  await expect(page.getByTestId("copilot-chat")).toHaveCount(2);
  // The list is read when the tab opens (and again on the way back); one chat is read by its id.
  const reads = copilot.calls.filter((c) => c.method === "GET").map((c) => c.path);
  expect(reads[0]).toBe("/chat/history");
  expect(reads).toContain("/chat/history/c_9");
});

test("with no previous chats the tab says how chats get there", async ({ page }) => {
  const copilot = new MockCopilot();
  await openCopilot(page, copilot);
  await page.getByTestId("copilot-tab-previous").click();
  await expect(page.getByTestId("copilot-previous")).toContainText(
    "No previous chats on this case",
  );
});

test("on a phone the panel takes the whole screen", async ({ page }) => {
  await page.setViewportSize({ width: 400, height: 860 });
  const copilot = new MockCopilot();
  await openCopilot(page, copilot);
  const box = await page.getByTestId("copilot-panel").boundingBox();
  expect(box?.x).toBe(0);
  expect(box?.y).toBe(0);
  expect(box?.width ?? 0).toBeGreaterThanOrEqual(384); // the window, less any scrollbar
  await page.getByTestId("copilot-close").click();
  await expect(page.getByTestId("copilot-panel")).toBeHidden();
});
