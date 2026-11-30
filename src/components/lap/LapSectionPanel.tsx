// Test ids: section-<id>, row-<section> (data-row = its number, data-key), row-title,
// remove-row, add-<section>.
import { Plus, X } from "lucide-react";
import type { LapField, LapForm, LapSection } from "@/api/types";
import { Panel } from "@/components/common/Panel";
import { t } from "@/config/terminology";
import {
  addRow,
  fieldLabel,
  isMainRole,
  optionsFor,
  ownerChoices,
  removeApplicant,
  removeRow,
  rowsOf,
  rowTitle,
  setValue,
  visible,
  type LapDraft,
  type Values,
} from "@/domain/lap";
import { markKey } from "@/domain/lapPrefill";
import { cn } from "@/lib/utils";
import { LapFieldInput, WIDE_KINDS } from "./LapFieldInput";

const FIELD_GRID =
  "grid gap-x-3 gap-y-2.5 @min-[30rem]/row:grid-cols-2 @min-[48rem]/row:grid-cols-3 @min-[72rem]/row:grid-cols-4";

/** One section of the form as a panel: the loan's fields in a grid, or a repeating section's rows
 * as cards (applicants, properties) with Add and Remove inside the section's minimum and maximum.
 * The main applicant is always the first card and cannot be removed. Fields appear and disappear
 * as the form's conditions say. */
export function LapSectionPanel({
  form,
  section,
  draft,
  onChange,
  marks,
}: {
  form: LapForm;
  section: LapSection;
  draft: LapDraft;
  onChange: (draft: LapDraft) => void;
  /** The values put on the form from a pasted message, by `markKey`: each is marked as such. */
  marks?: ReadonlySet<string>;
}) {
  const rows = rowsOf(draft, section);
  const help = t(`lap.section.${section.id}.help`, { max: section.max_rows });
  const fields = (values: Values, index: number, rowKey: string | null, where: string | null) => (
    <div className={FIELD_GRID}>
      {section.fields
        .filter((field) => visible(section, field, values, index))
        .map((field) => (
          <div
            key={field.id}
            className={cn("relative min-w-0", WIDE_KINDS.has(field.kind) && "col-span-full")}
            data-from-message={
              marks?.has(markKey(section.id, rowKey, field.id)) ? "true" : undefined
            }
          >
            {marks?.has(markKey(section.id, rowKey, field.id)) && <FromMessage />}
            <LapFieldInput
              field={field}
              value={values[field.id]}
              options={optionsFor(form, section, field, index)}
              label={
                where
                  ? t("lap.rowField", { row: where, field: fieldLabel(field.id) })
                  : fieldLabel(field.id)
              }
              required={isRequired(field, index)}
              fixed={isMainRole(section, field, index, values)}
              owners={field.kind === "owners" ? ownerChoices(draft) : undefined}
              onChange={(value) => onChange(setValue(draft, section.id, rowKey, field.id, value))}
            />
          </div>
        ))}
    </div>
  );

  if (!section.repeating) {
    return (
      <Panel
        title={t(`lap.section.${section.id}.title`)}
        subtitle={help}
        testId={`section-${section.id}`}
      >
        <div className="@container/row px-4 py-3">{fields(draft.loan, 0, null, null)}</div>
      </Panel>
    );
  }

  const remove = (key: string) =>
    onChange(
      section.id === "applicants" ? removeApplicant(draft, key) : removeRow(draft, section.id, key),
    );
  return (
    <Panel
      title={t(`lap.section.${section.id}.title`)}
      subtitle={help}
      testId={`section-${section.id}`}
    >
      <div className="space-y-3 px-4 py-3">
        <ol className="space-y-3">
          {rows.map((row, i) => {
            const title = rowTitle(form, draft, section.id, i);
            // The main applicant stays; any other row goes while the section keeps its minimum.
            const removable =
              rows.length > section.min_rows && !(section.id === "applicants" && i === 0);
            return (
              <li
                key={row.key}
                data-testid={`row-${section.id}`}
                data-row={i + 1}
                data-key={row.key}
                className="@container/row rounded border border-border"
              >
                <div className="flex min-h-9 items-center justify-between gap-2 border-b border-border/70 bg-surface-muted/60 px-3 py-1">
                  <p
                    className="min-w-0 text-[12.5px] font-semibold text-foreground"
                    data-testid="row-title"
                  >
                    {title}
                  </p>
                  {removable && (
                    <button
                      type="button"
                      data-testid="remove-row"
                      aria-label={t("lap.removeRow", { row: title })}
                      onClick={() => remove(row.key)}
                      className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[12px] font-medium text-muted-foreground hover:bg-muted hover:text-foreground"
                    >
                      <X className="size-3.5" aria-hidden />
                      {t("lap.remove")}
                    </button>
                  )}
                </div>
                <div className="px-3 py-2.5">{fields(row.values, i, row.key, title)}</div>
              </li>
            );
          })}
        </ol>
        {rows.length < section.max_rows && (
          <button
            type="button"
            data-testid={`add-${section.id}`}
            onClick={() => onChange(addRow(draft, section.id))}
            className="inline-flex h-8 items-center gap-1.5 rounded border border-border bg-surface px-2.5 text-[12px] font-medium text-foreground hover:bg-muted"
          >
            <Plus className="size-3.5" aria-hidden />
            {t(`lap.add.${section.id}`)}
          </button>
        )}
      </div>
    </Panel>
  );
}

/** A small mark on a field whose value was put on the form from a pasted message; it goes when
 * the value is changed by hand. It sits in the gap above the field, so nothing moves. */
function FromMessage() {
  return (
    <span
      data-testid="from-message"
      title={t("lap.prefill.markHelp")}
      className="pointer-events-none absolute -top-2 right-0 z-10 rounded border border-primary/30 bg-primary/10 px-1 text-[10px] font-medium leading-3.5 text-primary"
    >
      {t("lap.prefill.mark")}
    </span>
  );
}

/** Whether a field must be given on this row: on every row, or on the first only. */
function isRequired(field: LapField, index: number): boolean {
  return field.required === "all" || (field.required === "first" && index === 0);
}
