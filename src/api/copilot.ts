// The case assistant's API, behind the Copilot panel (services/assistant: `assistant/reply.py` builds a reply,
// `assistant/api.py` serves /chat and /chat/history). The service has no generated contract like the engine's, so
// these types mirror its replies; its tests (tests/test_api.py) pin the same fields.

/** How far the answer's figures were traced to the case data: every one (high), with gaps (medium), or not. */
export type CopilotConfidence = "high" | "medium" | "low";

/** One document an answer rests on: its D-number on the case, and the engine's id to open it. */
export type CopilotSourceItem = {
  document: string;
  page: number | null;
  /** Missing on answers given before the service named its sources. */
  document_id?: string;
  label?: string;
  period?: string;
};

/** A tool result the answer cites (R1, R2 …) and the documents in it. */
export type CopilotSource = { ref: string; tool: string | null; items: CopilotSourceItem[] };

export type CopilotReply = {
  chat_id: string;
  message_id: string;
  case: { id: string; product: string | null; label: string };
  answer: string;
  explanation: string;
  cannot_answer: boolean;
  sources: CopilotSource[];
  confidence: CopilotConfidence;
  notes: string[];
  warning: string | null;
  tools_used: string[];
  rounds: number;
};

export type CopilotAsk = { case_id: string; question: string; chat_id?: string | null };

export type CopilotChatSummary = {
  chat_id: string;
  started_at: string;
  last_at: string;
  /** Questions answered in the chat (a failed one is not counted). */
  turns: number;
  first_question: string | null;
};

export type CopilotChats = { case_id: string; chats: CopilotChatSummary[] };

/** A turn of a previous chat: its answer, or the error it ended with. */
export type CopilotPastTurn = {
  message_id: string;
  asked_at: string;
  question: string;
  answer?: string | null;
  explanation?: string | null;
  sources?: CopilotSource[] | null;
  confidence?: CopilotConfidence | null;
  notes?: string[] | null;
  warning?: string | null;
  cannot_answer?: boolean | null;
  tools_used?: string[] | null;
  rounds?: number | null;
  error?: string;
  message?: string | null;
};

export type CopilotChat = {
  chat_id: string;
  case_id: string;
  started_at: string;
  turns: CopilotPastTurn[];
};
