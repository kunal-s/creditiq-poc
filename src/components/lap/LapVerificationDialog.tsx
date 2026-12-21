// Test ids: verification-dialog (data-id), verification-field-status, verification-field-vendor,
// verification-field-initiated, verification-field-received, verification-field-outcome,
// verification-outcome-locked, verification-field-remarks, verification-field-document,
// verification-reason, verification-error, verification-save, verification-cancel.
import { useId, useState, type ReactNode } from "react";
import type { LapVerifications, LapVerificationTask } from "@/api/types";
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
  REASON_MAX_CHARS,
  REASON_MIN_CHARS,
  REMARKS_MAX_CHARS,
  VENDOR_MAX_CHARS,
  allowsOutcome,
  changedValues,
  documentName,
  draftOf,
  labelOf,
  outcomesOf,
  taskName,
  useChangeLapVerification,
  type VerificationDraft,
} from "@/domain/lapVerifications";
import { cn } from "@/lib/utils";
import { inputClass } from "./LapFieldInput";

const areaClass =
  "mt-1 w-full resize-none rounded border border-border bg-surface p-2.5 text-[13px] text-foreground outline-none focus:border-primary/60 focus:ring-1 focus:ring-ring";

/** A labelled control of the box. */
function Field({
  id,
  label,
  wide,
  testId,
  children,
}: {
  id: string;
  label: string;
  wide?: boolean;
  testId: string;
  children: ReactNode;
}) {
  return (
    <div className={cn("min-w-0", wide && "sm:col-span-2")} data-testid={testId}>
      <label htmlFor={id} className="field-label block">
        {label}
      </label>
      {children}
    </div>
  );
}

/** The box that updates one verification: its status, vendor, dates, outcome, remarks and the report
 * on the appraisal it is linked to, with a reason kept with the change. Only what changed is sent;
 * the engine checks it against its configuration and its refusal is shown here, with the
 * verification left as it was. An outcome is recorded once the report is received. */
export function LapVerificationDialog({
  caseId,
  view,
  task,
  onClose,
}: {
  caseId: string;
  view: LapVerifications;
  task: LapVerificationTask;
  onClose: () => void;
}) {
  const base = useId();
  const [draft, setDraft] = useState<VerificationDraft>(() => draftOf(task));
  const [reason, setReason] = useState("");
  const change = useChangeLapVerification(caseId);
  const name = taskName(view, task);
  const outcomeOpen = allowsOutcome(view, draft.status);
  const values = changedValues(task, draft);
  const nothing = Object.keys(values).length === 0;
  const shortReason = reason.trim().length < REASON_MIN_CHARS;
  const blocked = nothing
    ? t("lap.verifications.dialog.nothingChanged")
    : shortReason
      ? t("lap.verifications.dialog.reasonShort", { n: REASON_MIN_CHARS })
      : undefined;

  // The report received for this check, offered to be linked (L-15.4): linking it also moves a check
  // not yet at "report received" to that status.
  const offeredReport = task.document_id ? undefined : task.reports[0];
  const linkReport = (documentId: string) =>
    setDraft((d) => ({
      ...d,
      document_id: documentId,
      status: allowsOutcome(view, d.status) ? d.status : view.outcome_from,
    }));

  const set = (field: keyof VerificationDraft, value: string) => {
    setDraft((d) => {
      const next = { ...d, [field]: value };
      // A status before the report carries no outcome: it is cleared with the change.
      return field === "status" && !allowsOutcome(view, value) ? { ...next, outcome: "" } : next;
    });
    if (change.isError) change.reset();
  };
  const submit = () =>
    change.mutate(
      { taskId: task.id, change: { ...values, reason: reason.trim() } },
      { onSuccess: onClose },
    );
  const id = (field: string) => `${base}-${field}`;

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        className="max-h-[90vh] max-w-2xl overflow-y-auto"
        data-testid="verification-dialog"
        data-id={task.id}
      >
        <DialogHeader>
          <DialogTitle>{t("lap.verifications.dialog.title", { check: name })}</DialogTitle>
          <DialogDescription>
            {task.scope_label ? `${task.scope_label} · ` : ""}
            {t("lap.verifications.dialog.help")}
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-x-3 gap-y-2.5 sm:grid-cols-2">
          <Field
            id={id("status")}
            label={t("lap.verifications.dialog.status")}
            testId="verification-field-status"
          >
            <select
              id={id("status")}
              className={inputClass}
              value={draft.status}
              onChange={(e) => set("status", e.target.value)}
            >
              {view.statuses.map((s) => (
                <option key={s.id} value={s.id}>
                  {labelOf(view.statuses, s.id)}
                </option>
              ))}
            </select>
          </Field>
          <Field
            id={id("vendor")}
            label={t("lap.verifications.dialog.vendor")}
            testId="verification-field-vendor"
          >
            <input
              id={id("vendor")}
              className={inputClass}
              maxLength={VENDOR_MAX_CHARS}
              value={draft.vendor}
              onChange={(e) => set("vendor", e.target.value)}
            />
          </Field>
          <Field
            id={id("initiated")}
            label={t("lap.verifications.dialog.initiated")}
            testId="verification-field-initiated"
          >
            <input
              id={id("initiated")}
              type="date"
              className={cn(inputClass, "tabular")}
              value={draft.date_initiated}
              onChange={(e) => set("date_initiated", e.target.value)}
            />
          </Field>
          <Field
            id={id("received")}
            label={t("lap.verifications.dialog.received")}
            testId="verification-field-received"
          >
            <input
              id={id("received")}
              type="date"
              className={cn(inputClass, "tabular")}
              value={draft.date_report_received}
              onChange={(e) => set("date_report_received", e.target.value)}
            />
          </Field>
          <Field
            id={id("outcome")}
            label={t("lap.verifications.dialog.outcome")}
            testId="verification-field-outcome"
          >
            <select
              id={id("outcome")}
              className={cn(inputClass, "disabled:cursor-not-allowed disabled:bg-surface-muted")}
              value={draft.outcome}
              disabled={!outcomeOpen}
              title={outcomeOpen ? undefined : t("lap.verifications.dialog.outcomeLocked")}
              aria-describedby={outcomeOpen ? undefined : id("outcome-locked")}
              onChange={(e) => set("outcome", e.target.value)}
            >
              <option value="">{t("lap.verifications.dialog.noOutcome")}</option>
              {outcomesOf(view, task.kind).map((o) => (
                <option key={o.id} value={o.id}>
                  {labelOf(view.outcomes, o.id)}
                </option>
              ))}
            </select>
            {task.outcome_read && !task.outcome && (
              <p
                className="mt-1 text-[11.5px] text-muted-foreground"
                data-testid="verification-outcome-read"
                data-outcome={task.outcome_read}
              >
                {t("lap.verifications.dialog.readNote", {
                  outcome: labelOf(view.outcomes, task.outcome_read),
                })}
              </p>
            )}
            {!outcomeOpen && (
              <p
                id={id("outcome-locked")}
                className="mt-1 text-[11.5px] text-muted-foreground"
                data-testid="verification-outcome-locked"
              >
                {t("lap.verifications.dialog.outcomeLocked")}
              </p>
            )}
          </Field>
          <Field
            id={id("document")}
            label={t("lap.verifications.dialog.document")}
            testId="verification-field-document"
          >
            <select
              id={id("document")}
              className={inputClass}
              value={draft.document_id}
              onChange={(e) => set("document_id", e.target.value)}
            >
              <option value="">{t("lap.verifications.dialog.noDocument")}</option>
              {task.reports.length > 0 && (
                <optgroup label={t("lap.verifications.dialog.onFile")}>
                  {view.documents
                    .filter((d) => task.reports.includes(d.id))
                    .map((d) => (
                      <option key={d.id} value={d.id}>
                        {documentName(view, d.id)}
                      </option>
                    ))}
                </optgroup>
              )}
              <optgroup label={t("lap.verifications.dialog.otherDocuments")}>
                {view.documents
                  .filter((d) => !task.reports.includes(d.id))
                  .map((d) => (
                    <option key={d.id} value={d.id}>
                      {documentName(view, d.id)}
                    </option>
                  ))}
              </optgroup>
            </select>
            {offeredReport && draft.document_id !== offeredReport && (
              <button
                type="button"
                data-testid="verification-link-report"
                onClick={() => linkReport(offeredReport)}
                className="mt-1 text-left text-[12px] font-medium text-primary hover:underline"
              >
                {t("lap.verifications.dialog.linkReport", {
                  file: documentName(view, offeredReport),
                })}
              </button>
            )}
          </Field>
          <Field
            id={id("remarks")}
            label={t("lap.verifications.dialog.remarks")}
            wide
            testId="verification-field-remarks"
          >
            <textarea
              id={id("remarks")}
              className={areaClass}
              rows={3}
              maxLength={REMARKS_MAX_CHARS}
              value={draft.remarks}
              onChange={(e) => set("remarks", e.target.value)}
            />
          </Field>
          <Field
            id={id("reason")}
            label={t("lap.verifications.dialog.reason")}
            wide
            testId="verification-field-reason"
          >
            <textarea
              id={id("reason")}
              className={areaClass}
              rows={2}
              maxLength={REASON_MAX_CHARS}
              value={reason}
              data-testid="verification-reason"
              onChange={(e) => {
                setReason(e.target.value);
                if (change.isError) change.reset();
              }}
            />
          </Field>
        </div>

        {change.isError && (
          <div
            role="alert"
            className="rounded border border-destructive/25 bg-critical-soft/60 px-3 py-2 text-[12.5px] text-critical-text"
            data-testid="verification-error"
          >
            {engineWords(change.error) ?? t("lap.verifications.dialog.failed")}
          </div>
        )}

        <DialogFooter>
          <button
            type="button"
            onClick={onClose}
            data-testid="verification-cancel"
            className="inline-flex h-9 items-center rounded border border-border bg-surface px-3.5 text-[13px] font-medium text-foreground hover:bg-muted"
          >
            {t("lap.verifications.dialog.cancel")}
          </button>
          <button
            type="button"
            disabled={blocked !== undefined || change.isPending}
            title={blocked}
            onClick={submit}
            data-testid="verification-save"
            className="inline-flex h-9 items-center rounded bg-primary px-3.5 text-[13px] font-medium text-primary-foreground hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {change.isPending
              ? t("lap.verifications.dialog.saving")
              : t("lap.verifications.dialog.save")}
          </button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
