// A pasted RM message proposes values for the loan against property form (L-02.1,
// POST /api/lap/proposals). The engine reads; this module holds what the screen does with the
// answer: which proposed values can go on the form without touching what was typed, how a value
// is applied, and which fields then count as "from the message". A value typed is never
// replaced unless the person chooses to replace it.
import { useMutation } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { LapField, LapForm, LapProposedValue, LapSection } from "@/api/types";
import { t } from "@/config/terminology";
import { formatInr } from "@/domain/cases";
import {
  addRow,
  given,
  rowTitle,
  setValue,
  type FormValue,
  type LapDraft,
  type RowSection,
} from "@/domain/lap";

/** Read the pasted message; nothing is stored. */
export function useLapPrefill() {
  return useMutation({ mutationFn: (text: string) => api.proposeLap(text) });
}

/** What applying a proposed value would do to the form. */
export type Effect =
  /** The field is empty: the value goes in. */
  | "fill"
  /** The field already holds this value: nothing changes. */
  | "same"
  /** The field holds something else, typed or applied earlier: only if the person chooses. */
  | "replace"
  /** The message flags the value as not valid (an identifier is never corrected): not applied. */
  | "flagged";

/** A proposed value to review: the engine's, the value in play (an unclear field takes the chosen
 * candidate) and what applying it does. */
export type Review = {
  /** `section:row:field`, unique in one answer. */
  id: string;
  proposed: LapProposedValue;
  /** The value that would be applied; undefined for an unclear field until one is chosen. */
  value: FormValue | undefined;
  current: FormValue | undefined;
  effect: Effect | "choose";
};

const ROW_SECTIONS: readonly LapSection["id"][] = ["applicants", "properties"];

export function isRowSection(id: LapSection["id"]): id is RowSection {
  return ROW_SECTIONS.includes(id);
}

/** The key a "from the message" mark is kept under: the row's own key, never its position, so
 * removing another row does not move it. */
export function markKey(section: LapSection["id"], rowKey: string | null, field: string): string {
  return `${section}.${rowKey ?? "loan"}.${field}`;
}

function valuesOf(draft: LapDraft, section: LapSection["id"], row: number) {
  if (!isRowSection(section)) return draft.loan;
  return draft[section][row]?.values ?? {};
}

const kindOf = (form: LapForm, section: LapSection["id"], field: string): LapField["kind"] | null =>
  form.sections.find((s) => s.id === section)?.fields.find((f) => f.id === field)?.kind ?? null;

/** A value as the form's inputs hold it: amounts and months as digits, as typed. */
export function asTyped(kind: LapField["kind"] | null, value: FormValue): FormValue {
  return (kind === "amount" || kind === "months") && typeof value === "number"
    ? String(value)
    : value;
}

function same(a: FormValue | undefined, b: FormValue | undefined): boolean {
  if (Array.isArray(a) || Array.isArray(b)) {
    const list = (v: FormValue | undefined) => (Array.isArray(v) ? [...v].sort().join("|") : "");
    return list(a) === list(b);
  }
  return (
    String(a ?? "")
      .trim()
      .toLowerCase() ===
    String(b ?? "")
      .trim()
      .toLowerCase()
  );
}

/** Each proposed value of the answer with what applying it would do. `chosen` holds the candidate
 * picked for an unclear field, by review id. */
export function reviewOf(
  form: LapForm,
  draft: LapDraft,
  proposed: LapProposedValue[],
  chosen: Record<string, FormValue>,
): Review[] {
  return proposed.map((p) => {
    const id = `${p.section}:${p.row}:${p.field}`;
    const kind = kindOf(form, p.section, p.field);
    const value = p.status === "unclear" ? chosen[id] : p.value;
    const current = valuesOf(draft, p.section, p.row)[p.field];
    const typed = given(current);
    let effect: Review["effect"];
    if (p.status === "invalid") effect = "flagged";
    else if (value === undefined || value === null) effect = "choose";
    else if (!typed) effect = "fill";
    else effect = same(asTyped(kind, value), current) ? "same" : "replace";
    return { id, proposed: p, value, current, effect };
  });
}

/** Apply the chosen values to the form, adding the rows they need (within the section's limit).
 * Returns the new form and the marks to keep for them. */
export function applyReviews(
  form: LapForm,
  draft: LapDraft,
  reviews: Review[],
): { draft: LapDraft; applied: string[] } {
  let next = draft;
  const applied: string[] = [];
  for (const r of reviews) {
    const { section, row, field } = r.proposed;
    if (r.value === undefined || r.value === null) continue;
    const limit = form.sections.find((s) => s.id === section)?.max_rows ?? 1;
    if (isRowSection(section)) {
      while (next[section].length <= row && next[section].length < limit)
        next = addRow(next, section);
      if (next[section].length <= row) continue;
    }
    const rowKey = isRowSection(section) ? next[section][row]!.key : null;
    next = setValue(next, section, rowKey, field, asTyped(kindOf(form, section, field), r.value));
    applied.push(markKey(section, rowKey, field));
  }
  return { draft: next, applied };
}

/** The marks that still hold after the form changed: a field edited by hand is no longer the
 * message's, and a field of a row that is gone is not marked. */
export function keepMarks(
  marks: ReadonlySet<string>,
  before: LapDraft,
  after: LapDraft,
): Set<string> {
  const kept = new Set<string>();
  for (const mark of marks) {
    const [section, key, field] = mark.split(".") as [LapSection["id"], string, string];
    const was = isRowSection(section)
      ? before[section].find((r) => r.key === key)?.values[field]
      : before.loan[field];
    const now = isRowSection(section)
      ? after[section].find((r) => r.key === key)?.values[field]
      : after.loan[field];
    if (now !== undefined && same(was, now)) kept.add(mark);
  }
  return kept;
}

/** The value as a person reads it: a choice by its label, an amount in lakh and crore, months. */
export function shown(
  form: LapForm,
  section: LapSection["id"],
  field: string,
  value: FormValue | undefined,
): string {
  if (value === undefined || value === null) return "";
  const def = form.sections.find((s) => s.id === section)?.fields.find((f) => f.id === field);
  const label = (id: string) =>
    (def?.options ? form.options[def.options] : undefined)?.find((o) => o.id === id)?.label ?? id;
  if (Array.isArray(value)) return value.map(label).join(", ");
  if (def?.kind === "select") return label(String(value));
  if (def?.kind === "amount") return formatInr(Number(value));
  if (def?.kind === "months") return t("lap.prefill.months", { n: Number(value) });
  return String(value);
}

/** Where a proposed value goes: "Loan", "Co-applicant 2", "Property 1". */
export function whereTitle(
  form: LapForm,
  draft: LapDraft,
  section: LapSection["id"],
  row: number,
): string {
  return section === "loan" ? t("lap.section.loan.title") : rowTitle(form, draft, section, row);
}
