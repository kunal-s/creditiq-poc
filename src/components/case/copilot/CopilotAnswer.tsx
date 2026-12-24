import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Check, Copy } from "lucide-react";
import type { CopilotConfidence, CopilotReply } from "@/api/copilot";
import { Details } from "@/components/common/Details";
import { Chip, type Tone } from "@/components/common/Panel";
import { useDocViewer, type EvidenceStop } from "@/components/docviewer/DocViewer";
import { t } from "@/config/terminology";
import { sourceDocuments, toolsRead, type SourceDocument } from "@/domain/copilot";

// One Copilot answer, read top to bottom: the answer in plain words; how sure it is (the case assistant traced
// each figure to the case data before replying); the documents it rests on, each opening at its page; and, folded
// away, how it was worked out. A previous chat's answers show the same way.
// Test ids: copilot-question, copilot-answer (data-confidence, data-cannot), copilot-answer-text,
// copilot-confidence, copilot-cannot, copilot-notes, copilot-warning, copilot-sources, copilot-source
// (data-document), copilot-source-page (data-page), copilot-worked-out, copilot-copy.

const TONE: Record<CopilotConfidence, Tone> = { high: "positive", medium: "flag", low: "critical" };
// How long "Copied" shows after the answer is copied.
const COPIED_MS = 1500;

/** The question as it was asked, set to the right of the conversation. */
export function Question({ text }: { text: string }) {
  return (
    <div className="flex justify-end">
      <p
        className="max-w-[88%] whitespace-pre-wrap break-words rounded border border-border bg-surface-muted px-3 py-2 text-[12.5px] text-foreground"
        data-testid="copilot-question"
      >
        {text}
      </p>
    </div>
  );
}

export function CopilotAnswer({ reply, caseId }: { reply: CopilotReply; caseId: string }) {
  const docs = sourceDocuments(reply.sources);
  const read = toolsRead(reply.tools_used);
  const steps =
    reply.rounds > 0
      ? t(reply.rounds === 1 ? "copilot.stepsOne" : "copilot.steps", { n: reply.rounds })
      : "";
  return (
    <div
      className="rounded border border-border bg-surface"
      data-testid="copilot-answer"
      data-confidence={reply.confidence}
      data-cannot={reply.cannot_answer ? "true" : "false"}
    >
      <p
        className="whitespace-pre-wrap break-words px-3 pb-2 pt-2.5 text-[13px] leading-relaxed text-foreground"
        data-testid="copilot-answer-text"
      >
        {reply.answer}
      </p>
      {reply.warning && (
        <p
          className="mx-3 mb-2 flex items-start gap-1.5 rounded border border-flag/30 bg-flag-soft px-2.5 py-1.5 text-[12px] text-flag-foreground"
          data-testid="copilot-warning"
        >
          <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          {reply.warning}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-1.5 border-t border-border/70 px-3 py-2">
        {/* An answer says how sure it is; a question that cannot be answered says only that. */}
        {reply.cannot_answer ? (
          <Chip tone="muted">
            <span data-testid="copilot-cannot">{t("copilot.cannotAnswer")}</span>
          </Chip>
        ) : (
          <Chip
            tone={TONE[reply.confidence]}
            title={t(`copilot.confidence.${reply.confidence}Title`)}
          >
            <span className="size-1.5 rounded-full bg-current" aria-hidden />
            <span data-testid="copilot-confidence">
              {t(`copilot.confidence.${reply.confidence}`)}
            </span>
          </Chip>
        )}
        <CopyAnswer text={reply.answer} />
      </div>
      {reply.notes.length > 0 && (
        <ul
          className="space-y-0.5 px-3 pb-2 text-[11.5px] leading-snug text-muted-foreground"
          data-testid="copilot-notes"
        >
          {reply.notes.map((note, i) => (
            <li key={`${i}-${note}`} className="flex gap-1.5">
              <span aria-hidden>·</span>
              <span>{note}</span>
            </li>
          ))}
        </ul>
      )}
      {docs.length > 0 && <Sources docs={docs} caseId={caseId} />}
      {(reply.explanation || read) && (
        <div className="border-t border-border/70 px-3 py-2">
          <Details variant="inline" title={t("copilot.workedOut")} testId="copilot-worked-out">
            {reply.explanation && (
              <p className="whitespace-pre-wrap break-words text-[12.5px] leading-relaxed text-foreground">
                {reply.explanation}
              </p>
            )}
            {read && (
              <p className="text-[11.5px] text-muted-foreground">
                {t("copilot.read", { tools: read })}
                {steps ? ` · ${steps}` : ""}
              </p>
            )}
          </Details>
        </div>
      )}
    </div>
  );
}

/** The documents an answer rests on. Each page opens the viewer there, with every page of the answer to step
 * through; a document cited without a page opens at its first. */
function Sources({ docs, caseId }: { docs: SourceDocument[]; caseId: string }) {
  const viewer = useDocViewer();
  const stops: EvidenceStop[] = docs.flatMap((d) =>
    d.documentId ? d.pages.map((page) => ({ documentId: d.documentId ?? "", page })) : [],
  );
  const openAt = (documentId: string, page: number | undefined) => {
    const index = stops.findIndex((s) => s.documentId === documentId && s.page === page);
    viewer.open(
      page !== undefined && index >= 0
        ? { caseId, documentId, page, set: stops, index }
        : { caseId, documentId },
    );
  };
  return (
    <div className="border-t border-border/70 px-3 py-2" data-testid="copilot-sources">
      <p className="field-label">{t("copilot.sources")}</p>
      <ul className="mt-1.5 space-y-1.5">
        {docs.map((d) => {
          const name = d.label ?? d.document;
          const { documentId } = d;
          return (
            <li
              key={d.document}
              className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[12px]"
            >
              <span className="tabular rounded bg-surface-muted px-1 text-[10.5px] font-semibold text-muted-foreground">
                {d.document}
              </span>
              {documentId ? (
                <button
                  type="button"
                  onClick={() => openAt(documentId, d.pages[0])}
                  className="text-left font-medium text-primary hover:underline focus-visible:outline-2 focus-visible:outline-ring"
                  data-testid="copilot-source"
                  data-document={d.document}
                >
                  {name}
                </button>
              ) : (
                <span
                  className="font-medium text-foreground"
                  data-testid="copilot-source"
                  data-document={d.document}
                >
                  {name}
                </span>
              )}
              {d.period && <span className="text-[11px] text-muted-foreground">{d.period}</span>}
              {documentId &&
                d.pages.map((page) => (
                  <button
                    key={page}
                    type="button"
                    onClick={() => openAt(documentId, page)}
                    className="tabular rounded border border-border bg-surface-muted px-1.5 py-px text-[10.5px] font-medium text-primary hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
                    data-testid="copilot-source-page"
                    data-page={page}
                  >
                    {t("copilot.page", { page })}
                  </button>
                ))}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** Copies the answer's words, saying so for a moment. */
function CopyAnswer({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const copy = () => {
    void navigator.clipboard?.writeText(text).then(
      () => {
        window.clearTimeout(timer.current);
        setCopied(true);
        timer.current = window.setTimeout(() => setCopied(false), COPIED_MS);
      },
      () => undefined,
    );
  };
  return (
    <button
      type="button"
      onClick={copy}
      aria-label={t("copilot.copy")}
      title={t("copilot.copy")}
      data-testid="copilot-copy"
      className="ml-auto inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-muted-foreground hover:bg-surface-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
    >
      {copied ? (
        <Check className="size-3.5" aria-hidden />
      ) : (
        <Copy className="size-3.5" aria-hidden />
      )}
      {copied && <span>{t("copilot.copied")}</span>}
    </button>
  );
}
