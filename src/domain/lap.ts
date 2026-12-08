// A loan against property is created from its own form (GET /api/lap/form, config/lap_intake.yaml):
// a loan section and two repeating sections, applicants and properties. The screen is drawn from
// that form; this module holds what is still in the browser before the case exists (the draft),
// what is still needed before Create, and the request sent. The engine checks everything again.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import type {
  CaseSummary,
  LapCaseCreate,
  LapField,
  LapForm,
  LapOption,
  LapRow,
  LapSection,
} from "@/api/types";
import { t, tOr } from "@/config/terminology";

/** One value of the form: a choice or text, an amount, a tick, a list of choices or of owners. */
export type FormValue = NonNullable<LapRow["values"]>[string];
export type Values = Record<string, FormValue>;
export type RowSection = "applicants" | "properties";
/** A row of a repeating section, keyed so that owners can name an applicant. */
export type DraftRow = { key: string; values: Values };

export type LapDraft = {
  /** The loan section's values. */
  loan: Values;
  applicants: DraftRow[];
  properties: DraftRow[];
  /** The files to upload once the case is created. */
  files: File[];
  /** The last number given to each repeating section's row keys: a removed row's key is never
   * given again, so an owner chosen on a property never points at another person. */
  seq: Record<RowSection, number>;
};

/** A value still needed before Create, with the engine's path for it ("applicants[0].profile"). */
export type Needed = { path: string; label: string };

/** The product id of a loan against property case (config/app.yaml `products`). */
export const LAP_PRODUCT = "lap";
/** The main applicant's role: always the first applicant row's, and no other row's. */
export const MAIN_ROLE = "applicant";
const ROLE = "role";
const NAME = "name";
const BRANCH = "branch";
const LOAN_AMOUNT = "loan_amount_inr";
const BT_AMOUNT = "bt_amount_inr";
const TOPUP_AMOUNT = "topup_amount_inr";
const KEY_PREFIX: Record<RowSection, string> = { applicants: "a", properties: "p" };
/** The longest text the engine keeps in a text field. */
export const TEXT_MAX_CHARS = 200;
/** The longest tenor the engine accepts, in months. */
export const MAX_TENOR_MONTHS = 480;

/** The format each code takes; the engine checks the same. */
const FORMATS: Partial<Record<LapField["kind"], RegExp>> = {
  pan: /^[A-Z]{5}[0-9]{4}[A-Z]$/,
  aadhaar_last4: /^\d{4}$/,
  gstin: /^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/,
  udyam: /^UDYAM-[A-Z]{2}-\d{2}-\d{7}$/,
  pin: /^[1-9]\d{5}$/,
};
/** Kinds typed in capitals. */
export const CODES = new Set<LapField["kind"]>(["pan", "gstin", "udyam"]);
/** Kinds that take digits only, and how many at most. */
export const DIGIT_KINDS: Partial<Record<LapField["kind"], number | null>> = {
  amount: null,
  months: 3,
  pin: 6,
};
/** How long a complete value of each code is: it is judged once this long or once left. */
export const FULL_LENGTH: Partial<Record<LapField["kind"], number>> = {
  pan: 10,
  aadhaar_last4: 4,
  gstin: 15,
  udyam: 19,
  pin: 6,
};

// --- Engine calls ---

export function useLapForm() {
  return useQuery({ queryKey: ["lap", "form"], queryFn: api.lapForm, staleTime: Infinity });
}

/** Create the case from the form; the case lists are stale afterwards. */
export function useCreateLapCase() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: LapCaseCreate) => api.createLapCase(body),
    onSuccess: () => client.invalidateQueries({ queryKey: ["cases"] }),
  });
}

/** The loan, applicants and properties a LAP case was created with. */
export function useLapCase(id: string | undefined) {
  return useQuery({
    queryKey: ["cases", id, "lap"],
    queryFn: () => api.lapCase(id as string),
    enabled: Boolean(id),
    retry: false,
  });
}

/** The main applicant's profile as the form labels it ("Self-employed non-professional"): what a
 * LAP case's header shows where a business-banking case shows its constitution. Undefined for any
 * other case, and while it loads. */
export function useLapProfile(c: { id: string; product?: string | null }): string | undefined {
  const lap = useLapCase(c.product === LAP_PRODUCT ? c.id : undefined);
  const applicants = lap.data?.applicants ?? [];
  const main = applicants.find((a) => a.role === MAIN_ROLE) ?? applicants[0];
  return main?.profile_label ?? undefined;
}

// --- The draft ---

/** A value counts as given when it says something: an empty text or list, or an unticked box,
 * is not given. */
export function given(v: FormValue | undefined): boolean {
  if (v === null || v === undefined || v === false) return false;
  if (typeof v === "string") return v.trim() !== "";
  if (Array.isArray(v)) return v.length > 0;
  return true;
}

function emptyDraft(): LapDraft {
  return {
    loan: {},
    applicants: [],
    properties: [],
    files: [],
    seq: { applicants: 0, properties: 0 },
  };
}

/** A new form: the minimum rows of each section, the first applicant as the main applicant and
 * the branch at the RM's own. */
export function initialDraft(form: LapForm): LapDraft {
  let draft = emptyDraft();
  for (const section of form.sections) {
    if (!section.repeating) continue;
    for (let i = 0; i < Math.max(1, section.min_rows); i++) draft = addRow(draft, section.id);
  }
  const main = draft.applicants[0];
  if (main) {
    draft = {
      ...draft,
      applicants: [{ ...main, values: { [ROLE]: MAIN_ROLE } }, ...draft.applicants.slice(1)],
    };
  }
  const loan = form.sections.find((s) => s.id === "loan");
  if (form.branch_default && loan?.fields.some((f) => f.id === BRANCH)) {
    draft = { ...draft, loan: { [BRANCH]: form.branch_default } };
  }
  return draft;
}

function isRowSection(id: LapSection["id"]): id is RowSection {
  return id === "applicants" || id === "properties";
}

/** A new, empty row at the end of a repeating section, with a key never used before. */
export function addRow(draft: LapDraft, section: LapSection["id"]): LapDraft {
  if (!isRowSection(section)) return draft;
  const n = draft.seq[section] + 1;
  return {
    ...draft,
    [section]: [...draft[section], { key: `${KEY_PREFIX[section]}${n}`, values: {} }],
    seq: { ...draft.seq, [section]: n },
  };
}

/** A row taken off its section; an applicant taken off is also taken off every owners list. */
export function removeRow(draft: LapDraft, section: LapSection["id"], key: string): LapDraft {
  if (!isRowSection(section)) return draft;
  const unowned = (row: DraftRow): DraftRow => {
    const values = Object.fromEntries(
      Object.entries(row.values).map(([id, v]) => [
        id,
        Array.isArray(v) && v.includes(key) ? v.filter((k) => k !== key) : v,
      ]),
    );
    return { ...row, values };
  };
  const next = { ...draft, [section]: draft[section].filter((r) => r.key !== key) };
  return {
    ...next,
    properties: next.properties.map(unowned),
    applicants: next.applicants.map(unowned),
  };
}

/** Taking an applicant off the form (never the main applicant). */
export function removeApplicant(draft: LapDraft, key: string): LapDraft {
  if (draft.applicants[0]?.key === key) return draft;
  return removeRow(draft, "applicants", key);
}

/** One value set: the loan's (row null) or a row's. */
export function setValue(
  draft: LapDraft,
  section: LapSection["id"],
  rowKey: string | null,
  field: string,
  value: FormValue,
): LapDraft {
  if (!isRowSection(section) || rowKey === null) {
    return { ...draft, loan: { ...draft.loan, [field]: value } };
  }
  return {
    ...draft,
    [section]: draft[section].map((r) =>
      r.key === rowKey ? { ...r, values: { ...r.values, [field]: value } } : r,
    ),
  };
}

/** The rows of a section: the loan is one row of its own. */
export function rowsOf(draft: LapDraft, section: LapSection): DraftRow[] {
  return isRowSection(section.id) ? draft[section.id] : [{ key: "loan", values: draft.loan }];
}

// --- What is shown ---

/**
 * Whether a field is shown (config `show_when`; the engine applies the same): every key must
 * match. `row: [first]` or `[others]` tests the row's place; any other key tests a field of the
 * same row (for a loan field, of the loan). A missing tick counts as unticked, an empty value never
 * matches, and a value of a field that is itself hidden counts as not given.
 */
export function visible(
  section: LapSection,
  field: LapField,
  values: Values,
  rowIndex: number,
  seen: ReadonlySet<string> = new Set(),
): boolean {
  const looked = new Set(seen).add(field.id);
  return Object.entries(field.show_when ?? {}).every(([key, allowed]) => {
    if (key === "row") return allowed.includes(rowIndex === 0 ? "first" : "others");
    const tested = section.fields.find((f) => f.id === key);
    const shown =
      !tested || (!looked.has(key) && visible(section, tested, values, rowIndex, looked));
    const v = shown ? values[key] : undefined;
    if (tested?.kind === "checkbox") return allowed.includes(v === true);
    if (!given(v)) return false;
    if (Array.isArray(v)) return v.some((x) => allowed.includes(x));
    return typeof v === "string" || typeof v === "boolean" ? allowed.includes(v) : false;
  });
}

/** A field's label: the terminology's wording for its id. */
export function fieldLabel(id: string): string {
  return tOr(`lap.field.${id}`, id);
}

/** The choices of a select or checks field. The first applicant's role is the main applicant's
 * only; the other rows choose any role but that one. */
export function optionsFor(
  form: LapForm,
  section: LapSection,
  field: LapField,
  rowIndex: number,
): LapOption[] {
  const all = field.options ? (form.options[field.options] ?? []) : [];
  if (section.id !== "applicants" || field.id !== ROLE) return all;
  return rowIndex === 0
    ? all.filter((o) => o.id === MAIN_ROLE)
    : all.filter((o) => o.id !== MAIN_ROLE);
}

/** The first applicant's role, which is always the main applicant's: shown, never changed. */
export function isMainRole(
  section: LapSection,
  field: LapField,
  index: number,
  values: Values,
): boolean {
  return (
    section.id === "applicants" && index === 0 && field.id === ROLE && values[ROLE] === MAIN_ROLE
  );
}

/** The label of an option id, from the field's list. */
function optionLabel(form: LapForm, section: LapSection | undefined, field: string, id: string) {
  const key = section?.fields.find((f) => f.id === field)?.options;
  return (key ? form.options[key] : undefined)?.find((o) => o.id === id)?.label ?? null;
}

/** A row's title: "Applicant 1 · Main applicant", "Co-applicant 2", "Property 1". */
export function rowTitle(
  form: LapForm,
  draft: LapDraft,
  section: LapSection["id"],
  index: number,
): string {
  const n = index + 1;
  if (section !== "applicants") return tOr(`lap.row.${section}`, section).replace("{n}", String(n));
  if (index === 0) return t("lap.row.main", { n });
  const role = draft.applicants[index]?.values[ROLE];
  const applicants = form.sections.find((s) => s.id === "applicants");
  const label = typeof role === "string" && role ? optionLabel(form, applicants, ROLE, role) : null;
  return label ? t("lap.row.role", { role: label, n }) : t("lap.row.applicants", { n });
}

/** The applicants an owners field chooses from: each by name, or "Applicant 2" until named. */
export function ownerChoices(draft: LapDraft): { key: string; label: string }[] {
  return draft.applicants.map((row, i) => {
    const name = row.values[NAME];
    return {
      key: row.key,
      label:
        typeof name === "string" && name.trim()
          ? name.trim()
          : t("lap.row.applicants", { n: i + 1 }),
    };
  });
}

/** Whatever is typed or pasted, cleaned for the kind: capitals for codes, digits for figures,
 * and only the last four digits of an Aadhaar number. */
export function cleanTyped(kind: LapField["kind"], raw: string): string {
  if (kind === "aadhaar_last4") return raw.replace(/\D/g, "").slice(-4);
  if (kind in DIGIT_KINDS) {
    const digits = raw.replace(/\D/g, "");
    const max = DIGIT_KINDS[kind];
    return max ? digits.slice(0, max) : digits;
  }
  if (CODES.has(kind)) return raw.toUpperCase().replace(/\s/g, "");
  return raw;
}

// --- Checks before Create (the engine checks again) ---

/** Whether a given value is in the form its kind takes. */
/** `zeroAllowed`: an amount that may be 0 (config `zero_allowed`, e.g. no loan instalments). */
export function wellFormed(kind: LapField["kind"], v: FormValue, zeroAllowed = false): boolean {
  if (kind === "months") {
    const n = Number(v);
    return Number.isInteger(n) && n >= 1 && n <= MAX_TENOR_MONTHS;
  }
  if (kind === "amount") return zeroAllowed ? Number(v) >= 0 : Number(v) > 0;
  const format = FORMATS[kind];
  return !format || (typeof v === "string" && format.test(v.trim()));
}

function pathOf(section: LapSection, index: number, field: string): string {
  return section.repeating ? `${section.id}[${index}].${field}` : `${section.id}.${field}`;
}

function named(where: string | null, field: string): string {
  return where ? t("lap.needed.rowField", { row: where, field }) : t("lap.needed.field", { field });
}

/** For a balance transfer with a top-up (engine/lap/intake.py `_check_split`): once either
 * amount is given, both are, and they add up to the loan amount. */
export function btSplitAddsUp(form: LapForm, draft: LapDraft): boolean {
  const loan = form.sections.find((s) => s.id === "loan");
  const bt = loan?.fields.find((f) => f.id === BT_AMOUNT);
  if (!loan || !bt || !visible(loan, bt, draft.loan, 0)) return true;
  const n = (id: string) => Number(draft.loan[id] ?? 0) || 0;
  if (n(BT_AMOUNT) === 0 && n(TOPUP_AMOUNT) === 0) return true;
  return (
    n(BT_AMOUNT) > 0 && n(TOPUP_AMOUNT) > 0 && n(BT_AMOUNT) + n(TOPUP_AMOUNT) === n(LOAN_AMOUNT)
  );
}

/** Everything still needed before Create, in the form's order: each required value not given,
 * one of each `required_any` set on the rows it names, a value not in its format, the balance
 * transfer split, and at least one file. Hidden fields are never needed. */
export function missing(form: LapForm, draft: LapDraft): Needed[] {
  const out: Needed[] = [];
  for (const section of form.sections) {
    rowsOf(draft, section).forEach((row, i) => {
      const where = section.repeating ? rowTitle(form, draft, section.id, i) : null;
      for (const field of section.fields) {
        if (!visible(section, field, row.values, i)) continue;
        const required = field.required === "all" || (field.required === "first" && i === 0);
        const v = row.values[field.id];
        const path = pathOf(section, i, field.id);
        if (required && !given(v)) out.push({ path, label: named(where, fieldLabel(field.id)) });
        else if (given(v) && !wellFormed(field.kind, v ?? null, field.zero_allowed)) {
          out.push({
            path,
            label: t("lap.needed.format", { field: named(where, fieldLabel(field.id)) }),
          });
        }
      }
      // One of a `required_any` set on every row, or on the first only (`required_any_rows`).
      const any = section.required_any ?? [];
      const onThisRow = section.required_any_rows === "all" || i === 0;
      if (onThisRow && any.length > 0 && !any.some((id) => given(row.values[id]))) {
        out.push({
          path: pathOf(section, i, any.join("_or_")),
          label: named(where, any.map(fieldLabel).join(t("lap.needed.or"))),
        });
      }
    });
  }
  if (!btSplitAddsUp(form, draft))
    out.push({ path: "loan.bt_split", label: t("lap.needed.btSplit") });
  if (draft.files.length === 0) out.push({ path: "files", label: t("lap.needed.files") });
  return out;
}

/** The request: shown, given values only (a hidden value is never sent), amounts and months as
 * numbers, text trimmed. */
export function toPayload(
  form: LapForm,
  draft: LapDraft,
  duplicateReason: string | null,
): LapCaseCreate {
  const clean = (section: LapSection, values: Values, index: number): Values => {
    const out: Values = {};
    for (const field of section.fields) {
      const v = values[field.id];
      if (!given(v) || !visible(section, field, values, index)) continue;
      if (field.kind === "amount" || field.kind === "months") out[field.id] = Number(v);
      else out[field.id] = typeof v === "string" ? v.trim() : (v ?? null);
    }
    return out;
  };
  const rows = (id: RowSection): DraftRow[] => {
    const section = form.sections.find((s) => s.id === id);
    return draft[id].map((row, i) => ({
      key: row.key,
      values: section ? clean(section, row.values, i) : {},
    }));
  };
  const loan = form.sections.find((s) => s.id === "loan");
  const body: LapCaseCreate = {
    loan: loan ? clean(loan, draft.loan, 0) : {},
    applicants: rows("applicants"),
    properties: rows("properties"),
  };
  if (duplicateReason) body.duplicate_override_reason = duplicateReason;
  return body;
}

// --- The engine's answers ---

/** The matching cases a 409 from creation carries, if any. */
export function duplicatesIn(error: unknown): CaseSummary[] | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  const detail = error.detail as { duplicates?: unknown } | null;
  return Array.isArray(detail?.duplicates) ? (detail.duplicates as CaseSummary[]) : null;
}

export type Refusal = { message: string; items: { path: string; text: string }[] };

/** A 422 from creation, each missing or wrong value named by its label on this form. */
export function refusalIn(error: unknown, form: LapForm, draft: LapDraft): Refusal | null {
  if (!(error instanceof ApiError) || error.status !== 422) return null;
  const detail = (error.detail ?? {}) as {
    missing?: unknown;
    invalid?: { field?: unknown; reason?: unknown }[];
  };
  const missingPaths = Array.isArray(detail.missing) ? detail.missing.map(String) : [];
  const invalid = Array.isArray(detail.invalid) ? detail.invalid : [];
  return {
    message: error.message,
    items: [
      ...missingPaths.map((path) => ({
        path,
        text: t("lap.refused.missing", { field: pathLabel(path, form, draft) }),
      })),
      ...invalid.map((i) => ({
        path: String(i.field ?? ""),
        text: t("lap.refused.invalid", {
          field: pathLabel(String(i.field ?? ""), form, draft),
          reason: String(i.reason ?? ""),
        }),
      })),
    ],
  };
}

/** An engine path as the form names it: "applicants[1].pan" is "Co-applicant 2: PAN". */
export function pathLabel(path: string, form: LapForm, draft: LapDraft): string {
  const m = /^(\w+)(?:\[(\d+)\])?\.(\w+)$/.exec(path);
  const section = m ? form.sections.find((s) => s.id === m[1]) : undefined;
  if (!m || !section) return path;
  const id = m[3]!;
  // A `required_any` set is named "city_or_pin": each of its fields.
  const ids = section.fields.some((f) => f.id === id) ? [id] : id.split("_or_");
  const field = ids.map(fieldLabel).join(t("lap.needed.or"));
  const where = section.repeating ? rowTitle(form, draft, section.id, Number(m[2] ?? 0)) : null;
  return named(where, field);
}
