// How a loan against property norm reached its figure (FRD L-25): the formula, the same formula with the
// appraisal's own figures and the value it is held to, then the steps in the order they are done. Every figure
// names the document, the page and the printed line it was read from, and opens that page with the line marked;
// a figure of the application form or of the configuration says so. All of it is the engine's: nothing is
// recomputed here.
//
// Test ids: norm-steps, norm-steps-formula, norm-steps-sum, norm-steps-held, norm-steps-part (data-part),
// norm-step (data-depth), norm-step-how, norm-figure (data-basis), norm-figure-source, norm-figure-line,
// norm-figure-open, norm-steps-missing, norm-note.
import { Eye } from "lucide-react";
import type { NormFigure, NormPart, NormResult, NormStep } from "@/api/types";
import { Chip } from "@/components/common/Panel";
import { useDocViewer } from "@/components/docviewer/DocViewer";
import { t } from "@/config/terminology";
import { actualText, comparison, inputLabel } from "@/domain/policy";
import { cn } from "@/lib/utils";
import { OUTCOME_ICON, OUTCOME_TEXT } from "./styles";

/** Where a figure came from: the document and page as a link that opens the page with the line marked, and
 * the printed line under it; or the application form, the appraisal, the checklist or the configuration key. */
function Source({ caseId, figure }: { caseId: string; figure: NormFigure }) {
  const viewer = useDocViewer();
  // One link a page: a figure read from two places on a page opens that page once.
  const pages = (figure.evidence ?? []).filter(
    (e, i, all) => all.findIndex((o) => o.document_id === e.document_id && o.page === e.page) === i,
  );
  const first = pages[0];
  if (figure.basis === "configuration")
    return (
      <span data-testid="norm-figure-source">
        {t("policy.working.steps.origin.configuration")}
        {figure.key && (
          <span className="ml-1 break-all font-mono text-[10.5px] text-muted-foreground">
            {figure.key}
          </span>
        )}
      </span>
    );
  if (!first)
    return (
      <span data-testid="norm-figure-source">
        {figure.document ?? t(`policy.working.steps.origin.${figure.basis ?? "document"}`)}
      </span>
    );
  const document = figure.document ?? t("policy.working.steps.origin.document");
  return (
    <span className="min-w-0" data-testid="norm-figure-source">
      <span className="break-words text-foreground">{document}</span>
      {pages.map((e, i) => (
        <button
          key={`${e.document_id}-${e.page}-${i}`}
          type="button"
          onClick={() =>
            viewer.open({
              caseId,
              documentId: e.document_id,
              page: e.page,
              bbox: e.bbox ?? null,
            })
          }
          title={t("policy.working.steps.openPage", { page: e.page, document })}
          aria-label={t("policy.working.steps.openPage", { page: e.page, document })}
          className="ml-1.5 inline-flex items-center gap-1 whitespace-nowrap text-primary hover:underline"
          data-testid="norm-figure-open"
        >
          <Eye className="h-3 w-3" aria-hidden />
          {t("policy.working.steps.page", { page: e.page })}
        </button>
      ))}
      {first.line && (
        <span
          className="mt-0.5 line-clamp-2 block break-words text-[11px] text-muted-foreground"
          title={first.line}
          data-testid="norm-figure-line"
        >
          <span className="sr-only">{t("policy.working.steps.printed")}: </span>
          {`“${first.line}”`}
        </span>
      )}
    </span>
  );
}

/** One figure of a step: what it is, its value, and where it came from. Three columns where there is room,
 * stacked on a narrow screen. */
function Figure({ caseId, figure }: { caseId: string; figure: NormFigure }) {
  return (
    <li
      className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-0.5 border-t border-border/60 py-1.5 text-[12px] @min-[44rem]/main:grid-cols-[minmax(0,14rem)_7.5rem_minmax(0,1fr)]"
      data-testid="norm-figure"
      data-basis={figure.basis ?? "document"}
    >
      <span className="min-w-0 break-words text-foreground">
        {figure.label}
        {figure.awaiting_review && (
          <span className="ml-1.5 inline-block align-middle">
            <Chip tone="flag">{t("policy.awaitingReview")}</Chip>
          </span>
        )}
        {figure.relies_on_manual && (
          <span className="ml-1.5 inline-block align-middle">
            <Chip tone="flag">{t("crossCheck.manual")}</Chip>
          </span>
        )}
      </span>
      <span className="tabular text-right font-medium text-foreground @min-[44rem]/main:text-left">
        {figure.text}
      </span>
      <span className="col-span-2 min-w-0 text-[11.5px] text-muted-foreground @min-[44rem]/main:col-span-1">
        <Source caseId={caseId} figure={figure} />
      </span>
    </li>
  );
}

/** One step: its name and result on a line, how it was reached under it, the figures it read, then the steps it
 * rests on, set in from it. A top step carries its number. */
function Step({
  caseId,
  step,
  depth,
  number,
}: {
  caseId: string;
  step: NormStep;
  depth: number;
  number?: number;
}) {
  const figures = step.figures ?? [];
  const under = step.steps ?? [];
  return (
    <li
      className={cn(depth === 0 ? "py-2.5" : "mt-2 border-l-2 border-border pl-3")}
      data-testid="norm-step"
      data-depth={depth}
    >
      <p className="flex items-baseline justify-between gap-3">
        <span
          className={cn(
            "min-w-0 break-words text-foreground",
            depth === 0 ? "text-[13px] font-semibold" : "text-[12.5px] font-medium",
          )}
        >
          {number !== undefined && (
            <span className="tabular mr-2 text-muted-foreground">{number}</span>
          )}
          {step.label}
        </span>
        {step.text && (
          <span
            className={cn(
              "tabular shrink-0 text-foreground",
              depth === 0 ? "text-[13px] font-semibold" : "text-[12.5px] font-medium",
            )}
          >
            {step.text}
          </span>
        )}
      </p>
      {step.how && (
        <p
          className="tabular mt-0.5 break-words text-[11.5px] text-muted-foreground"
          data-testid="norm-step-how"
        >
          {step.how}
        </p>
      )}
      {figures.length > 0 && (
        <ul className="mt-1.5">
          {figures.map((figure, i) => (
            <Figure key={`${figure.label}-${i}`} caseId={caseId} figure={figure} />
          ))}
        </ul>
      )}
      {under.length > 0 && (
        <ul>
          {under.map((s, i) => (
            <Step key={`${s.label}-${i}`} caseId={caseId} step={s} depth={depth + 1} />
          ))}
        </ul>
      )}
    </li>
  );
}

/** A labelled line of the summary box: the label in its own column where there is room. */
function Line({
  label,
  children,
  testId,
}: {
  label: string;
  children: React.ReactNode;
  testId: string;
}) {
  return (
    <div
      className="grid grid-cols-1 gap-x-3 gap-y-0.5 py-1 @min-[44rem]/main:grid-cols-[11rem_minmax(0,1fr)]"
      data-testid={testId}
    >
      <dt className="text-[11.5px] text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words text-[12.5px] text-foreground">{children}</dd>
    </div>
  );
}

/** The steps of one working, numbered. */
function Steps({ caseId, steps }: { caseId: string; steps: NormStep[] }) {
  if (steps.length === 0) return null;
  return (
    <ol className="divide-y divide-border/70">
      {steps.map((s, i) => (
        <Step key={`${s.label}-${i}`} caseId={caseId} step={s} depth={0} number={i + 1} />
      ))}
    </ol>
  );
}

/** One applicant's or one property's working of a norm tested on each of them. */
function PartWorking({
  caseId,
  part,
  plain,
}: {
  caseId: string;
  part: NormPart;
  /** The norm's own summary already gives this part's sum and what it is held to (its only part). */
  plain: boolean;
}) {
  const Icon = OUTCOME_ICON[part.outcome];
  return (
    <section
      className="rounded border border-border/70 px-3 py-2"
      data-testid="norm-steps-part"
      data-part={part.key}
      data-outcome={part.outcome}
    >
      <p className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[12.5px] font-semibold text-foreground">
        <Icon className={cn("h-3.5 w-3.5", OUTCOME_TEXT[part.outcome])} aria-hidden />
        {part.actual_text
          ? t("policy.working.steps.part", { who: part.label, actual: part.actual_text })
          : part.label}
        <span className="font-normal text-muted-foreground">
          {t(`policy.outcome.${part.outcome}`)}
        </span>
      </p>
      <dl className={cn("mt-1", plain && "hidden")}>
        {part.sum_text && (
          <Line label={t("policy.working.steps.sum")} testId="norm-steps-sum">
            <span className="tabular">
              {part.sum_text}
              {part.actual_text && ` = ${part.actual_text}`}
            </span>
          </Line>
        )}
        {(part.required || part.threshold_basis) && (
          <Line label={t("policy.working.steps.heldTo")} testId="norm-steps-held">
            {part.required}
            {part.threshold_basis && (
              <span className="block text-[11.5px] text-muted-foreground">
                {part.threshold_basis}
              </span>
            )}
          </Line>
        )}
      </dl>
      <Steps caseId={caseId} steps={part.steps ?? []} />
    </section>
  );
}

/** The working of a loan against property norm. */
export function NormSteps({ caseId, norm }: { caseId: string; norm: NormResult }) {
  const evaluated = norm.outcome === "pass" || norm.outcome === "deviation";
  const Icon = OUTCOME_ICON[norm.outcome];
  const parts = (norm.parts ?? []).filter((p) => (p.steps ?? []).length > 0);
  const missing = norm.missing ?? [];
  const test = comparison(norm);
  // A norm tested on each applicant or property is held to each one's own value: the summary gives the formula,
  // and the sum and the value held to only where the norm has a figure of its own (the loan to value of the
  // whole case).
  const own = parts.length === 0 || Boolean(norm.sum_text);
  const only = parts.length === 1 && own;
  return (
    <div className="space-y-3" data-testid="norm-steps">
      <dl className="rounded border border-border/70 bg-surface-muted/40 px-3 py-1.5">
        <Line label={t("policy.working.steps.formula")} testId="norm-steps-formula">
          {norm.formula}
        </Line>
        {norm.sum_text && (
          <Line label={t("policy.working.steps.sum")} testId="norm-steps-sum">
            <span className="tabular">
              {norm.sum_text}
              {evaluated && (
                <>
                  {" = "}
                  <span className={cn("font-semibold", OUTCOME_TEXT[norm.outcome])}>
                    {actualText(norm)}
                  </span>
                </>
              )}
            </span>
          </Line>
        )}
        {own && (norm.required || norm.threshold_basis) && (
          <Line label={t("policy.working.steps.heldTo")} testId="norm-steps-held">
            <span className="inline-flex flex-wrap items-baseline gap-x-2">
              {norm.required}
              {evaluated && test && (
                <span className="inline-flex items-baseline gap-1 text-[11.5px]">
                  <Icon
                    className={cn("h-3 w-3 self-center", OUTCOME_TEXT[norm.outcome])}
                    aria-hidden
                  />
                  <span className="tabular text-muted-foreground">{test}</span>
                  <span className={cn("font-medium", OUTCOME_TEXT[norm.outcome])}>
                    {t(
                      norm.outcome === "pass"
                        ? "policy.working.satisfied"
                        : "policy.working.notSatisfied",
                    )}
                  </span>
                </span>
              )}
            </span>
            {norm.threshold_basis && (
              <span className="block text-[11.5px] text-muted-foreground">
                {norm.threshold_basis}
              </span>
            )}
          </Line>
        )}
      </dl>

      {(norm.steps ?? []).length > 0 && (
        <div>
          <p className="field-label">{t("policy.working.steps.list")}</p>
          <Steps caseId={caseId} steps={norm.steps ?? []} />
        </div>
      )}

      {parts.length > 0 && (
        <div className="space-y-2">
          <p className="field-label">{t("policy.working.steps.list")}</p>
          {parts.map((part) => (
            <PartWorking key={part.key} caseId={caseId} part={part} plain={only} />
          ))}
        </div>
      )}

      {missing.length > 0 && (
        <div data-testid="norm-steps-missing">
          <p className="field-label">{t("policy.working.missingTitle")}</p>
          <ul className="mt-0.5 space-y-0.5 text-[12px] text-muted-foreground">
            {missing.map((name) => (
              <li key={name}>
                {inputLabel(norm, name)} — {t("policy.working.notOnFile")}
              </li>
            ))}
          </ul>
        </div>
      )}

      {norm.note && (
        <p className="text-[11px] text-muted-foreground" data-testid="norm-note">
          <span className="font-medium text-foreground">{t("policy.note")}: </span>
          {norm.note}
        </p>
      )}
    </div>
  );
}
