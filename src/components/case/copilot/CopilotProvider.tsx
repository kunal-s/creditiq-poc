import { useCallback, useMemo, useRef, useState, type ReactNode } from "react";
import { MessageSquareText } from "lucide-react";
import { copilotAvailable } from "@/api/client";
import { t } from "@/config/terminology";
import { askFailure, useCopilotAsk } from "@/domain/copilot";
import { cn } from "@/lib/utils";
import {
  CopilotContext,
  useCopilotState,
  type CopilotState,
  type CopilotTurn,
  type CopilotView,
} from "./copilotState";

// The Copilot on an open case: a button in the case header opens a panel at the right of the screen, where the
// analyst asks about this case in plain words and reads checked answers. This provider holds what the panel shows
// (whether it is open, the conversation on screen, the question being typed), so closing and reopening the panel
// keeps them; the case assistant keeps the chats themselves. It is keyed by case: another case starts afresh.
// Without the assistant's address (VITE_ASSISTANT_URL) nothing is offered.
// Test ids: copilot-launcher (here); the panel's are listed in CopilotPanel.tsx.

// Refusals that mean the chat cannot be continued, so the next question starts a new one.
const LOST_CHAT = new Set(["chat_not_found", "chat_other_case"]);

export function CopilotProvider({
  caseId,
  product,
  children,
}: {
  caseId: string;
  product: string | null | undefined;
  children: ReactNode;
}) {
  if (!copilotAvailable) return <>{children}</>;
  return (
    <Conversation caseId={caseId} product={product ?? null}>
      {children}
    </Conversation>
  );
}

function Conversation({
  caseId,
  product,
  children,
}: {
  caseId: string;
  product: string | null;
  children: ReactNode;
}) {
  const { mutateAsync } = useCopilotAsk(caseId);
  const [open, setOpen] = useState(false);
  const [view, setView] = useState<CopilotView>("ask");
  const [turns, setTurns] = useState<CopilotTurn[]>([]);
  const [draft, setDraft] = useState("");
  const [pastChatId, setPastChatId] = useState<string | null>(null);
  const launcherRef = useRef<HTMLButtonElement>(null);
  // The chat the next question continues: the assistant's id from the last answer, none before the first.
  const chatId = useRef<string | null>(null);
  const nextId = useRef(1);
  const asking = turns.some((turn) => turn.state === "asking");

  const run = useCallback(
    async (id: number, question: string) => {
      const settle = (next: CopilotTurn) =>
        setTurns((all) => all.map((turn) => (turn.id === id ? next : turn)));
      try {
        const reply = await mutateAsync({ case_id: caseId, question, chat_id: chatId.current });
        chatId.current = reply.chat_id;
        settle({ id, question, state: "answered", reply });
      } catch (error) {
        const failure = askFailure(error);
        if (failure.code && LOST_CHAT.has(failure.code)) chatId.current = null;
        settle({ id, question, state: "failed", ...failure });
      }
    },
    [caseId, mutateAsync],
  );

  const ask = useCallback(
    (text: string) => {
      const question = text.trim();
      if (!question || asking) return;
      const id = nextId.current++;
      setTurns((all) => [...all, { id, question, state: "asking" }]);
      setDraft("");
      void run(id, question);
    },
    [asking, run],
  );

  const retry = useCallback(
    (turnId: number) => {
      const turn = turns.find((x) => x.id === turnId);
      if (!turn || turn.state !== "failed" || asking) return;
      setTurns((all) =>
        all.map((x) =>
          x.id === turnId ? { id: turnId, question: x.question, state: "asking" } : x,
        ),
      );
      void run(turnId, turn.question);
    },
    [asking, run, turns],
  );

  const newChat = useCallback(() => {
    if (asking) return;
    chatId.current = null;
    setTurns([]);
    setDraft("");
  }, [asking]);

  const value = useMemo<CopilotState>(
    () => ({
      caseId,
      product,
      open,
      setOpen,
      view,
      setView,
      turns,
      asking,
      draft,
      setDraft,
      ask,
      retry,
      newChat,
      pastChatId,
      setPastChatId,
      launcherRef,
    }),
    [caseId, product, open, view, turns, asking, draft, ask, retry, newChat, pastChatId],
  );
  return <CopilotContext.Provider value={value}>{children}</CopilotContext.Provider>;
}

/** The case header's button that opens and closes the Copilot. */
export function CopilotLauncher() {
  const c = useCopilotState();
  if (!c) return null;
  return (
    <button
      ref={c.launcherRef}
      type="button"
      onClick={() => c.setOpen(!c.open)}
      aria-expanded={c.open}
      aria-controls="copilot-panel"
      aria-label={t("copilot.launcher")}
      title={t("copilot.launcherTitle")}
      data-testid="copilot-launcher"
      className={cn(
        "inline-flex h-7 items-center gap-1.5 rounded border px-2 text-[12px] font-medium focus-visible:outline-2 focus-visible:outline-ring",
        c.open
          ? "border-primary bg-primary text-primary-foreground hover:bg-primary/90"
          : "border-primary/35 bg-surface text-primary hover:bg-accent",
      )}
    >
      <MessageSquareText className="size-3.5" aria-hidden />
      <span className="hidden sm:inline">{t("copilot.launcher")}</span>
    </button>
  );
}
