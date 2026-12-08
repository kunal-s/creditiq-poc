// The boxes the analyst chooses in (FRD L-20.4, L-20.1a): the program applied to one applicant (or
// "income not considered"), and whether one other-income line is included. Each sends nothing until a
// reason is given; the engine keeps the choice with who, when and why, and its refusal is shown here
// with nothing changed.
//
// Test ids: lap-income-dialog (data-applicant, data-target), lap-income-option (data-option,
// data-disabled), lap-income-reason, lap-income-error, lap-income-save, lap-income-cancel.
import { useId, useState } from "react";
import type { LapApplicantIncome, LapOtherIncomeLine } from "@/api/types";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { t } from "@/config/terminology";
import { engineWords } from "@/domain/errors";
import {
  NOT_CONSIDERED,
  REASON_MAX_CHARS,
  REASON_MIN_CHARS,
  canApply,
  reasonGiven,
  useChooseLapIncome,
} from "@/domain/lapIncome";
import { cn } from "@/lib/utils";

const areaClass =
  "mt-1 w-full resize-none rounded border border-border bg-surface p-2.5 text-[13px] text-foreground outline-none focus:border-primary/60 focus:ring-1 focus:ring-ring";
const cancelClass =
  "inline-flex h-9 items-center rounded border border-border bg-surface px-3.5 text-[13px] font-medium text-foreground hover:bg-muted";
const saveClass =
  "inline-flex h-9 items-center rounded bg-primary px-3.5 text-[13px] font-medium text-primary-foreground hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-50";

/** What the box is choosing: the applicant's program, or one of their other-income lines. */
export type IncomeTarget =
  | { kind: "program"; applicant: LapApplicantIncome }
  | { kind: "line"; applicant: LapApplicantIncome; line: LapOtherIncomeLine };

type Option = { id: string; label: string; detail?: string | undefined; disabled: boolean };

function optionsOf(target: IncomeTarget): Option[] {
  if (target.kind === "line")
    return [
      {
        id: "included",
        label: t("lap.income.choice.include"),
        disabled: target.line.program.status !== "computed",
        detail: target.line.program.missing.length
          ? t("lap.income.missingLead", { items: target.line.program.missing.join("; ") })
          : undefined,
      },
      { id: "excluded", label: t("lap.income.choice.exclude"), disabled: false },
    ];
  return [
    ...target.applicant.programs.map((p) => ({
      id: p.id,
      label: p.monthly_text
        ? t("lap.income.choice.option", { program: p.label, amount: p.monthly_text })
        : p.label,
      disabled: !canApply(p),
      detail: p.missing.length
        ? t("lap.income.missingLead", { items: p.missing.join("; ") })
        : undefined,
    })),
    { id: NOT_CONSIDERED, label: t("lap.income.notConsidered"), disabled: false },
  ];
}

function currentOf(target: IncomeTarget): string {
  if (target.kind === "line") return target.line.included ? "included" : "excluded";
  return target.applicant.applied ?? "";
}

/** The box: the options, a reason, and Save. */
export function LapIncomeDialog({
  caseId,
  target,
  onClose,
}: {
  caseId: string;
  target: IncomeTarget;
  onClose: () => void;
}) {
  const base = useId();
  const current = currentOf(target);
  const [picked, setPicked] = useState(current);
  const [reason, setReason] = useState("");
  const choose = useChooseLapIncome(caseId);
  const { applicant } = target;
  const unchanged =
    picked === current && (target.kind === "line" ? !target.line.proposed : applicant.chosen);
  const blocked = !picked
    ? t("lap.income.choice.pick")
    : unchanged
      ? t("lap.income.choice.same")
      : !reasonGiven(reason)
        ? t("lap.income.choice.reasonShort", { n: REASON_MIN_CHARS })
        : undefined;
  const submit = () =>
    choose.mutate(
      {
        applicant: applicant.key,
        choice:
          target.kind === "line"
            ? {
                target: "other_income",
                program: target.line.program.id,
                included: picked === "included",
                reason: reason.trim(),
              }
            : { target: "program", program: picked, reason: reason.trim() },
      },
      { onSuccess: onClose },
    );
  const title =
    target.kind === "line"
      ? t("lap.income.choice.lineTitle", { line: target.line.program.label, name: applicant.name })
      : t("lap.income.choice.dialogTitle", { name: applicant.name });

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        className="max-h-[90vh] max-w-lg overflow-y-auto"
        data-testid="lap-income-dialog"
        data-applicant={applicant.key}
        data-target={target.kind}
      >
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>
            {target.kind === "line"
              ? t("lap.income.choice.lineDescription")
              : t("lap.income.choice.dialogDescription")}
          </DialogDescription>
        </DialogHeader>
        <fieldset className="space-y-1.5">
          <legend className="sr-only">{title}</legend>
          {optionsOf(target).map((o) => (
            <label
              key={o.id}
              className={cn(
                "flex cursor-pointer items-start gap-2 rounded border border-border px-3 py-2 text-[13px]",
                picked === o.id && "border-primary/50 bg-accent",
                o.disabled && "cursor-not-allowed opacity-60",
              )}
              data-testid="lap-income-option"
              data-option={o.id}
              data-disabled={o.disabled}
            >
              <input
                type="radio"
                name={`${base}-option`}
                value={o.id}
                checked={picked === o.id}
                disabled={o.disabled}
                onChange={() => {
                  setPicked(o.id);
                  if (choose.isError) choose.reset();
                }}
                className="mt-0.5 accent-primary"
              />
              <span className="min-w-0">
                <span className="block">{o.label}</span>
                {o.detail && (
                  <span className="block text-[11.5px] text-muted-foreground">{o.detail}</span>
                )}
              </span>
            </label>
          ))}
        </fieldset>
        <div>
          <label htmlFor={`${base}-reason`} className="field-label block">
            {t("lap.income.choice.reason")}
          </label>
          <textarea
            id={`${base}-reason`}
            className={areaClass}
            rows={2}
            maxLength={REASON_MAX_CHARS}
            value={reason}
            data-testid="lap-income-reason"
            onChange={(e) => {
              setReason(e.target.value);
              if (choose.isError) choose.reset();
            }}
          />
        </div>
        {choose.isError && (
          <div
            role="alert"
            className="rounded border border-destructive/25 bg-critical-soft/60 px-3 py-2 text-[12.5px] text-critical-text"
            data-testid="lap-income-error"
          >
            {engineWords(choose.error) ?? t("lap.income.choice.failed")}
          </div>
        )}
        <DialogFooter>
          <button
            type="button"
            onClick={onClose}
            data-testid="lap-income-cancel"
            className={cancelClass}
          >
            {t("lap.income.choice.cancel")}
          </button>
          <button
            type="button"
            disabled={blocked !== undefined || choose.isPending}
            title={blocked}
            onClick={submit}
            data-testid="lap-income-save"
            className={saveClass}
          >
            {choose.isPending ? t("lap.income.choice.saving") : t("lap.income.choice.save")}
          </button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
