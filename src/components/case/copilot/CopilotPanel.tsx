import { useEffect, useRef, type RefObject } from "react";
import {
  AlertCircle,
  Loader2,
  MessageSquareText,
  Plus,
  RotateCcw,
  SendHorizontal,
  X,
} from "lucide-react";
import { ProductChip } from "@/components/cases/ProductChip";
import { useDocViewerShown } from "@/components/docviewer/DocViewer";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { t } from "@/config/terminology";
import { CopilotAnswer, Question } from "./CopilotAnswer";
import { CopilotHistory } from "./CopilotHistory";
import {
  useCopilotState,
  type CopilotState,
  type CopilotTurn,
  type CopilotView,
} from "./copilotState";

// The Copilot panel: it stands at the right of the screen below the top bar, over the edge of the case (the page
// stays in use beside it), and takes the whole screen on a phone. "Ask" holds the conversation and the question
// box; "Previous chats" the chats the case assistant has kept. Escape closes it and returns to the case header.
// Test ids: copilot-panel, copilot-close, copilot-new-chat, copilot-asking-about, copilot-tab-ask,
// copilot-tab-previous, copilot-log, copilot-welcome, copilot-suggestion, copilot-turn (data-state),
// copilot-thinking, copilot-failed (data-code), copilot-retry, copilot-input, copilot-send; the answer's are in
// CopilotAnswer.tsx and the previous chats' in CopilotHistory.tsx.

const SUGGESTIONS = ["revenue", "margin", "returns", "names", "documents"] as const;
const VIEWS: CopilotView[] = ["ask", "previous"];
// A view fills the panel below its header; the view not chosen is not drawn at all.
const VIEW_CLASS =
  "mt-0 flex min-h-0 flex-1 flex-col focus-visible:ring-0 focus-visible:ring-offset-0 data-[state=inactive]:hidden";

export function CopilotPanel() {
  const c = useCopilotState();
  if (!c?.open) return null;
  return <Panel c={c} />;
}

function Panel({ c }: { c: CopilotState }) {
  // A source opened from an answer shows the viewer over this panel; Escape then closes the viewer first.
  const viewerShown = useDocViewerShown();
  const panelRef = useRef<HTMLElement>(null);
  // On "Ask" the question box takes focus (AskView); opened on "Previous chats", the chosen tab does.
  const openedOn = useRef(c.view);
  useEffect(() => {
    if (openedOn.current === "ask") return;
    panelRef.current?.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]')?.focus();
  }, []);
  const close = () => {
    c.setOpen(false);
    c.launcherRef.current?.focus();
  };
  return (
    <aside
      ref={panelRef}
      id="copilot-panel"
      aria-label={t("copilot.title")}
      onKeyDown={(e) => {
        if (e.key !== "Escape" || viewerShown) return;
        e.stopPropagation();
        close();
      }}
      className="fixed inset-0 z-40 flex flex-col bg-background text-foreground sm:inset-auto sm:bottom-0 sm:right-0 sm:top-14 sm:w-[440px] sm:border-l sm:border-border sm:shadow-lg"
      data-testid="copilot-panel"
    >
      <Tabs
        value={c.view}
        onValueChange={(view) => c.setView(view === "previous" ? "previous" : "ask")}
        className="flex min-h-0 flex-1 flex-col"
      >
        <Header c={c} onClose={close} />
        <TabsContent value="ask" className={VIEW_CLASS}>
          <AskView c={c} />
        </TabsContent>
        <TabsContent value="previous" className={VIEW_CLASS}>
          <CopilotHistory c={c} />
        </TabsContent>
      </Tabs>
    </aside>
  );
}

function Header({ c, onClose }: { c: CopilotState; onClose: () => void }) {
  return (
    <div className="border-b border-border bg-surface px-4 pt-3">
      <div className="flex items-center gap-2">
        <span className="grid size-6 shrink-0 place-items-center rounded bg-accent text-primary">
          <MessageSquareText className="size-3.5" aria-hidden />
        </span>
        <h2 className="text-[14px] font-semibold tracking-tight">{t("copilot.title")}</h2>
        <div className="ml-auto flex items-center gap-1">
          {c.view === "ask" && c.turns.length > 0 && (
            <button
              type="button"
              onClick={c.newChat}
              disabled={c.asking}
              title={c.asking ? t("copilot.newChatBusy") : undefined}
              className="inline-flex h-7 items-center gap-1 rounded px-2 text-[12px] font-medium text-primary hover:bg-accent focus-visible:outline-2 focus-visible:outline-ring disabled:text-muted-foreground disabled:hover:bg-transparent"
              data-testid="copilot-new-chat"
            >
              <Plus className="size-3.5" aria-hidden />
              {t("copilot.newChat")}
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            aria-label={t("copilot.close")}
            title={t("copilot.close")}
            className="grid size-7 place-items-center rounded text-muted-foreground hover:bg-surface-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
            data-testid="copilot-close"
          >
            <X className="size-4" aria-hidden />
          </button>
        </div>
      </div>
      <p
        className="mt-1 flex flex-wrap items-center gap-1.5 text-[12px] text-muted-foreground"
        data-testid="copilot-asking-about"
      >
        <ProductChip product={c.product} />
        <span className="tabular">{t("copilot.askingAbout", { caseId: c.caseId })}</span>
      </p>
      <TabsList className="mt-2 h-auto justify-start gap-4 rounded-none bg-transparent p-0">
        {VIEWS.map((view) => (
          <TabsTrigger
            key={view}
            value={view}
            className="-mb-px rounded-none border-b-2 border-transparent px-0.5 pb-2 pt-0 text-[12.5px] font-medium text-muted-foreground shadow-none hover:text-foreground focus-visible:ring-offset-0 data-[state=active]:border-primary data-[state=active]:bg-transparent data-[state=active]:text-foreground data-[state=active]:shadow-none"
            data-testid={`copilot-tab-${view}`}
          >
            {t(`copilot.tabs.${view}`)}
          </TabsTrigger>
        ))}
      </TabsList>
    </div>
  );
}

function AskView({ c }: { c: CopilotState }) {
  const logRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const last = c.turns.at(-1);
  const lastId = last?.id;
  const lastState = last?.state;
  // The question box is where the analyst starts.
  useEffect(() => {
    inputRef.current?.focus();
  }, []);
  // When a question is asked or answered, its box (never the page) scrolls to the top of that turn, so a long
  // answer is read from its start.
  useEffect(() => {
    const box = logRef.current;
    if (!box || lastId === undefined) return;
    const turn = box.querySelector<HTMLElement>(`[data-turn="${lastId}"]`);
    if (turn) box.scrollTop = Math.max(0, turn.offsetTop - 12);
  }, [lastId, lastState]);

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div
        ref={logRef}
        role="log"
        aria-label={t("copilot.conversation")}
        className="relative min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4"
        data-testid="copilot-log"
      >
        {c.turns.length === 0 ? (
          <Welcome
            onPick={(question) => {
              c.setDraft(question);
              inputRef.current?.focus();
            }}
          />
        ) : (
          c.turns.map((turn) => (
            <Turn key={turn.id} turn={turn} caseId={c.caseId} busy={c.asking} onRetry={c.retry} />
          ))
        )}
      </div>
      <Composer c={c} inputRef={inputRef} />
    </div>
  );
}

/** Before the first question: what the Copilot answers from, and questions to start with. */
function Welcome({ onPick }: { onPick: (question: string) => void }) {
  return (
    <div className="space-y-4" data-testid="copilot-welcome">
      <div>
        <p className="text-[13px] font-semibold text-foreground">{t("copilot.welcome.title")}</p>
        <p className="mt-1 text-[12.5px] leading-relaxed text-muted-foreground">
          {t("copilot.welcome.body")}
        </p>
      </div>
      <div>
        <p className="field-label">{t("copilot.welcome.try")}</p>
        <ul className="mt-2 space-y-1.5">
          {SUGGESTIONS.map((key) => {
            const question = t(`copilot.suggestions.${key}`);
            return (
              <li key={key}>
                <button
                  type="button"
                  onClick={() => onPick(question)}
                  className="w-full rounded border border-border bg-surface px-3 py-2 text-left text-[12.5px] text-foreground hover:border-primary/40 hover:bg-accent/50 focus-visible:outline-2 focus-visible:outline-ring"
                  data-testid="copilot-suggestion"
                >
                  {question}
                </button>
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}

function Turn({
  turn,
  caseId,
  busy,
  onRetry,
}: {
  turn: CopilotTurn;
  caseId: string;
  busy: boolean;
  onRetry: (turnId: number) => void;
}) {
  return (
    <article
      className="space-y-2"
      data-turn={turn.id}
      data-state={turn.state}
      data-testid="copilot-turn"
    >
      <Question text={turn.question} />
      {turn.state === "asking" && (
        <p
          className="flex items-center gap-2 px-1 text-[12px] text-muted-foreground"
          data-testid="copilot-thinking"
        >
          <Loader2 className="size-3.5 animate-spin" aria-hidden />
          {t("copilot.thinking")}
        </p>
      )}
      {turn.state === "answered" && <CopilotAnswer reply={turn.reply} caseId={caseId} />}
      {turn.state === "failed" && (
        <div
          className="rounded border border-border bg-surface px-3 py-2.5"
          data-testid="copilot-failed"
          data-code={turn.code ?? ""}
        >
          <p className="flex items-start gap-1.5 text-[12.5px] text-critical-text">
            <AlertCircle className="mt-0.5 size-3.5 shrink-0" aria-hidden />
            {turn.message}
          </p>
          <button
            type="button"
            onClick={() => onRetry(turn.id)}
            disabled={busy}
            className="mt-2 inline-flex items-center gap-1 text-[12px] font-medium text-primary hover:underline focus-visible:outline-2 focus-visible:outline-ring disabled:text-muted-foreground disabled:no-underline"
            data-testid="copilot-retry"
          >
            <RotateCcw className="size-3.5" aria-hidden />
            {t("copilot.retry")}
          </button>
        </div>
      )}
    </article>
  );
}

/** The question box: Enter sends, Shift+Enter adds a line; one question at a time. */
function Composer({
  c,
  inputRef,
}: {
  c: CopilotState;
  inputRef: RefObject<HTMLTextAreaElement | null>;
}) {
  const ready = c.draft.trim().length > 0 && !c.asking;
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        c.ask(c.draft);
      }}
      className="border-t border-border bg-surface px-3 pb-3 pt-2.5"
      data-testid="copilot-composer"
    >
      <label htmlFor="copilot-question" className="sr-only">
        {t("copilot.placeholder")}
      </label>
      <div className="flex items-end gap-2 rounded border border-border bg-background px-2.5 py-1.5 focus-within:border-primary/60 focus-within:ring-2 focus-within:ring-ring/30">
        <textarea
          id="copilot-question"
          ref={inputRef}
          value={c.draft}
          onChange={(e) => c.setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              c.ask(c.draft);
            }
          }}
          rows={Math.min(6, Math.max(1, c.draft.split("\n").length))}
          placeholder={t("copilot.placeholder")}
          className="max-h-40 min-h-7 flex-1 resize-none bg-transparent py-1 text-[13px] leading-5 text-foreground outline-none placeholder:text-muted-foreground"
          data-testid="copilot-input"
        />
        <button
          type="submit"
          aria-disabled={!ready}
          aria-label={t("copilot.send")}
          title={c.asking ? t("copilot.sendBusy") : t("copilot.send")}
          className="grid size-7 shrink-0 place-items-center rounded bg-primary text-primary-foreground hover:bg-primary/90 focus-visible:outline-2 focus-visible:outline-ring aria-disabled:cursor-not-allowed aria-disabled:bg-muted aria-disabled:text-muted-foreground aria-disabled:hover:bg-muted"
          data-testid="copilot-send"
        >
          <SendHorizontal className="size-3.5" aria-hidden />
        </button>
      </div>
      <p className="mt-1.5 text-[11px] text-muted-foreground">{t("copilot.hint")}</p>
    </form>
  );
}
