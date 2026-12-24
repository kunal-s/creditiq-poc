// The case assistant behind the Copilot, answered in the browser with page.route (no service and no model run).
// POST /chat takes its replies, in order, from what a test queues; GET /chat/history lists the chats it was given.
// Every call is kept, with its body and token, for the test to check what the screen sent.
import type { Page, Route } from "@playwright/test";
import type {
  CopilotChat,
  CopilotChatSummary,
  CopilotPastTurn,
  CopilotReply,
} from "../../src/api/copilot";
import { KESTREL } from "../fixtures/data";

// The address the browser tests give the screens for the assistant (playwright.config.ts).
export const COPILOT_URL = "http://localhost:8202";

const CORS = {
  "access-control-allow-origin": "*",
  "access-control-allow-headers": "authorization,content-type",
  "access-control-allow-methods": "GET,POST",
};

type Queued = { status?: number; json: unknown; delayMs?: number };

export type CopilotCall = {
  method: string;
  path: string;
  body: Record<string, unknown> | null;
  auth: string | null;
};

export class MockCopilot {
  calls: CopilotCall[] = [];
  chats: CopilotChatSummary[] = [];
  pastChats = new Map<string, CopilotChat>();
  private queue: Queued[] = [];

  /** The next replies to POST /chat, in order: an answer, or a refusal with its status. */
  answer(...replies: Queued[]) {
    this.queue.push(...replies);
  }

  /** The bodies of the questions the screen sent. */
  get asked(): Record<string, unknown>[] {
    return this.calls
      .filter((c) => c.method === "POST" && c.path === "/chat")
      .map((c) => c.body ?? {});
  }

  async install(page: Page) {
    await page.route(`${COPILOT_URL}/**`, (route) => this.handle(route));
  }

  private async handle(route: Route) {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: CORS });
    let body: Record<string, unknown> | null = null;
    try {
      body = req.postDataJSON() as Record<string, unknown> | null;
    } catch {
      body = null;
    }
    this.calls.push({
      method: req.method(),
      path: url.pathname,
      body,
      auth: req.headers()["authorization"] ?? null,
    });
    const reply = (status: number, json: unknown) =>
      route.fulfill({
        status,
        headers: CORS,
        contentType: "application/json",
        body: JSON.stringify(json),
      });
    if (req.method() === "POST" && url.pathname === "/chat") {
      const next = this.queue.shift();
      if (!next) return reply(503, { error: "model_unavailable", message: "No reply was queued." });
      if (next.delayMs) await new Promise((done) => setTimeout(done, next.delayMs));
      return reply(next.status ?? 200, next.json);
    }
    if (req.method() === "GET" && url.pathname === "/chat/history") {
      return reply(200, { case_id: url.searchParams.get("case_id"), chats: this.chats });
    }
    const one = url.pathname.match(/^\/chat\/history\/([^/]+)$/);
    if (req.method() === "GET" && one) {
      const chat = this.pastChats.get(decodeURIComponent(one[1] ?? ""));
      return chat
        ? reply(200, chat)
        : reply(404, { error: "chat_not_found", message: "This chat was not found." });
    }
    return reply(404, {
      error: "not_found",
      message: `no mock for ${req.method()} ${url.pathname}`,
    });
  }
}

/** A reply as the case assistant builds it (services/assistant/assistant/reply.py), on the fixture case. */
export function copilotReply(over: Partial<CopilotReply> = {}): CopilotReply {
  return {
    chat_id: "c_1",
    message_id: "m_1",
    case: { id: KESTREL, product: "BBG", label: `Asking about ${KESTREL}` },
    answer:
      "Revenue was ₹45,00,00,000 (45.00 cr) in FY2025 and ₹47,00,00,000 (47.00 cr) in FY2026.",
    explanation: "Revenue from operations, read from the audited statements of both years.",
    cannot_answer: false,
    sources: [
      {
        ref: "R1",
        tool: "get_financial_lines",
        items: [
          {
            document: "D2",
            page: 4,
            document_id: "doc-bs",
            label: "Audited financial statements",
            period: "FY2026",
          },
          {
            document: "D5",
            page: 7,
            document_id: "doc-bank",
            label: "Bank statement",
            period: "Apr 2025 – Mar 2026",
          },
        ],
      },
    ],
    confidence: "high",
    notes: [],
    warning: null,
    tools_used: ["get_financial_lines"],
    rounds: 2,
    ...over,
  };
}

/** A turn of a previous chat as GET /chat/history/{id} gives it. */
export function pastTurn(over: Partial<CopilotPastTurn> = {}): CopilotPastTurn {
  const r = copilotReply();
  return {
    message_id: "m_9",
    asked_at: "2026-12-22T09:30:00+00:00",
    question: "What was the revenue in each year?",
    answer: r.answer,
    explanation: r.explanation,
    sources: r.sources,
    confidence: r.confidence,
    notes: [],
    warning: null,
    cannot_answer: false,
    tools_used: r.tools_used,
    rounds: r.rounds,
    ...over,
  };
}
