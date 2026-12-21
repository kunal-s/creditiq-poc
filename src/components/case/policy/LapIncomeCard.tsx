// One applicant's income on the Financials and Policy step of a loan against property case (FRD L-20):
// every program the engine worked out for them, with its monthly figure and how it is worked out; the
// program applied (chosen, or proposed until someone chooses) with who chose it and why; the other
// income, each line included or left out; and the applicant's eligible monthly income. A choice is sent
// to the engine with its reason (LapIncomeDialog); a role that cannot choose sees why.
//
// Test ids: lap-income-applicant (data-key, data-applied, data-chosen), lap-income-choose,
// lap-income-choice-note, lap-income-program (data-program, data-status, data-applied),
// lap-income-program-monthly, lap-income-missing, lap-income-other (data-line, data-included),
// lap-income-line-change, lap-income-line-note, lap-income-applicant-monthly (see LapIncomeWorking.tsx).
import type { ReactNode } from "react";
import type { LapApplicantIncome, LapIncomeProgram, LapOtherIncomeLine } from "@/api/types";
import { Details } from "@/components/common/Details";
import { Chip, Panel } from "@/components/common/Panel";
import { t } from "@/config/terminology";
import { formatDate } from "@/domain/cases";
import { NOT_CONSIDERED } from "@/domain/lapIncome";
import { cn } from "@/lib/utils";
import type { IncomeTarget } from "./LapIncomeDialog";
import { LapIncomeWorking } from "./LapIncomeWorking";

const actionClass =
  "inline-flex h-8 items-center rounded border border-border bg-surface px-3 text-[12.5px] font-medium text-primary hover:bg-muted disabled:cursor-not-allowed disabled:text-muted-foreground disabled:hover:bg-surface";

/** A program's row (or an other-income line's): its name and chips, its monthly figure, what is
 * missing, and its working behind a disclosure. */
function ProgramRow({
  caseId,
  program,
  chips,
  amount,
  testId,
  data,
  children,
}: {
  caseId: string;
  program: LapIncomeProgram;
  chips: ReactNode;
  amount: string;
  testId: string;
  data: Record<string, string | boolean>;
  children?: ReactNode;
}) {
  const shown = Object.fromEntries(Object.entries(data).map(([k, v]) => [`data-${k}`, String(v)]));
  return (
    <li className="space-y-1.5 px-4 py-3" data-testid={testId} {...shown}>
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[13px] font-medium text-foreground">{program.label}</span>
            {chips}
          </div>
          <p className="mt-0.5 text-[11.5px] text-muted-foreground">{program.formula}</p>
        </div>
        <span
          className={cn(
            "tabular ml-auto text-right text-[13px] font-semibold",
            program.monthly === null || program.monthly === undefined
              ? "font-normal text-muted-foreground"
              : "text-foreground",
          )}
          data-testid="lap-income-program-monthly"
        >
          {amount}
        </span>
      </div>
      {program.missing.length > 0 && (
        <p className="text-[12px] text-flag-foreground" data-testid="lap-income-missing">
          {t("lap.income.missingLead", { items: program.missing.join("; ") })}
        </p>
      )}
      {program.awaiting.length > 0 && (
        <p className="text-[12px] text-info">
          {t("lap.income.awaitingLead", { items: program.awaiting.join("; ") })}
        </p>
      )}
      {children}
      {(program.figures.length > 0 || program.factors.length > 0 || program.notes.length > 0) && (
        <div className="flex flex-wrap">
          <Details variant="inline" title={t("lap.income.working.open")}>
            <LapIncomeWorking caseId={caseId} program={program} />
          </Details>
        </div>
      )}
    </li>
  );
}

function programAmount(program: LapIncomeProgram): string {
  if (!program.monthly_text) return t("lap.income.notWorked");
  return program.measure === "instalment_capacity"
    ? t("lap.income.capacity", { amount: program.monthly_text })
    : program.monthly_text;
}

/** Who chose the program, when and why; or that it is the engine's proposal. */
function ChoiceNote({ applicant }: { applicant: LapApplicantIncome }) {
  const choice = applicant.choice;
  const words = choice
    ? t("lap.income.choice.chosenNote", {
        by: choice.by,
        at: formatDate(choice.at),
        reason: choice.reason,
      })
    : applicant.proposed
      ? t("lap.income.choice.proposedNote")
      : t("lap.income.applicant.noProgram");
  return (
    <p className="px-4 py-2 text-[12px] text-muted-foreground" data-testid="lap-income-choice-note">
      {words}
    </p>
  );
}

function OtherLine({
  caseId,
  applicant,
  line,
  canChoose,
  onChoose,
}: {
  caseId: string;
  applicant: LapApplicantIncome;
  line: LapOtherIncomeLine;
  canChoose: boolean;
  onChoose: (target: IncomeTarget) => void;
}) {
  const note = line.choice
    ? t("lap.income.choice.chosenNote", {
        by: line.choice.by,
        at: formatDate(line.choice.at),
        reason: line.choice.reason,
      })
    : line.included
      ? t("lap.income.choice.lineProposedIn")
      : t("lap.income.choice.lineProposedOut");
  const chips = (
    <>
      <Chip tone={line.included ? "primary" : "muted"}>
        {line.included ? t("lap.income.status.included") : t("lap.income.status.excluded")}
      </Chip>
      {line.proposed && <Chip tone="info">{t("lap.income.status.proposed")}</Chip>}
      {line.declared && <Chip tone="muted">{t("lap.income.otherIncome.declared")}</Chip>}
      {line.program.status !== "computed" && (
        <Chip tone="flag">{t("lap.income.status.incomplete")}</Chip>
      )}
    </>
  );
  return (
    <ProgramRow
      caseId={caseId}
      program={line.program}
      chips={chips}
      amount={line.counted_text ?? programAmount(line.program)}
      testId="lap-income-other"
      data={{ line: line.program.id, included: line.included }}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="min-w-0 text-[12px] text-muted-foreground" data-testid="lap-income-line-note">
          {note}
        </p>
        <button
          type="button"
          className={actionClass}
          disabled={!canChoose}
          title={canChoose ? undefined : t("lap.income.choice.notAllowed")}
          onClick={() => onChoose({ kind: "line", applicant, line })}
          data-testid="lap-income-line-change"
        >
          {t("lap.income.choice.change")}
        </button>
      </div>
    </ProgramRow>
  );
}

/** One applicant's card. */
export function LapIncomeCard({
  caseId,
  applicant,
  canChoose,
  onChoose,
}: {
  caseId: string;
  applicant: LapApplicantIncome;
  canChoose: boolean;
  onChoose: (target: IncomeTarget) => void;
}) {
  const aside = applicant.applied === NOT_CONSIDERED;
  return (
    <div
      data-testid="lap-income-applicant"
      data-key={applicant.key}
      data-applied={applicant.applied ?? ""}
      data-chosen={applicant.chosen}
    >
      <Panel
        title={t("lap.income.applicant.heading", {
          name: applicant.name,
          role: applicant.role_label,
        })}
        subtitle={applicant.profile_label ?? undefined}
        action={
          <button
            type="button"
            className={actionClass}
            disabled={!canChoose}
            title={canChoose ? undefined : t("lap.income.choice.notAllowed")}
            onClick={() => onChoose({ kind: "program", applicant })}
            data-testid="lap-income-choose"
          >
            {t("lap.income.choice.choose")}
          </button>
        }
      >
        <ul className="divide-y divide-border/70">
          {applicant.programs.map((p) => (
            <ProgramRow
              key={p.id}
              caseId={caseId}
              program={p}
              amount={programAmount(p)}
              testId="lap-income-program"
              data={{ program: p.id, status: p.status, applied: p.id === applicant.applied }}
              chips={
                <>
                  {p.id === applicant.applied && (
                    <Chip tone="primary">
                      {applicant.chosen
                        ? t("lap.income.status.applied")
                        : t("lap.income.status.proposed")}
                    </Chip>
                  )}
                  {p.status !== "computed" && (
                    <Chip tone="flag">{t("lap.income.status.incomplete")}</Chip>
                  )}
                </>
              }
            />
          ))}
          {aside && (
            <li className="px-4 py-3 text-[13px]" data-testid="lap-income-not-considered">
              <Chip tone="primary">{t("lap.income.notConsidered")}</Chip>
            </li>
          )}
        </ul>
        <div className="border-t border-border/70">
          <ChoiceNote applicant={applicant} />
        </div>
        {applicant.other_income.length > 0 && (
          <div className="border-t border-border">
            <h4 className="field-label px-4 pt-2.5">{t("lap.income.otherIncome.title")}</h4>
            <ul className="divide-y divide-border/70">
              {applicant.other_income.map((line) => (
                <OtherLine
                  key={line.program.id}
                  caseId={caseId}
                  applicant={applicant}
                  line={line}
                  canChoose={canChoose}
                  onChoose={onChoose}
                />
              ))}
            </ul>
          </div>
        )}
        <div className="flex flex-wrap items-baseline justify-between gap-2 border-t border-border bg-surface-muted/50 px-4 py-2.5">
          <span className="field-label">{t("lap.income.applicant.monthly")}</span>
          <span
            className="tabular text-[14px] font-semibold text-foreground"
            data-testid="lap-income-applicant-monthly"
          >
            {applicant.monthly_text ?? t("lap.income.notWorked")}
          </span>
        </div>
      </Panel>
    </div>
  );
}
