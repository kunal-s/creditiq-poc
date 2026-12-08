// Test ids: create-panel, create-blockers, still-needed, needed-item (data-path), nothing-needed,
// duplicate-warning, more-duplicates, override-reason, duplicate-blocker, lap-refused,
// refused-item (data-path), create-lap.
import { Link } from "@tanstack/react-router";
import { AlertTriangle, ArrowRight, Check } from "lucide-react";
import type { ReactNode } from "react";
import type { CaseSummary } from "@/api/types";
import { ErrorState } from "@/components/common/States";
import { t } from "@/config/terminology";
import type { Needed, Refusal } from "@/domain/lap";
import { inputClass } from "./LapFieldInput";

/** How many matching appraisals the duplicate warning names; the rest are counted. */
const SHOWN_DUPLICATES = 3;

/** Under the form, as the Create bar of the business banking screen: a matching appraisal found
 * on creating (open it, or create anyway with a reason), the engine's refusal with each value
 * named, then one line with what is still needed, Save as draft (`draftSave`) and Create. Create
 * waits until nothing is still needed. */
export function LapCreatePanel({
  needed,
  duplicates,
  override,
  reason,
  onOverride,
  onReason,
  refusal,
  error,
  creating,
  onCreate,
  draftSave,
}: {
  needed: Needed[];
  duplicates: CaseSummary[];
  override: boolean;
  reason: string;
  onOverride: () => void;
  onReason: (reason: string) => void;
  refusal: Refusal | null;
  /** Any other failure, shown as the designed error state. */
  error: unknown;
  creating: boolean;
  onCreate: () => void;
  /** Save as draft, beside Create. */
  draftSave?: ReactNode;
}) {
  const duplicateBlocked = duplicates.length > 0 && (!override || !reason.trim());
  const blocked = needed.length > 0 || duplicateBlocked;
  return (
    <div className="space-y-2" data-testid="create-panel">
      {duplicates.length > 0 && (
        <Duplicates
          duplicates={duplicates}
          override={override}
          reason={reason}
          onOverride={onOverride}
          onReason={onReason}
        />
      )}

      {refusal && (
        <div
          role="alert"
          className="rounded border border-destructive/30 bg-critical-soft/60 px-4 py-2.5 text-[12.5px]"
          data-testid="lap-refused"
        >
          <p className="font-medium text-critical-text">{t("lap.refused.title")}</p>
          {refusal.items.length > 0 ? (
            <ul className="mt-1 space-y-0.5 text-foreground">
              {refusal.items.map((item) => (
                <li
                  key={`${item.path}-${item.text}`}
                  data-testid="refused-item"
                  data-path={item.path}
                >
                  {item.text}
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1 text-foreground">{refusal.message}</p>
          )}
        </div>
      )}
      {error ? <ErrorState error={error} compact /> : null}

      <div className="flex flex-wrap items-center justify-end gap-2">
        {blocked ? (
          <ul
            className="mr-auto min-w-0 basis-full space-y-0.5 text-[12px] text-flag-foreground @min-[48rem]/main:basis-0 @min-[48rem]/main:flex-1"
            data-testid="create-blockers"
          >
            {needed.length > 0 && (
              <li data-testid="still-needed">
                {t("lap.create.neededLead")}{" "}
                {needed.map((n, i) => (
                  <span key={n.path}>
                    {i > 0 && t("lap.create.neededSeparator")}
                    <span data-testid="needed-item" data-path={n.path}>
                      {n.label}
                    </span>
                  </span>
                ))}
              </li>
            )}
            {duplicateBlocked && (
              <li data-testid="duplicate-blocker">{t("lap.duplicate.blocker")}</li>
            )}
          </ul>
        ) : (
          <p
            className="mr-auto flex items-center gap-1.5 text-[12px] text-positive"
            data-testid="nothing-needed"
          >
            <Check className="size-3.5 shrink-0" aria-hidden />
            {t("lap.create.ready")}
          </p>
        )}
        {draftSave}
        <button
          type="button"
          disabled={blocked || creating}
          title={blocked ? t("lap.create.disabled") : undefined}
          onClick={onCreate}
          data-testid="create-lap"
          className="flex h-9 items-center gap-1.5 rounded bg-primary px-3.5 text-[12.5px] font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40"
        >
          {creating ? t("lap.create.creating") : t("lap.create.button")}
          <ArrowRight className="size-3.5" aria-hidden />
        </button>
      </div>
    </div>
  );
}

/** The warning strip for appraisals that match, as on the business banking screen. */
function Duplicates({
  duplicates,
  override,
  reason,
  onOverride,
  onReason,
}: {
  duplicates: CaseSummary[];
  override: boolean;
  reason: string;
  onOverride: () => void;
  onReason: (reason: string) => void;
}) {
  return (
    <div
      className="rounded border border-flag/40 bg-flag-soft px-4 py-3"
      data-testid="duplicate-warning"
    >
      <div className="flex items-start gap-2 text-[12.5px] text-flag-foreground">
        <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
        <div className="min-w-0 flex-1 space-y-1.5">
          {duplicates.slice(0, SHOWN_DUPLICATES).map((d) => (
            <p key={d.id} className="flex flex-wrap items-center gap-2">
              <span className="min-w-0">
                {t("lap.duplicate.found", { id: d.id, borrower: d.borrower })}
              </span>
              <Link
                to="/appraisals/$caseId"
                params={{ caseId: d.id }}
                className="rounded border border-border bg-surface px-2 py-0.5 text-[12px] font-medium text-foreground hover:bg-muted"
              >
                {t("lap.duplicate.openIt")}
              </Link>
            </p>
          ))}
          {duplicates.length > SHOWN_DUPLICATES && (
            <p data-testid="more-duplicates">
              {t("lap.duplicate.more", { n: duplicates.length - SHOWN_DUPLICATES })}
            </p>
          )}
          {!override && (
            <button
              type="button"
              onClick={onOverride}
              className="rounded border border-border bg-surface px-2 py-0.5 text-[12px] font-medium text-foreground hover:bg-muted"
            >
              {t("lap.duplicate.createAnyway")}
            </button>
          )}
        </div>
      </div>
      {override && (
        <label className="mt-2 block">
          <span className="field-label">{t("lap.duplicate.reason")}</span>
          <input
            className={inputClass}
            value={reason}
            onChange={(e) => onReason(e.target.value)}
            data-testid="override-reason"
          />
        </label>
      )}
    </div>
  );
}
