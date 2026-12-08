// Test ids: draft-save (the save control), save-draft, draft-error; drafts-panel, drafts-toggle,
// draft-list, draft-row (data-id), open-draft, confirm-open-draft, delete-draft,
// confirm-delete-draft, keep-draft, drafts-empty.
import { useState } from "react";
import { Panel } from "@/components/common/Panel";
import { ErrorState, LoadingBlock } from "@/components/common/States";
import { t } from "@/config/terminology";
import { formatDate, formatInr } from "@/domain/cases";
import { useDeleteLapDraft, useLapDrafts } from "@/domain/lapDrafts";
import { cn } from "@/lib/utils";

const BUTTON =
  "inline-flex h-8 items-center rounded border px-2.5 text-[12px] font-medium disabled:opacity-50";
const NEUTRAL = "border-border bg-surface text-foreground hover:bg-muted";

/** Beside Create: save the form as a draft (L-02.4), or update the draft it was opened from. A
 * draft has no appraisal number, no checklist and no files, and the line before the button says
 * so. */
export function LapDraftSave({
  editing,
  saving,
  failed,
  onSave,
}: {
  /** The id of the draft the form was opened from or last saved as, if any. */
  editing: string | null;
  saving: boolean;
  failed: boolean;
  onSave: () => void;
}) {
  return (
    <div className="flex flex-wrap items-center justify-end gap-2" data-testid="draft-save">
      <span className="text-[11.5px] text-muted-foreground">{t("lap.draft.filesNote")}</span>
      <button
        type="button"
        data-testid="save-draft"
        disabled={saving}
        onClick={onSave}
        className="h-9 rounded border border-border bg-surface px-3 text-[12.5px] font-medium text-foreground hover:bg-muted disabled:opacity-50"
      >
        {saving ? t("lap.draft.saving") : editing ? t("lap.draft.update") : t("lap.draft.save")}
      </button>
      {failed && (
        <p
          className="basis-full text-right text-[12px] text-critical-text"
          role="alert"
          data-testid="draft-error"
        >
          {t("lap.draft.failed")}
        </p>
      )}
    </div>
  );
}

/** This person's saved forms, folded under one line so the form does not move when they load:
 * open one onto the form, or delete one. Opening onto a form with something on it, and deleting,
 * ask first. */
export function LapDraftsPanel({
  editing,
  pristine,
  onOpen,
  onDeleted,
}: {
  editing: string | null;
  /** Whether the form is as it opened: opening a draft then needs no confirmation. */
  pristine: boolean;
  onOpen: (id: string) => void;
  onDeleted: (id: string) => void;
}) {
  const drafts = useLapDrafts();
  const remove = useDeleteLapDraft();
  const [asking, setAsking] = useState<{ id: string; what: "open" | "delete" } | null>(null);
  const [expanded, setExpanded] = useState(false);

  return (
    <Panel
      title={t("lap.draft.title")}
      subtitle={t("lap.draft.help")}
      testId="drafts-panel"
      action={
        <button
          type="button"
          data-testid="drafts-toggle"
          aria-expanded={expanded}
          onClick={() => setExpanded((v) => !v)}
          className={cn(BUTTON, NEUTRAL)}
        >
          {expanded ? t("lap.draft.hide") : t("lap.draft.show", { n: drafts.data?.length ?? 0 })}
        </button>
      }
    >
      {expanded && (
        <div className="space-y-3 px-4 py-3">
          {drafts.isPending && <LoadingBlock rows={1} />}
          {drafts.isError && <ErrorState error={drafts.error} compact />}
          {drafts.data && drafts.data.length === 0 && (
            <p className="text-[12.5px] text-muted-foreground" data-testid="drafts-empty">
              {t("lap.draft.empty")}
            </p>
          )}
          {drafts.data && drafts.data.length > 0 && (
            <ul
              className="divide-y divide-border rounded border border-border"
              data-testid="draft-list"
            >
              {drafts.data.map((d) => (
                <li
                  key={d.id}
                  data-testid="draft-row"
                  data-id={d.id}
                  className="space-y-1.5 px-3 py-2 text-[12.5px]"
                >
                  <div className="min-w-0">
                    <p className="break-words font-medium text-foreground">
                      {d.title || t("lap.draft.untitled")}
                      {d.id === editing && (
                        <span className="ml-1.5 text-[11.5px] font-normal text-muted-foreground">
                          {t("lap.draft.editing")}
                        </span>
                      )}
                    </p>
                    <p className="tabular text-[11.5px] text-muted-foreground">
                      {[
                        d.amount_inr != null ? formatInr(d.amount_inr) : null,
                        t("lap.draft.updated", { when: formatDate(d.updated_at) }),
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                  </div>
                  {asking?.id === d.id && asking.what === "open" && (
                    <div className="space-y-1.5">
                      <p className="text-[12px] text-muted-foreground">
                        {t("lap.draft.replaceNote")}
                      </p>
                      <div className="flex flex-wrap gap-1.5">
                        <button
                          type="button"
                          data-testid="confirm-open-draft"
                          onClick={() => {
                            setAsking(null);
                            onOpen(d.id);
                          }}
                          className={cn(
                            BUTTON,
                            "border-primary bg-primary text-primary-foreground",
                          )}
                        >
                          {t("lap.draft.openReplace")}
                        </button>
                        <button
                          type="button"
                          onClick={() => setAsking(null)}
                          className={cn(BUTTON, NEUTRAL)}
                        >
                          {t("lap.draft.keep")}
                        </button>
                      </div>
                    </div>
                  )}
                  {asking?.id === d.id && asking.what === "delete" && (
                    <div className="space-y-1.5">
                      <p className="text-[12px] text-muted-foreground">
                        {t("lap.draft.deleteSure")}
                      </p>
                      <div className="flex flex-wrap gap-1.5">
                        <button
                          type="button"
                          data-testid="confirm-delete-draft"
                          disabled={remove.isPending}
                          onClick={() =>
                            remove.mutate(d.id, {
                              onSuccess: () => {
                                setAsking(null);
                                onDeleted(d.id);
                              },
                            })
                          }
                          className={cn(
                            BUTTON,
                            "border-destructive/40 bg-surface text-critical-text hover:bg-critical-soft/60",
                          )}
                        >
                          {t("lap.draft.deleteYes")}
                        </button>
                        <button
                          type="button"
                          data-testid="keep-draft"
                          onClick={() => setAsking(null)}
                          className={cn(BUTTON, NEUTRAL)}
                        >
                          {t("lap.draft.keep")}
                        </button>
                      </div>
                    </div>
                  )}
                  {asking?.id !== d.id && (
                    <div className="flex flex-wrap gap-1.5">
                      <button
                        type="button"
                        data-testid="open-draft"
                        onClick={() =>
                          pristine ? onOpen(d.id) : setAsking({ id: d.id, what: "open" })
                        }
                        className={cn(BUTTON, NEUTRAL)}
                      >
                        {t("lap.draft.open")}
                      </button>
                      <button
                        type="button"
                        data-testid="delete-draft"
                        onClick={() => setAsking({ id: d.id, what: "delete" })}
                        className={cn(BUTTON, NEUTRAL)}
                      >
                        {t("lap.draft.delete")}
                      </button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </Panel>
  );
}
