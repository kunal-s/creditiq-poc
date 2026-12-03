// Changing a loan against property case after it was created (FRD L-03.7, L-06.7): an applicant's
// profile, role, other income or any value of the row; a co-applicant or guarantor added or taken
// off; a property's values and owners; the case type. Each change goes to the engine with a short
// reason, which checks it as creation does and records who changed what and why. What comes back is
// the case's form as it now stands; the checklist and the query list are read again.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import type { LapApplicant, LapCaseDetail, LapProperty, LapSection } from "@/api/types";
import { t } from "@/config/terminology";
import { fieldLabel, given, visible, type Values } from "./lap";

/** A change to send: which row (or the loan), the values it is to have, and why. */
export type LapChange =
  | { kind: "applicant"; key: string; values: Values; reason: string }
  | { kind: "add"; values: Values; reason: string }
  | { kind: "remove"; key: string; reason: string }
  | { kind: "property"; key: string; values: Values; reason: string }
  | { kind: "loan"; values: Values; reason: string };

function send(caseId: string, change: LapChange): Promise<LapCaseDetail> {
  switch (change.kind) {
    case "applicant":
      return api.changeLapApplicant(caseId, change.key, {
        values: change.values,
        reason: change.reason,
      });
    case "add":
      return api.addLapApplicant(caseId, { values: change.values, reason: change.reason });
    case "remove":
      return api.removeLapApplicant(caseId, change.key, { reason: change.reason });
    case "property":
      return api.changeLapProperty(caseId, change.key, {
        values: change.values,
        reason: change.reason,
      });
    case "loan":
      return api.changeLapLoan(caseId, { loan: change.values, reason: change.reason });
  }
}

/** Send a change. The form as it now stands replaces the one on screen; everything derived from it
 * (the case header, the checklist, the query list, the progress) is read again. */
export function useChangeLapCase(caseId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (change: LapChange) => send(caseId, change),
    onSuccess: (lap) => {
      client.setQueryData(["cases", caseId, "lap"], lap);
      void client.invalidateQueries({ queryKey: ["cases"] });
      void client.invalidateQueries({ queryKey: ["review"] });
    },
  });
}

/** A row's values as sent: given values only, shown fields only, amounts and months as numbers. */
export function cleanValues(section: LapSection, values: Values, index: number): Values {
  const out: Values = {};
  for (const field of section.fields) {
    const v = values[field.id];
    if (!given(v) || !visible(section, field, values, index)) continue;
    if (field.kind === "amount" || field.kind === "months") out[field.id] = Number(v);
    else out[field.id] = typeof v === "string" ? v.trim() : (v ?? null);
  }
  return out;
}

/** What the row still needs before it can be sent: each shown required field not given. */
export function stillNeeded(section: LapSection, values: Values, index: number): string[] {
  return section.fields
    .filter((f) => visible(section, f, values, index))
    .filter((f) => f.required === "all" || (f.required === "first" && index === 0))
    .filter((f) => !given(values[f.id]))
    .map((f) => fieldLabel(f.id));
}

/** The engine's refusal of a change (422), each value named by its field with what is wrong. */
export function changeRefusal(error: unknown): string[] | null {
  if (!(error instanceof ApiError) || error.status !== 422) return null;
  const detail = (error.detail ?? {}) as {
    missing?: unknown;
    invalid?: { field?: unknown; reason?: unknown }[];
  };
  const name = (path: string) => fieldLabel(path.split(".").pop() ?? path);
  const missing = Array.isArray(detail.missing) ? detail.missing.map(String) : [];
  const invalid = Array.isArray(detail.invalid) ? detail.invalid : [];
  return [
    ...missing.map((p) => t("lap.edit.missing", { field: name(p) })),
    ...invalid.map((i) =>
      t("lap.edit.refused", { field: name(String(i.field ?? "")), reason: String(i.reason ?? "") }),
    ),
  ];
}

/** A PAN with its middle hidden, as the engine's record shows it: ABCDE1234F is AB******4F. */
export function maskPan(pan: string): string {
  const keep = 2;
  return pan.length <= 2 * keep + 2
    ? "*".repeat(pan.length)
    : pan.slice(0, keep) + "*".repeat(pan.length - 2 * keep) + pan.slice(-keep);
}

/** What a change is about: an applicant to change or take off, a co-applicant to add, a property, or the loan. */
export type ChangeTarget =
  | { kind: "applicant"; row: LapApplicant }
  | { kind: "add" }
  | { kind: "remove"; row: LapApplicant }
  | { kind: "property"; row: LapProperty }
  | { kind: "loan" };

/** The person or property a change is about: "Vikram Kale", "Property 1". */
export function rowName(target: ChangeTarget): string {
  if (target.kind === "applicant" || target.kind === "remove") return target.row.name;
  if (target.kind === "property") return t("lap.row.properties", { n: target.row.seq });
  return "";
}
