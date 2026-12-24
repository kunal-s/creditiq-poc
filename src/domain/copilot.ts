import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, copilotAvailable } from "@/api/client";
import type {
  CopilotAsk,
  CopilotPastTurn,
  CopilotReply,
  CopilotSource,
  CopilotSourceItem,
} from "@/api/copilot";
import { t, tOr } from "@/config/terminology";

// The Copilot's data: the user's chats on a case and one question at a time. The case assistant keeps every chat
// (who asked, the question, the answer); the screen holds only the conversation it is showing.

export const copilotKeys = {
  chats: (caseId: string) => ["cases", caseId, "copilot", "chats"] as const,
  chat: (caseId: string, chatId: string) => ["cases", caseId, "copilot", "chat", chatId] as const,
};

export function useCopilotChats(caseId: string, enabled: boolean) {
  return useQuery({
    queryKey: copilotKeys.chats(caseId),
    queryFn: () => api.copilotChats(caseId),
    enabled: enabled && copilotAvailable,
  });
}

export function useCopilotPastChat(caseId: string, chatId: string | null) {
  return useQuery({
    queryKey: copilotKeys.chat(caseId, chatId ?? ""),
    queryFn: () => api.copilotChat(chatId ?? ""),
    enabled: chatId !== null && copilotAvailable,
  });
}

/** Ask one question; once answered, the list of previous chats is read again. */
export function useCopilotAsk(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: CopilotAsk) => api.copilotAsk(body),
    onSettled: () => void qc.invalidateQueries({ queryKey: copilotKeys.chats(caseId) }),
  });
}

/** Why a question was not answered, in the service's own words where it gave them. */
export function askFailure(error: unknown): { message: string; code: string | null } {
  if (error instanceof ApiError) {
    const detail = error.detail as { error?: unknown; message?: unknown } | null;
    const code = typeof detail?.error === "string" ? detail.error : null;
    const message = typeof detail?.message === "string" && detail.message ? detail.message : null;
    if (error.status === 401) return { message: t("copilot.error.signedOut"), code };
    return { message: message ?? t("copilot.error.failed"), code };
  }
  return { message: t("copilot.error.unreachable"), code: null };
}

/** A document an answer rests on, once, with every page of it the answer cites. */
export type SourceDocument = {
  document: string;
  documentId: string | null;
  label: string | null;
  period: string | null;
  pages: number[];
};

/** The documents behind an answer, in the order it cites them; pages ascending, each once. */
export function sourceDocuments(sources: CopilotSource[] | null | undefined): SourceDocument[] {
  const byDoc = new Map<string, SourceDocument>();
  const items: CopilotSourceItem[] = (sources ?? []).flatMap((s) => s.items ?? []);
  for (const item of items) {
    const seen = byDoc.get(item.document);
    const doc = seen ?? {
      document: item.document,
      documentId: item.document_id ?? null,
      label: item.label || null,
      period: item.period || null,
      pages: [],
    };
    if (typeof item.page === "number" && !doc.pages.includes(item.page)) doc.pages.push(item.page);
    if (!seen) byDoc.set(item.document, doc);
  }
  return [...byDoc.values()].map((d) => ({ ...d, pages: [...d.pages].sort((a, b) => a - b) }));
}

/** What the answer read, in the bank's words ("Financial statements, Ratios"). */
export function toolsRead(tools: string[] | null | undefined): string {
  return (tools ?? [])
    .map((name) => tOr(`copilot.tools.${name}`, name.replace(/_/g, " ")))
    .join(", ");
}

/** A previous chat's turn in the shape of a live answer, so both show the same way; null for a failed turn. */
export function pastReply(turn: CopilotPastTurn, caseId: string): CopilotReply | null {
  if (turn.error || typeof turn.answer !== "string") return null;
  return {
    chat_id: "",
    message_id: turn.message_id,
    case: { id: caseId, product: null, label: "" },
    answer: turn.answer,
    explanation: turn.explanation ?? "",
    cannot_answer: Boolean(turn.cannot_answer),
    sources: turn.sources ?? [],
    confidence: turn.confidence ?? "low",
    notes: turn.notes ?? [],
    warning: turn.warning ?? null,
    tools_used: turn.tools_used ?? [],
    rounds: turn.rounds ?? 0,
  };
}
