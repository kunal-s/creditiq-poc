// How one income program of a loan against property applicant is worked out (FRD L-20.2; its formula
// stands above, on the program's row): every input figure with the document and page it was read from (the figure opens the page), every configured
// factor with its configuration key and value, the arithmetic line by line, and the notes. All of it is
// the engine's; nothing is recomputed here.
//
// Test ids: lap-income-working, lap-income-figure (data-awaiting), lap-income-figure-open,
// lap-income-factor (data-key, data-provisional), lap-income-step, lap-income-note.
import { Eye } from "lucide-react";
import type { LapIncomeFigure, LapIncomeProgram } from "@/api/types";
import { Chip } from "@/components/common/Panel";
import { t } from "@/config/terminology";
import { useDocumentOpener } from "@/domain/lapVerifications";
import { cn } from "@/lib/utils";

const groupTitle = "field-label mb-1 block";
const rowClass =
  "flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 border-b border-border/70 py-1 last:border-b-0";

/** One input figure: its label and document, and its value as a link to the page it was read from. */
function Figure({ caseId, figure }: { caseId: string; figure: LapIncomeFigure }) {
  const open = useDocumentOpener(caseId);
  const at = figure.evidence[0];
  return (
    <li className={rowClass} data-testid="lap-income-figure" data-awaiting={figure.awaiting_review}>
      <span className="min-w-0 text-[12px] text-foreground">
        {figure.label}
        {figure.document && (
          <span className="block text-[11px] text-muted-foreground">
            {at
              ? t("lap.income.working.fromPage", { document: figure.document, page: at.page })
              : figure.document}
          </span>
        )}
      </span>
      <span className="ml-auto inline-flex items-center gap-1.5">
        {figure.awaiting_review && <Chip tone="info">{t("lap.income.status.awaiting")}</Chip>}
        {at ? (
          <button
            type="button"
            onClick={() => open(at.document_id, at.page)}
            title={t("lap.income.working.viewEvidence", { label: figure.label })}
            aria-label={t("lap.income.working.viewEvidence", { label: figure.label })}
            data-testid="lap-income-figure-open"
            className="tabular inline-flex items-center gap-1 text-[12.5px] text-primary underline decoration-dotted underline-offset-2"
          >
            {figure.text}
            <Eye className="h-3.5 w-3.5" aria-hidden />
          </button>
        ) : (
          <span className="tabular text-[12.5px]">{figure.text}</span>
        )}
      </span>
    </li>
  );
}

/** The working of one program: figures, factors, the arithmetic and the notes. */
export function LapIncomeWorking({
  caseId,
  program,
}: {
  caseId: string;
  program: LapIncomeProgram;
}) {
  return (
    <div className="space-y-3" data-testid="lap-income-working">
      {program.figures.length > 0 && (
        <div>
          <span className={groupTitle}>{t("lap.income.working.figures")}</span>
          <ul>
            {program.figures.map((f, i) => (
              <Figure key={`${f.label}-${i}`} caseId={caseId} figure={f} />
            ))}
          </ul>
        </div>
      )}
      {program.factors.length > 0 && (
        <div>
          <span className={groupTitle}>{t("lap.income.working.factors")}</span>
          <ul>
            {program.factors.map((f) => (
              <li
                key={f.key}
                className={rowClass}
                data-testid="lap-income-factor"
                data-key={f.key}
                data-provisional={f.provisional}
              >
                <span className="min-w-0 text-[12px]">
                  {f.label}
                  <span className="block break-all font-mono text-[10.5px] text-muted-foreground">
                    {f.key}
                  </span>
                </span>
                <span className="ml-auto inline-flex items-center gap-1.5">
                  {f.provisional && <Chip tone="muted">{t("lap.income.status.provisional")}</Chip>}
                  <span className="tabular text-[12.5px]">{f.text}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {program.steps.length > 0 && (
        <div>
          <span className={groupTitle}>{t("lap.income.working.steps")}</span>
          <ul>
            {program.steps.map((s, i) => (
              <li
                key={`${s.label}-${i}`}
                className={cn(rowClass, i === program.steps.length - 1 && "font-semibold")}
                data-testid="lap-income-step"
              >
                <span className="min-w-0 text-[12px]">{s.label}</span>
                <span className="tabular ml-auto text-[12.5px]">{s.text}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {program.notes.length > 0 && (
        <div>
          <span className={groupTitle}>{t("lap.income.working.notes")}</span>
          <ul className="list-disc space-y-0.5 pl-4 text-[12px] text-muted-foreground">
            {program.notes.map((n) => (
              <li key={n} data-testid="lap-income-note">
                {n}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
