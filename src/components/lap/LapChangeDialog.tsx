// Test ids: lap-edit-dialog (data-kind), lap-edit-fields, lap-edit-reason, lap-edit-error,
// lap-edit-save, lap-edit-cancel.
import { useState } from "react";
import type { LapCaseDetail, LapForm, LapSection } from "@/api/types";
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
  fieldLabel,
  isMainRole,
  optionsFor,
  visible,
  MAIN_ROLE,
  type FormValue,
  type Values,
} from "@/domain/lap";
import {
  changeRefusal,
  cleanValues,
  rowName,
  stillNeeded,
  useChangeLapCase,
  type ChangeTarget,
  type LapChange,
} from "@/domain/lapEdit";
import { cn } from "@/lib/utils";
import { LapFieldInput, WIDE_KINDS } from "./LapFieldInput";

const areaClass =
  "mt-1 w-full resize-none rounded border border-border bg-surface p-2.5 text-[13px] text-foreground outline-none focus:border-primary/60 focus:ring-1 focus:ring-ring";
const REASON_MAX_CHARS = 500;

function sectionOf(form: LapForm, target: ChangeTarget): LapSection | undefined {
  const id =
    target.kind === "loan" ? "loan" : target.kind === "property" ? "properties" : "applicants";
  return form.sections.find((s) => s.id === id);
}

/** The position of the row the change is about, which the form's conditions read ("first" or "others"). */
function positionOf(lap: LapCaseDetail, target: ChangeTarget): number {
  if (target.kind === "add") return lap.applicants.length;
  if (target.kind === "applicant" || target.kind === "remove")
    return lap.applicants.findIndex((a) => a.key === target.row.key);
  if (target.kind === "property") return lap.properties.findIndex((p) => p.key === target.row.key);
  return 0;
}

function startValues(lap: LapCaseDetail, target: ChangeTarget): Values {
  if (target.kind === "applicant" || target.kind === "property") return { ...target.row.values };
  if (target.kind === "loan") return { ...lap.loan };
  return {};
}

/** The box that changes a case after it was created: the same fields the form had for this row,
 * shown by the same conditions, and a reason that is kept with the change. The engine checks the
 * change as it checks the form, and its refusal is listed here with the case left as it was. */
export function LapChangeDialog({
  caseId,
  lap,
  form,
  target,
  onClose,
}: {
  caseId: string;
  lap: LapCaseDetail;
  form: LapForm;
  target: ChangeTarget;
  onClose: () => void;
}) {
  const section = sectionOf(form, target);
  const index = positionOf(lap, target);
  const [values, setValues] = useState<Values>(() => startValues(lap, target));
  const [reason, setReason] = useState("");
  const change = useChangeLapCase(caseId);
  const removing = target.kind === "remove";
  const needed = section && !removing ? stillNeeded(section, values, index) : [];
  const ready = reason.trim() !== "" && needed.length === 0;
  const name = rowName(target);
  const refused = change.isError ? changeRefusal(change.error) : null;
  const owners = lap.applicants.map((a) => ({ key: a.key, label: a.name }));

  const set = (field: string, value: FormValue) => {
    setValues((v) => ({ ...v, [field]: value }));
    if (change.isError) change.reset();
  };
  const request = (): LapChange => {
    const given = section ? cleanValues(section, values, index) : {};
    const why = reason.trim();
    switch (target.kind) {
      case "applicant":
        return { kind: "applicant", key: target.row.key, values: given, reason: why };
      case "add":
        return { kind: "add", values: given, reason: why };
      case "remove":
        return { kind: "remove", key: target.row.key, reason: why };
      case "property":
        return { kind: "property", key: target.row.key, values: given, reason: why };
      case "loan":
        return { kind: "loan", values: given, reason: why };
    }
  };
  const submit = () => change.mutate(request(), { onSuccess: onClose });
  const title =
    target.kind === "add"
      ? t("lap.edit.title.add")
      : target.kind === "loan"
        ? t("lap.edit.title.loan")
        : t(`lap.edit.title.${target.kind}`, { row: name });
  const save =
    target.kind === "add"
      ? t("lap.edit.saveAdd")
      : removing
        ? t("lap.edit.saveRemove")
        : t("lap.edit.save");

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        className="max-h-[90vh] max-w-2xl overflow-y-auto"
        data-testid="lap-edit-dialog"
        data-kind={target.kind}
      >
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>
            {removing ? t("lap.edit.removeHelp", { name }) : t("lap.edit.reasonHelp")}
          </DialogDescription>
        </DialogHeader>

        {section && !removing && (
          <div
            className="grid gap-x-3 gap-y-2.5 @container sm:grid-cols-2"
            data-testid="lap-edit-fields"
          >
            {section.fields
              .filter((field) => visible(section, field, values, index))
              .map((field) => (
                <div
                  key={field.id}
                  className={cn("min-w-0", WIDE_KINDS.has(field.kind) && "sm:col-span-2")}
                >
                  <LapFieldInput
                    field={field}
                    value={values[field.id]}
                    options={optionsFor(form, section, field, index)}
                    label={
                      name
                        ? t("lap.rowField", { row: name, field: fieldLabel(field.id) })
                        : fieldLabel(field.id)
                    }
                    required={
                      field.required === "all" || (field.required === "first" && index === 0)
                    }
                    fixed={
                      isMainRole(section, field, index, values) && values["role"] === MAIN_ROLE
                    }
                    owners={field.kind === "owners" ? owners : undefined}
                    onChange={(value) => set(field.id, value)}
                  />
                </div>
              ))}
          </div>
        )}

        <label className="block">
          <span className="field-label">{t("lap.edit.reason")}</span>
          <textarea
            className={areaClass}
            rows={2}
            maxLength={REASON_MAX_CHARS}
            value={reason}
            data-testid="lap-edit-reason"
            onChange={(e) => {
              setReason(e.target.value);
              if (change.isError) change.reset();
            }}
          />
        </label>

        {change.isError && (
          <div
            role="alert"
            className="rounded border border-destructive/25 bg-critical-soft/60 px-3 py-2 text-[12.5px] text-critical-text"
            data-testid="lap-edit-error"
          >
            {refused ? (
              <>
                <p className="font-medium">{t("lap.edit.refusedTitle")}</p>
                <ul className="mt-1 list-disc pl-4">
                  {refused.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              </>
            ) : (
              <p>{engineWords(change.error) ?? t("lap.edit.failed")}</p>
            )}
          </div>
        )}

        <DialogFooter>
          <button
            type="button"
            onClick={onClose}
            data-testid="lap-edit-cancel"
            className="inline-flex h-9 items-center rounded border border-border bg-surface px-3.5 text-[13px] font-medium text-foreground hover:bg-muted"
          >
            {t("lap.edit.cancel")}
          </button>
          <button
            type="button"
            disabled={!ready || change.isPending}
            title={reason.trim() === "" ? t("lap.edit.needReason") : undefined}
            onClick={submit}
            data-testid="lap-edit-save"
            className="inline-flex h-9 items-center rounded bg-primary px-3.5 text-[13px] font-medium text-primary-foreground hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {change.isPending ? t("lap.edit.saving") : save}
          </button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
