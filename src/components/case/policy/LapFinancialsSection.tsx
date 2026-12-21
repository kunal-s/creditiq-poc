// The Financials section of a loan against property case's Financials and Policy step, in the place
// business banking's spread takes (FinancialsSection): the working behind the norms. Its first part is
// Income (FRD L-20): the combined eligible monthly income with each applicant's part (the engine's
// figures; the parts add up to the total), then one card per applicant whose income counts
// (LapIncomeCard). Obligations, property value and eligibility follow in later parts.
//
// Test ids: lap-financials, lap-income, lap-income-combined, lap-income-combined-value,
// lap-income-combined-part (data-key), lap-income-combined-missing, lap-income-capacity,
// lap-income-not-counted (see LapIncomeCard.tsx, LapIncomeDialog.tsx, LapIncomeWorking.tsx).
import { useState } from "react";
import type { LapIncomeAssessment } from "@/api/types";
import { Panel } from "@/components/common/Panel";
import { LoadingBlock, QueryView } from "@/components/common/States";
import { t } from "@/config/terminology";
import { appliedProgram, hasApplicants, NOT_CONSIDERED, useLapIncome } from "@/domain/lapIncome";
import { useCan } from "@/domain/session";
import { LapIncomeCard } from "./LapIncomeCard";
import { LapIncomeDialog, type IncomeTarget } from "./LapIncomeDialog";

const LAP_FINANCIALS_SECTION_ID = "lap-financials";
const HEADING_ID = "lap-financials-title";

/** The combined eligible monthly income, each applicant's part, and what keeps it from being complete. */
function Combined({ view }: { view: LapIncomeAssessment }) {
  return (
    <Panel title={t("lap.income.combined.title")} testId="lap-income-combined">
      <div className="space-y-2 px-4 py-3">
        <p
          className="tabular text-[22px] font-semibold leading-tight tracking-tight text-foreground"
          data-testid="lap-income-combined-value"
        >
          {view.combined_text ?? t("lap.income.notWorked")}
        </p>
        <ul className="divide-y divide-border/70">
          {view.applicants.map((a) => {
            const program = appliedProgram(a);
            return (
              <li
                key={a.key}
                className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 py-1.5 text-[12.5px]"
                data-testid="lap-income-combined-part"
                data-key={a.key}
              >
                <span className="min-w-0">
                  <span className="font-medium text-foreground">{a.name}</span>
                  <span className="text-muted-foreground">
                    {" · "}
                    {a.applied === NOT_CONSIDERED
                      ? t("lap.income.notConsidered")
                      : (program?.label ?? t("lap.income.notWorked"))}
                  </span>
                </span>
                <span className="tabular ml-auto">
                  {a.monthly_text ?? t("lap.income.notWorked")}
                </span>
              </li>
            );
          })}
        </ul>
        {view.missing.length > 0 && (
          <p className="text-[12px] text-flag-foreground" data-testid="lap-income-combined-missing">
            {t("lap.income.combined.incomplete")}
          </p>
        )}
        {view.instalment_capacity_text && (
          <p className="text-[12px] text-muted-foreground" data-testid="lap-income-capacity">
            {t("lap.income.combined.capacity", { amount: view.instalment_capacity_text })}
          </p>
        )}
        {view.not_counted.map((n) => (
          <p
            key={n.key}
            className="text-[12px] text-muted-foreground"
            data-testid="lap-income-not-counted"
          >
            {t("lap.income.combined.notCounted", { name: n.name, reason: n.reason })}
          </p>
        ))}
      </div>
    </Panel>
  );
}

/** The Income part: the combined figure, then a card per applicant; a choice opens its box. */
function IncomePart({ caseId }: { caseId: string }) {
  const query = useLapIncome(caseId);
  const canChoose = useCan("review.decide");
  const [target, setTarget] = useState<IncomeTarget | null>(null);
  return (
    <div className="space-y-3" data-testid="lap-income">
      <div>
        <h3 className="text-[14px] font-semibold text-foreground">{t("lap.income.title")}</h3>
        <p className="mt-0.5 text-[12px] text-muted-foreground">{t("lap.income.purpose")}</p>
      </div>
      <QueryView
        query={query}
        loading={<LoadingBlock rows={4} />}
        compact
        isEmpty={(view) => !hasApplicants(view)}
        empty={{
          title: t("lap.income.empty.title"),
          description: t("lap.income.empty.description"),
        }}
      >
        {(view) => (
          <>
            <Combined view={view} />
            {view.applicants.map((a) => (
              <LapIncomeCard
                key={a.key}
                caseId={caseId}
                applicant={a}
                canChoose={canChoose}
                onChoose={setTarget}
              />
            ))}
            {target && (
              <LapIncomeDialog caseId={caseId} target={target} onClose={() => setTarget(null)} />
            )}
          </>
        )}
      </QueryView>
    </div>
  );
}

/** The section: its heading, then its parts. Only a loan against property case shows it. */
export function LapFinancialsSection({ caseId }: { caseId: string }) {
  return (
    <section
      id={LAP_FINANCIALS_SECTION_ID}
      aria-labelledby={HEADING_ID}
      className="min-w-0 scroll-mt-4 space-y-3"
      data-testid="lap-financials"
    >
      <header className="border-b border-border pb-2">
        <h2
          id={HEADING_ID}
          tabIndex={-1}
          className="rounded-sm text-[16px] font-semibold tracking-tight text-foreground focus:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          {t("lap.financials.title")}
        </h2>
        <p className="mt-0.5 text-[12px] text-muted-foreground">{t("lap.financials.purpose")}</p>
      </header>
      <IncomePart caseId={caseId} />
    </section>
  );
}
