// A loan against property form saved before the case exists (L-02.4): the person's own drafts,
// kept by the engine (GET and POST /api/lap/drafts). A draft holds the form's values and which of
// them came from a pasted message; it has no case ID, no checklist and no files.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { LapDraft as SavedDraft, LapDraftBody, LapForm, LapRow } from "@/api/types";
import {
  given,
  initialDraft,
  type DraftRow,
  type LapDraft,
  type RowSection,
  type Values,
} from "@/domain/lap";
import { asTyped } from "@/domain/lapPrefill";

const KEY = ["lap", "drafts"] as const;

export function useLapDrafts() {
  return useQuery({ queryKey: KEY, queryFn: api.lapDrafts });
}

/** Save the form: a new draft, or the one it was opened from replaced. */
export function useSaveLapDraft() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ body, id }: { body: LapDraftBody; id: string | null }) =>
      api.saveLapDraft(body, id),
    onSuccess: () => client.invalidateQueries({ queryKey: KEY }),
  });
}

export function useDeleteLapDraft() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.deleteLapDraft(id),
    onSuccess: () => client.invalidateQueries({ queryKey: KEY }),
  });
}

/** Given values only, amounts and months as numbers. Nothing is judged: a half-typed PAN is kept
 * as it is; the engine checks the form when the case is created. */
function givenValues(form: LapForm, section: "loan" | RowSection, values: Values): Values {
  const kinds = new Map(
    (form.sections.find((s) => s.id === section)?.fields ?? []).map((f) => [f.id, f.kind]),
  );
  const out: Values = {};
  for (const [id, v] of Object.entries(values)) {
    if (!given(v)) continue;
    const kind = kinds.get(id);
    const n = Number(v);
    out[id] =
      (kind === "amount" || kind === "months") && Number.isFinite(n)
        ? n
        : typeof v === "string"
          ? v.trim()
          : (v ?? null);
  }
  return out;
}

export function toDraftBody(
  form: LapForm,
  draft: LapDraft,
  marks: ReadonlySet<string>,
): LapDraftBody {
  const rows = (id: RowSection): LapRow[] =>
    draft[id].map((r) => ({ key: r.key, values: givenValues(form, id, r.values) }));
  return {
    loan: givenValues(form, "loan", draft.loan),
    applicants: rows("applicants"),
    properties: rows("properties"),
    message_fields: [...marks],
  };
}

/** The form a draft held, with the marks of the values that came from a message. The files are
 * not part of a draft. */
export function fromDraft(
  form: LapForm,
  saved: SavedDraft,
): { draft: LapDraft; marks: Set<string> } {
  const base = initialDraft(form);
  const typed = (section: "loan" | RowSection, values: Values): Values =>
    Object.fromEntries(
      Object.entries(values).map(([id, v]) => {
        const kind = form.sections
          .find((s) => s.id === section)
          ?.fields.find((f) => f.id === id)?.kind;
        return [id, asTyped(kind ?? null, v)];
      }),
    );
  const rows = (id: RowSection, list: LapRow[]): DraftRow[] =>
    list.length === 0
      ? base[id]
      : list.map((r) => ({ key: r.key, values: typed(id, r.values ?? {}) }));
  const seq = (list: DraftRow[]) =>
    Math.max(0, ...list.map((r) => Number(r.key.replace(/\D/g, "")) || 0));
  const applicants = rows("applicants", saved.applicants ?? []);
  const properties = rows("properties", saved.properties ?? []);
  return {
    draft: {
      loan: { ...base.loan, ...typed("loan", saved.loan ?? {}) },
      applicants,
      properties,
      files: [],
      seq: { applicants: seq(applicants), properties: seq(properties) },
    },
    marks: new Set(saved.message_fields ?? []),
  };
}

/** Whether nothing has been typed or applied yet (the form as it opened). */
export function isPristine(form: LapForm, draft: LapDraft): boolean {
  const blank = initialDraft(form);
  const body = (d: LapDraft) => JSON.stringify(toDraftBody(form, d, new Set()));
  return draft.files.length === 0 && body(draft) === body(blank);
}
