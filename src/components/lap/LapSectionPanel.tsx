// Test ids: section-<id>, row-<section> (data-row = its number, data-key), row-title,
// remove-row, add-<section>, from-message.
import { Plus, X } from "lucide-react";
import type { LapField, LapForm, LapSection } from "@/api/types";
import { Chip } from "@/components/common/Panel";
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

/** Where each field sits in the two-column grid of cells: a wide field, or one with no partner
 * beside it, takes the whole line, so no cell is left half empty. */
type Span = "full" | "left" | "right";
function spans(fields: LapField[]): Span[] {
  const out: Span[] = [];
  let open = -1;
  fields.forEach((field, i) => {
    if (WIDE_KINDS.has(field.kind)) {
      if (open >= 0) out[open] = "full";
      open = -1;
      out[i] = "full";
    } else if (open >= 0) {
      out[open] = "left";
      out[i] = "right";
      open = -1;
    } else {
      open = i;
      out[i] = "full";
    }
  });
  return out;
}

/** One section of the form inside the application panel, as the groups of the business banking
 * screen: a strip with its name, then its fields as cells. A repeating section's rows
 * (applicants, properties) each have a header with the row's title and Remove, inside the
 * section's minimum and maximum. The main applicant is always the first row and cannot be
 * removed. Fields appear and disappear as the form's conditions say. */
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
  const cells = (values: Values, index: number, rowKey: string | null, where: string | null) => {
    const shown = section.fields.filter((field) => visible(section, field, values, index));
    const span = spans(shown);
    return (
      <ul className="grid @min-[30rem]/fields:grid-cols-2">
        {shown.map((field, i) => {
          const marked = marks?.has(markKey(section.id, rowKey, field.id)) ?? false;
          return (
            <li
              key={field.id}
              className={cn(
                "min-w-0 border-b border-border px-4 py-2.5",
                span[i] === "full" && "@min-[30rem]/fields:col-span-2",
                span[i] === "left" && "@min-[30rem]/fields:border-r",
              )}
              data-from-message={marked ? "true" : undefined}
            >
              <LapFieldInput
                variant="cell"
                aside={marked ? <FromMessage /> : null}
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
            </li>
          );
        })}
      </ul>
    );
  };

  const strip = (
    <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 border-b border-border bg-surface-muted/60 px-4 py-1.5">
      <h3 className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
        {t(`lap.section.${section.id}.title`)}
      </h3>
      <p className="min-w-0 text-[11px] text-muted-foreground">{help}</p>
    </div>
  );

  if (!section.repeating) {
    return (
      <section data-testid={`section-${section.id}`} className="@container/fields">
        {strip}
        {cells(draft.loan, 0, null, null)}
      </section>
    );
  }

  const remove = (key: string) =>
    onChange(
      section.id === "applicants" ? removeApplicant(draft, key) : removeRow(draft, section.id, key),
    );
  return (
    <section data-testid={`section-${section.id}`} className="@container/fields">
      {strip}
      <ol>
        {rows.map((row, i) => {
          const title = rowTitle(form, draft, section.id, i);
          // The main applicant stays; any other row goes while the section keeps its minimum.
          const removable =
            rows.length > section.min_rows && !(section.id === "applicants" && i === 0);
          return (
            <li key={row.key} data-testid={`row-${section.id}`} data-row={i + 1} data-key={row.key}>
              <div className="flex min-h-9 items-center justify-between gap-2 border-b border-border px-4 py-1">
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
              {cells(row.values, i, row.key, title)}
            </li>
          );
        })}
      </ol>
      {rows.length < section.max_rows && (
        <div className="border-b border-border px-4 py-2.5">
          <button
            type="button"
            data-testid={`add-${section.id}`}
            onClick={() => onChange(addRow(draft, section.id))}
            className="inline-flex h-8 items-center gap-1.5 rounded border border-border bg-surface px-2.5 text-[12px] font-medium text-foreground hover:bg-muted"
          >
            <Plus className="size-3.5" aria-hidden />
            {t(`lap.add.${section.id}`)}
          </button>
        </div>
      )}
    </section>
  );
}

/** The chip on a field whose value was put on the form from a pasted message, as Found is on the
 * business banking screen; it goes when the value is changed by hand. */
function FromMessage() {
  return (
    <Chip tone="positive" title={t("lap.prefill.markHelp")}>
      <span data-testid="from-message">{t("lap.prefill.mark")}</span>
    </Chip>
  );
}

/** Whether a field must be given on this row: on every row, or on the first only. */
function isRequired(field: LapField, index: number): boolean {
  return field.required === "all" || (field.required === "first" && index === 0);
}
