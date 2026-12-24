import { createContext, useContext, type RefObject } from "react";
import type { CopilotReply } from "@/api/copilot";

// What the Copilot panel shows for the open case, shared by the header's button and the panel
// (CopilotProvider.tsx holds it).

export type CopilotTurn = { id: number; question: string } & (
  | { state: "asking" }
  | { state: "answered"; reply: CopilotReply }
  | { state: "failed"; message: string; code: string | null }
);

export type CopilotView = "ask" | "previous";

export type CopilotState = {
  caseId: string;
  product: string | null;
  open: boolean;
  setOpen: (open: boolean) => void;
  view: CopilotView;
  setView: (view: CopilotView) => void;
  turns: CopilotTurn[];
  asking: boolean;
  draft: string;
  setDraft: (draft: string) => void;
  ask: (question: string) => void;
  retry: (turnId: number) => void;
  newChat: () => void;
  pastChatId: string | null;
  setPastChatId: (chatId: string | null) => void;
  launcherRef: RefObject<HTMLButtonElement | null>;
};

export const CopilotContext = createContext<CopilotState | null>(null);

/** The Copilot's state for the open case, or null where it is not offered. */
export function useCopilotState(): CopilotState | null {
  return useContext(CopilotContext);
}
