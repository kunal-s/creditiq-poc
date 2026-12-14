import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from "react";
import { Charts } from "./Charts.tsx";
import { useCopilotChat } from "./useCopilotChat.ts";
import type { AttachGroup, AttachOption, ChatLabels, ChatMessage, PendingAction, Tone } from "./types.ts";

export interface ChatPanelProps {
  endpoint: string;
  getToken: () => string | null;
  context: Record<string, string>;
  labels: ChatLabels;
  /** Prompts offered above an empty conversation. */
  suggestions?: string[];
  storageKey?: string;
  className?: string;
  /** Shows a close button in the header; the host decides what closing means. */
  onClose?: () => void;
  /** Focus the message box when the panel appears. */
  autoFocus?: boolean;
  /** What the assistant is talking about (for example the case), shown under the title. */
  contextLabel?: string;
  /** Values (lower case) shown as coloured chips in result cards, for example a status word. */
  tones?: Record<string, Tone>;
  /** Narrow the conversation to one item, chosen with a "+" beside the message box: the groups to choose from, the
   * chosen item, and what choosing does. The host puts the choice in `context`, so another choice is another
   * conversation. */
  attach?: { groups: AttachGroup[]; selected: AttachOption | null; onSelect: (option: AttachOption | null) => void };
  /** Page references in answers ("page 3", a page column) open that page. */
  onPage?: (page: number) => void;
  /** A message offered under the latest answer (for example to draft an email from it), sent as written. */
  answerAction?: string;
  /** Phrases (lower case) marked with a tone wherever an answer says them, for example "not confirmed". */
  marks?: Record<string, Tone>;
}

/** What an answer's text and cells are decorated with: page references that open the page, and marked phrases. */
type Decor = { onPage?: ((page: number) => void) | undefined; marks: Record<string, Tone>; openPage?: string | undefined };

const Icon = ({ children, size = 16 }: { children: ReactNode; size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="shrink-0">
    {children}
  </svg>
);
const Spark = () => (
  <Icon>
    <path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z" />
    <path d="M19 16l.7 1.8L21.5 18.5l-1.8.7L19 21l-.7-1.8-1.8-.7 1.8-.7L19 16z" />
  </Icon>
);
const Close = () => (
  <Icon>
    <path d="M6 6l12 12M18 6L6 18" />
  </Icon>
);
const Plus = () => (
  <Icon size={14}>
    <path d="M12 5v14M5 12h14" />
  </Icon>
);
const Arrow = () => (
  <Icon>
    <path d="M12 19V5M5 12l7-7 7 7" />
  </Icon>
);
const Doc = () => (
  <Icon size={14}>
    <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
    <path d="M14 3v5h5M9 13h6M9 17h4" />
  </Icon>
);
const Check = () => (
  <Icon>
    <path d="M5 12.5l4.5 4.5L19 7.5" />
  </Icon>
);
const Copy = () => (
  <Icon size={13}>
    <rect x="9" y="9" width="11" height="11" rx="2" />
    <path d="M5 15V6a2 2 0 012-2h9" />
  </Icon>
);
const Mail = () => (
  <Icon size={14}>
    <rect x="3" y="5" width="18" height="14" rx="2" />
    <path d="M3 7l9 6 9-6" />
  </Icon>
);

const PAGE_REF = String.raw`\b(?:pages?|p\.)\s?\d{1,4}\b`;
const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

function PageButton({ page, text, decor }: { page: number; text: string; decor: Decor }) {
  return (
    <button
      type="button"
      data-testid="copilot-page-link"
      onClick={(e) => {
        e.currentTarget.blur(); // the page opens over the panel; Escape there must not close the panel too
        decor.onPage?.(page);
      }}
      aria-label={decor.openPage?.replace("{page}", String(page))}
      className="rounded-sm text-primary underline decoration-primary/40 underline-offset-2 transition-colors hover:decoration-primary"
    >
      {text}
    </button>
  );
}

/** A line's page references and marked phrases as elements; the rest stays plain text. */
function decorate(text: string, decor: Decor): ReactNode[] {
  const phrases = Object.keys(decor.marks).filter(Boolean).map(escape);
  const parts = [...(decor.onPage ? [PAGE_REF] : []), ...phrases];
  if (parts.length === 0) return [text];
  return text.split(new RegExp(`(${parts.join("|")})`, "gi")).map((part, i) => {
    if (i % 2 === 0) return part;
    const tone = decor.marks[part.toLowerCase()];
    if (tone) {
      return (
        <span key={i} data-testid="copilot-mark" className={"inline-block rounded px-1.5 py-px text-[11px] font-medium " + TONE[tone]}>
          {part}
        </span>
      );
    }
    const page = /\d{1,4}/.exec(part);
    return page ? <PageButton key={i} page={Number(page[0])} text={part} decor={decor} /> : part;
  });
}

const composer =
  "max-h-[132px] min-h-[1.5rem] flex-1 resize-none bg-transparent py-0.5 text-[13px] leading-relaxed text-foreground outline-none placeholder:text-muted-foreground";

const TONE: Record<Tone, string> = {
  danger: "bg-critical-soft text-critical",
  warning: "bg-flag-soft text-flag-foreground",
  success: "bg-positive-soft text-positive",
  neutral: "bg-muted text-muted-foreground",
};

/** Rows as stacked cards: the first column is the title and the rest are labelled lines, so nothing is clipped at any width.
 * A line with nothing in it is left out: a year that could not be worked out shows its working, not an empty result. */
function Rows({ message, labels, tones, decor }: { message: ChatMessage; labels: ChatLabels; tones: Record<string, Tone>; decor: Decor }) {
  const columns = message.columns ?? [];
  const rows = message.rows ?? [];
  const [title, ...rest] = columns;
  if (!title || rows.length === 0) return null;
  return (
    <ul className="mt-2.5 flex flex-col gap-2" data-testid="copilot-rows">
      {rows.map((row, i) => (
        <li key={i} data-testid="copilot-row" className="rounded-lg border border-border bg-surface px-3 py-2.5">
          <p className="break-words text-[12.5px] font-medium leading-snug text-foreground">{row[title] ?? ""}</p>
          <dl className="mt-1.5 flex flex-col gap-1 text-[12px] leading-snug">
            {rest.filter((c) => (row[c] ?? "").trim() !== "").map((c) => (
              <div key={c} className="flex gap-2.5">
                <dt className="w-14 shrink-0 pt-px text-[10.5px] uppercase tracking-wide text-muted-foreground">{labels.columns[c] ?? c}</dt>
                <dd className="min-w-0 flex-1 break-words text-foreground/80">
                  {tones[(row[c] ?? "").toLowerCase()] ? (
                    <span className={"inline-block rounded px-1.5 py-px text-[11px] font-medium " + TONE[tones[(row[c] ?? "").toLowerCase()] as Tone]}>
                      {labels.values?.[(row[c] ?? "").toLowerCase()] ?? row[c]}
                    </span>
                  ) : c === "page" && decor.onPage && /^\d{1,4}$/.test((row[c] ?? "").trim()) ? (
                    <PageButton page={Number(row[c])} text={(row[c] ?? "").trim()} decor={decor} />
                  ) : (
                    (row[c] ?? "")
                  )}
                </dd>
              </div>
            ))}
          </dl>
        </li>
      ))}
    </ul>
  );
}

/** Plain text with paragraphs, "- " lists and **bold**, built as elements: nothing is ever inserted as HTML. */
function Rich({ text, decor }: { text: string; decor: Decor }) {
  const inline = (line: string) =>
    line.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
      part.startsWith("**") && part.endsWith("**") && part.length > 4 ? <strong key={i} className="font-semibold">{part.slice(2, -2)}</strong> : <span key={i}>{decorate(part, decor)}</span>,
    );
  return (
    <div className="space-y-2">
      {text.split(/\n{2,}/).map((block, i) => {
        const lines = block.split("\n");
        if (lines.every((l) => /^\s*[-*•] /.test(l))) {
          return (
            <ul key={i} className="list-disc space-y-1 pl-4">
              {lines.map((l, j) => (
                <li key={j}>{inline(l.replace(/^\s*[-*•] /, ""))}</li>
              ))}
            </ul>
          );
        }
        return (
          <p key={i}>
            {lines.map((l, j) => (
              <span key={j}>
                {j > 0 && <br />}
                {inline(l)}
              </span>
            ))}
          </p>
        );
      })}
    </div>
  );
}

function CopyButton({ text, labels }: { text: string; labels: ChatLabels }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      onClick={() => {
        void navigator.clipboard?.writeText(text).then(
          () => {
            setDone(true);
            setTimeout(() => setDone(false), 1500);
          },
          () => undefined,
        );
      }}
      className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
    >
      {done ? <Check /> : <Copy />}
      {done ? labels.copied : labels.copy}
    </button>
  );
}

/** A drafted message: the first line is its status, the rest is what would be sent. */
function Draft({ text, labels }: { text: string; labels: ChatLabels }) {
  const [head, ...rest] = text.split("\n");
  const body = rest.join("\n").trim();
  return (
    <div data-testid="copilot-draft" className="overflow-hidden rounded-lg border border-border bg-background">
      <div className="flex items-center justify-between gap-2 border-b border-border bg-muted/50 px-3 py-1.5">
        <span className="inline-flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
          <Mail />
          {head}
        </span>
        <CopyButton text={body} labels={labels} />
      </div>
      <p className="whitespace-pre-wrap break-words px-3 py-2.5 text-[12.5px] leading-relaxed text-foreground">{body}</p>
    </div>
  );
}

function Bubble({ message, labels, tones, decor }: { message: ChatMessage; labels: ChatLabels; tones: Record<string, Tone>; decor: Decor }) {
  const mine = message.role === "user";
  if (mine) {
    return (
      <li className="flex justify-end motion-safe:animate-copilot-in">
        <p className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-md bg-primary px-3.5 py-2 text-[13px] leading-relaxed text-primary-foreground shadow-sm">
          {message.text}
        </p>
      </li>
    );
  }
  const refused = message.terminal === "cannot_do";
  if (message.done) {
    return (
      <li className="flex items-start gap-2.5 motion-safe:animate-copilot-in">
        <span className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full bg-positive-soft text-positive">
          <Check />
        </span>
        <p data-testid="copilot-done" className="min-w-0 flex-1 break-words rounded-lg border border-positive/30 bg-positive-soft/60 px-3 py-2 text-[13px] leading-relaxed text-foreground">{message.text}</p>
      </li>
    );
  }
  const draft = message.format === "draft";
  return (
    <li className="flex items-start gap-2.5 motion-safe:animate-copilot-in">
      <span className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full bg-accent text-accent-foreground">
        <Spark />
      </span>
      <div className="min-w-0 flex-1">
        {draft ? (
          <Draft text={message.text} labels={labels} />
        ) : (
          <div className={"text-[13px] leading-relaxed " + (refused ? "text-muted-foreground" : "text-foreground")}>
            <Rich text={message.text} decor={decor} />
          </div>
        )}
        {message.charts && message.charts.length > 0 && <Charts charts={message.charts} labels={labels} />}
        <Rows message={message} labels={labels} tones={tones} decor={decor} />
        {message.sources && message.sources.length > 0 && (
          <p className="mt-2 text-[11px] text-muted-foreground">
            {labels.sources}: {[...new Set(message.sources.map((s) => s.tool))].join(", ")}
          </p>
        )}
      </div>
    </li>
  );
}

function Typing({ label }: { label: string }) {
  return (
    <li role="status" className="flex items-center gap-2.5">
      <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-accent text-accent-foreground">
        <Spark />
      </span>
      <span className="flex items-center gap-1" aria-label={label}>
        {[0, 150, 300].map((d) => (
          <span key={d} style={{ animationDelay: `${d}ms` }} className="h-1.5 w-1.5 rounded-full bg-muted-foreground/60 motion-safe:animate-bounce" />
        ))}
        <span className="sr-only">{label}</span>
      </span>
    </li>
  );
}

/** The values the user is asked to check before an action runs, laid out like the message they will send. */
function ActionCard({
  action,
  labels,
  busy,
  error,
  onConfirm,
  onCancel,
}: {
  action: PendingAction;
  labels: ChatLabels;
  busy: boolean;
  error: string | null;
  onConfirm: (values: Record<string, string>) => void;
  onCancel: () => void;
}) {
  const [values, setValues] = useState(action.fields);
  useEffect(() => setValues(action.fields), [action]);
  const keys = Object.keys(action.fields);
  const first = useRef<HTMLInputElement>(null);
  useEffect(() => first.current?.focus(), [action.id]);
  return (
    <form
      data-testid="copilot-action"
      aria-label={labels.action.confirm}
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy) onConfirm(values);
      }}
      className="overflow-hidden rounded-xl border border-border bg-surface shadow-sm"
    >
      <div className="divide-y divide-border">
        {keys.map((k, i) => {
          const label = labels.action.fields[k] ?? k;
          const original = action.fields[k] ?? "";
          const long = original.includes("\n") || original.length > 80;
          const set = (v: string) => setValues({ ...values, [k]: v });
          return (
            <label key={k} className="flex items-start gap-3 px-3 py-2">
              <span className="w-14 shrink-0 pt-1.5 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">{label}</span>
              {long ? (
                <textarea
                  aria-label={label}
                  rows={Math.min(14, Math.max(5, original.split("\n").length + 1))}
                  className="flex-1 resize-y rounded-md border-0 bg-transparent px-0 py-1.5 text-[13px] leading-relaxed text-foreground outline-none focus-visible:ring-0 disabled:opacity-60"
                  value={values[k] ?? ""}
                  disabled={busy}
                  onChange={(e) => set(e.target.value)}
                />
              ) : (
                <input
                  aria-label={label}
                  ref={i === 0 ? first : undefined}
                  className="flex-1 rounded-md border-0 bg-transparent px-0 py-1.5 text-[13px] text-foreground outline-none placeholder:text-muted-foreground focus-visible:ring-0 disabled:opacity-60"
                  value={values[k] ?? ""}
                  disabled={busy}
                  onChange={(e) => set(e.target.value)}
                />
              )}
            </label>
          );
        })}
      </div>
      {error !== null && (
        <p role="alert" className="border-t border-destructive/30 bg-destructive/5 px-3 py-2 text-[12px] text-critical-text">
          {error || labels.errors.notDone}
        </p>
      )}
      <div className="flex items-center justify-end gap-2 border-t border-border bg-muted/40 px-3 py-2">
        <button type="button" disabled={busy} onClick={onCancel} className="rounded-md px-3 py-1.5 text-[12.5px] text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-50">
          {labels.action.cancel}
        </button>
        <button type="submit" disabled={busy} className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3.5 py-1.5 text-[12.5px] font-medium text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-60">
          <Mail />
          {busy ? labels.action.working : labels.action.confirm}
        </button>
      </div>
    </form>
  );
}

/** The list behind the "+": the items to narrow the conversation to, by group; the chosen one is pressed. */
function AttachMenu({
  groups,
  selected,
  labels,
  onPick,
  onClose,
}: {
  groups: AttachGroup[];
  selected: AttachOption | null;
  labels: NonNullable<ChatLabels["attach"]>;
  onPick: (option: AttachOption) => void;
  onClose: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    box.current?.querySelector<HTMLButtonElement>("button")?.focus();
    const away = (e: MouseEvent) => {
      const target = e.target as Element;
      // The "+" toggles the list itself; anywhere else outside it closes it.
      if (box.current && !box.current.contains(target) && !target.closest?.('[data-testid="copilot-attach"]')) onClose();
    };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [onClose]);
  const filled = groups.filter((g) => g.options.length > 0);
  return (
    <div
      ref={box}
      role="dialog"
      aria-label={labels.title}
      data-testid="copilot-attach-menu"
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.preventDefault(); // closes the list, not the panel
          onClose();
        }
      }}
      className="absolute inset-x-3 bottom-full z-10 mb-1 max-h-[min(60vh,360px)] overflow-y-auto overscroll-contain rounded-lg border border-border bg-surface py-1.5 shadow-lg motion-safe:animate-copilot-in"
    >
      <p className="px-3 pb-1 pt-0.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{labels.title}</p>
      {filled.length === 0 && <p className="px-3 py-2 text-[12.5px] text-muted-foreground">{labels.empty}</p>}
      {filled.map((g) => (
        <div key={g.label} className="pt-1.5" data-testid="copilot-attach-group">
          <p className="px-3 pb-0.5 text-[10.5px] font-medium text-muted-foreground">{g.label}</p>
          <ul>
            {g.options.map((o) => {
              const on = selected?.id === o.id;
              return (
                <li key={o.id}>
                  <button
                    type="button"
                    data-testid="copilot-attach-option"
                    aria-pressed={on}
                    onClick={() => onPick(o)}
                    className={"flex w-full items-baseline gap-2 px-3 py-1.5 text-left text-[12.5px] transition-colors hover:bg-accent/60 " + (on ? "bg-accent text-accent-foreground" : "text-foreground")}
                  >
                    <span className="min-w-0 flex-1 truncate">{o.label}</span>
                    {o.detail && <span className="shrink-0 text-[11px] tabular text-muted-foreground">{o.detail}</span>}
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </div>
  );
}

export function ChatPanel({ endpoint, getToken, context, labels, suggestions, storageKey, className, onClose, autoFocus, contextLabel, tones = {}, attach, onPage, answerAction, marks }: ChatPanelProps) {
  const { messages, busy, error, errorText, send, reset, action, actionBusy, actionError, confirm, cancel } = useCopilotChat({
    endpoint,
    getToken,
    context,
    ...(storageKey ? { storageKey } : {}),
  });
  const [draft, setDraft] = useState("");
  const [choosing, setChoosing] = useState(false);
  const closeChoosing = useCallback(() => setChoosing(false), []);
  const decor = useMemo<Decor>(() => ({ onPage, marks: marks ?? {}, openPage: labels.openPage }), [onPage, marks, labels.openPage]);
  const end = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    end.current?.scrollIntoView?.({ block: "end" });
  }, [messages, busy, error, action]);

  // The message box grows with its text, up to a few lines.
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 132)}px`;
  }, [draft]);

  useEffect(() => {
    if (autoFocus) box.current?.focus();
  }, [autoFocus]);

  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    if (busy || !draft.trim()) return;
    void send(draft);
    setDraft("");
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };
  const empty = messages.length === 0 && !action;
  const last = messages[messages.length - 1];
  const followUps = last && last.role === "assistant" ? (last.followUps ?? []) : [];
  // The latest answer (not a draft, not a confirmation) offers the host's next step on it, for example an email.
  const offerAnswerAction = Boolean(answerAction) && last?.role === "assistant" && last.terminal === "answer" && last.format !== "draft" && !last.done;

  return (
    <section
      aria-label={labels.title}
      data-testid="copilot-panel"
      onKeyDown={(e) => {
        if (e.key === "Escape" && onClose && !e.defaultPrevented) onClose();
      }}
      className={"flex h-full min-h-0 flex-col bg-surface text-foreground " + (className ?? "")}
    >
      <header className="flex h-12 shrink-0 items-center gap-2 border-b border-border px-3">
        <span className="grid h-7 w-7 place-items-center text-primary">
          <Spark />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-[13.5px] font-semibold leading-tight tracking-tight">{labels.title}</h2>
          {contextLabel && <p className="truncate text-[11px] leading-tight text-muted-foreground">{contextLabel}</p>}
        </div>
        {messages.length > 0 && (
          <button
            type="button"
            onClick={reset}
            aria-label={labels.newConversation}
            title={labels.newConversation}
            className="grid h-7 w-7 place-items-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
          >
            <Plus />
          </button>
        )}
        {onClose && (
          <button type="button" onClick={onClose} aria-label={labels.close} className="grid h-7 w-7 place-items-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground">
            <Close />
          </button>
        )}
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-4">
        {empty && (
          <div className="flex flex-col gap-4">
            {/* What the assistant can do here, the questions to start with, and what its answers rest on. */}
            {labels.intro && (
              <p className="rounded border border-border bg-muted/60 px-3 py-3 text-[13px] leading-relaxed text-foreground">{labels.intro}</p>
            )}
            {suggestions && suggestions.length > 0 && (
              <div>
                {labels.startingActions && (
                  <p className="mb-2 text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground">{labels.startingActions}</p>
                )}
                <ul className="flex flex-col gap-2">
                  {suggestions.map((s) => (
                    <li key={s}>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void send(s)}
                        className="flex w-full items-center gap-2.5 rounded border border-border bg-surface px-3 py-2.5 text-left text-[13px] text-foreground transition-colors hover:border-primary/40 hover:bg-accent/50 disabled:opacity-50"
                      >
                        <span className="text-muted-foreground"><Doc /></span>
                        <span>{s}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {labels.grounding && (
              <div className="rounded border border-primary/20 bg-accent px-3 py-3">
                {labels.groundingTitle && (
                  <p className="text-[10.5px] font-semibold uppercase tracking-wide text-accent-foreground">{labels.groundingTitle}</p>
                )}
                <p className="mt-1 text-[12px] leading-relaxed text-muted-foreground">{labels.grounding}</p>
              </div>
            )}
          </div>
        )}
        <ul role="log" aria-live="polite" aria-relevant="additions" className="flex flex-col gap-4">
          {messages.map((m) => (
            <Bubble key={m.id} message={m} labels={labels} tones={tones} decor={decor} />
          ))}
          {busy && <Typing label={labels.thinking} />}
        </ul>
        {(followUps.length > 0 || offerAnswerAction) && !busy && !action && (
          <ul className="mt-3 flex flex-wrap gap-2" style={{ paddingLeft: 34 }}>
            {offerAnswerAction && answerAction && (
              <li>
                <button
                  type="button"
                  data-testid="copilot-answer-action"
                  onClick={() => void send(answerAction)}
                  className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface px-3 py-1.5 text-[12.5px] text-foreground transition-colors hover:border-primary/40 hover:bg-accent/50 motion-safe:animate-copilot-in"
                >
                  <span className="text-muted-foreground"><Mail /></span>
                  {answerAction}
                </button>
              </li>
            )}
            {followUps.map((f) => (
              <li key={f}>
                <button
                  type="button"
                  onClick={() => void send(f)}
                  className="rounded-full border border-primary/30 bg-accent/40 px-3 py-1.5 text-[12.5px] text-accent-foreground transition-colors hover:bg-accent motion-safe:animate-copilot-in"
                >
                  {f}
                </button>
              </li>
            ))}
          </ul>
        )}
        {action && (
          <div className="mt-4">
            <div className="motion-safe:animate-copilot-in"><ActionCard action={action} labels={labels} busy={actionBusy} error={actionError} onConfirm={confirm} onCancel={cancel} /></div>
          </div>
        )}
        {error && (
          <p role="alert" className="mt-4 rounded-lg border border-destructive/40 bg-destructive/5 px-3 py-2 text-[12px] text-critical-text">
            {errorText ?? labels.errors[error]}
          </p>
        )}
        <div ref={end} />
      </div>

      <form onSubmit={submit} className="relative shrink-0 border-t border-border bg-surface px-3 pb-2.5 pt-3">
        {attach?.selected && labels.attach && (
          <div data-testid="copilot-attached" className="mb-2 flex min-w-0 items-center gap-1.5 text-[11px] text-muted-foreground">
            <span className="shrink-0">{labels.attach.chosen}</span>
            <span className="inline-flex min-w-0 items-center gap-1.5 rounded-md border border-primary/25 bg-accent py-0.5 pl-2 pr-0.5 text-[12px] text-accent-foreground">
              <Doc />
              <span className="min-w-0 truncate">{attach.selected.label}</span>
              {attach.selected.detail && <span className="shrink-0 tabular text-muted-foreground">{attach.selected.detail}</span>}
              <button
                type="button"
                aria-label={labels.attach.remove}
                title={labels.attach.remove}
                onClick={() => attach.onSelect(null)}
                className="grid h-5 w-5 shrink-0 place-items-center rounded text-muted-foreground transition-colors hover:bg-background hover:text-foreground"
              >
                <Icon size={12}>
                  <path d="M6 6l12 12M18 6L6 18" />
                </Icon>
              </button>
            </span>
          </div>
        )}
        {choosing && attach && labels.attach && (
          <AttachMenu
            groups={attach.groups}
            selected={attach.selected}
            labels={labels.attach}
            onClose={closeChoosing}
            onPick={(o) => {
              setChoosing(false);
              attach.onSelect(o);
              box.current?.focus();
            }}
          />
        )}
        <div className="flex items-end gap-2 rounded-xl border border-input bg-background px-3 py-2 transition-shadow focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/30">
          {attach && labels.attach && (
            <button
              type="button"
              data-testid="copilot-attach"
              aria-label={labels.attach.open}
              title={labels.attach.open}
              aria-haspopup="dialog"
              aria-expanded={choosing}
              onClick={() => setChoosing((v) => !v)}
              className={"-ml-1 grid h-8 w-8 shrink-0 place-items-center rounded-full transition-colors hover:bg-muted hover:text-foreground " + (choosing ? "bg-muted text-foreground" : "text-muted-foreground")}
            >
              <Plus />
            </button>
          )}
          <textarea
            ref={box}
            aria-label={labels.placeholder}
            placeholder={labels.placeholder}
            value={draft}
            rows={1}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={onKey}
            className={composer}
          />
          <button
            type="submit"
            aria-label={labels.send}
            disabled={busy || !draft.trim()}
            className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-primary text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-30"
          >
            <Arrow />
          </button>
        </div>
        {labels.hint && <p className="mt-1.5 px-1 text-[11px] text-muted-foreground">{labels.hint}</p>}
      </form>
    </section>
  );
}
