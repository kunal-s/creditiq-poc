import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "@/api/client";
import type {
  CatalogueDocumentType,
  CompareSpec,
  CompositeKey,
  FieldDraft,
  FieldTrialRequest,
  Limit,
  MemberListSpec,
  RowFilter,
  SettingChange,
  SourceSpec,
  VerificationCatalogue,
  VerificationField,
  VerificationOptions,
} from "@/api/types";
import { t, tOr, TERMINOLOGY } from "@/config/terminology";
import { fieldLabel } from "@/domain/extraction";
import { formatInr } from "@/domain/cases";
import { formatAmount } from "@/domain/settings";

const NUMBER = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });

// Verification fields on the Settings screen: what each rule reads and how it compares, in words; a
// rule's path to a document field as its parts; and a draft rule's problems and trial on an appraisal,
// both asked of the engine. Every choice offered is one the engine lists (VerificationOptions).

/** The verification fields as published, and everything a field may be built from. */
export function useVerificationCatalogue() {
  return useQuery({
    queryKey: ["admin", "verification-fields"],
    queryFn: api.verificationCatalogue,
  });
}

/** A value that settles: the latest one once it has stopped changing for `ms`. */
export function useSettled<T>(value: T, ms = 400): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return settled;
}

/** Why a draft could not be published, asked again as the draft settles; off without a draft. */
export function useFieldCheck(draft: FieldDraft | null) {
  const text = useSettled(draft ? JSON.stringify(draft) : "");
  return useQuery({
    queryKey: ["admin", "verification-fields", "check", text],
    queryFn: () => api.checkVerificationField(JSON.parse(text) as FieldDraft),
    enabled: text !== "",
    staleTime: Infinity,
  });
}

/** What a draft makes of one appraisal; nothing is recorded. */
export function useTryField() {
  return useMutation({ mutationFn: (body: FieldTrialRequest) => api.tryVerificationField(body) });
}

/** Verification fields, row filters and keys edited whole, by id or name, until published. */
export type RuleDrafts = {
  fields: Record<string, VerificationField>;
  filters: Record<string, RowFilter>;
  keys: Record<string, CompositeKey>;
};

export const NO_RULE_DRAFTS: RuleDrafts = { fields: {}, filters: {}, keys: {} };

export function ruleDraftCount(d: RuleDrafts): number {
  return Object.keys(d.fields).length + Object.keys(d.filters).length + Object.keys(d.keys).length;
}

/** Whether two parts of the configuration hold the same values. */
export function same(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

// --- A choice in words ---

type OptionGroup =
  Exclude<keyof VerificationOptions, "method_kinds" | "areas"> | "value_kinds" | "derives";

function termAt(path: string[]): string | undefined {
  // Read by key, not by dotted path: a computed value's name may hold a dot.
  const node = path.reduce<unknown>(
    (n, key) => (n && typeof n === "object" ? (n as Record<string, unknown>)[key] : undefined),
    TERMINOLOGY,
  );
  return typeof node === "string" ? node : undefined;
}

/** A value the engine accepts, as the screen names it (terminology `admin.settings.fields.option`). */
export function optionLabel(group: OptionGroup, value: string, fallback?: string): string {
  return (
    termAt(["admin", "settings", "fields", "option", group, value]) ??
    fallback ??
    value.replace(/_/g, " ")
  );
}

/** What choosing a value does, in a sentence (terminology `admin.settings.fields.optionHelp`). */
export function optionHelp(group: OptionGroup, value: string): string | undefined {
  return termAt(["admin", "settings", "fields", "optionHelp", group, value]);
}

/** What a question of the editor decides (terminology `admin.settings.fields.about`). */
export function about(question: string): string {
  return t(`admin.settings.fields.about.${question}`);
}

export function areaLabel(area: string): string {
  return tOr(`crossVerification.area.${area}.title`, area);
}

/** Options for a select: each value with its words. */
export function choices(group: OptionGroup, values: readonly string[]) {
  return values.map((value) => ({
    value,
    label: optionLabel(group, value),
    help: optionHelp(group, value),
  }));
}

type SharedLimit = VerificationCatalogue["tolerances"][number];

/** A shared limit as the limit it sets, as the engine reads it (engine/xv_compare.py `limit_of`):
 * a percentage and/or rupees, or a similarity for names; null for a count or days. */
export function sharedAsLimit(x: SharedLimit): Limit | null {
  const percent = x.percent ?? (x.unit === "%" ? x.value : null);
  const amount = x.amount ?? (x.unit === "inr" ? x.value : null);
  const similarity = x.unit === "ratio" && x.value > 0 && x.value <= 1 ? x.value : null;
  if (percent === null && amount === null && similarity === null) return null;
  return { percent, amount, similarity, pass_when: x.pass_when ?? "either" };
}

const has = (n: number | null | undefined): n is number => typeof n === "number";

/** A limit's numbers in words: "1%", "INR 50,000", "1% or INR 50,000", "90% alike"; null when it
 * states none yet. */
export function limitWords(limit: Limit | null | undefined): string | null {
  if (!limit) return null;
  if (has(limit.similarity)) {
    return t("admin.settings.fields.limit.alike", { n: Math.round(limit.similarity * 100) });
  }
  const parts = [
    has(limit.percent) ? `${NUMBER.format(limit.percent)}%` : null,
    has(limit.amount) ? formatInr(limit.amount) : null,
  ].filter((p): p is string => p !== null);
  if (parts.length === 2) {
    return t(
      limit.pass_when === "both"
        ? "admin.settings.fields.limit.andAmount"
        : "admin.settings.fields.limit.orAmount",
      { percent: parts[0]!, amount: parts[1]! },
    );
  }
  return parts[0] ?? null;
}

/** What a limit allows, in a sentence: "Values up to 1% apart agree; …". */
export function limitAllows(limit: Limit | null | undefined): string | undefined {
  const words = limitWords(limit);
  if (!limit || !words) return undefined;
  if (has(limit.similarity)) {
    return t("admin.settings.fields.limitHelp.similar", {
      n: Math.round(limit.similarity * 100),
    });
  }
  return t("admin.settings.fields.limitHelp.apart", { limit: words });
}

/** Whether a comparison's limit is a similarity (names) rather than a gap (amounts). */
export function limitIsSimilarity(method: string): boolean {
  return method === "name" || method === "name_parts";
}

/** The shared limits that suit a comparison, each with its value and what it allows. Amounts take
 * a percentage or rupee limit, names a similarity; the others (days, counts) belong to other checks
 * and are offered only when already chosen. */
export function limitChoices(
  cat: VerificationCatalogue,
  method: string,
  current: string | null | undefined,
) {
  const names = limitIsSimilarity(method);
  return cat.tolerances
    .map((x) => ({ x, limit: sharedAsLimit(x) }))
    .filter(
      ({ x, limit }) =>
        x.key === current ||
        (limit !== null && (names ? has(limit.similarity) : !has(limit.similarity))),
    )
    .map(({ x, limit }) => ({
      value: x.key,
      label: limit ? `${x.label} · ${limitWords(limit)}` : x.label,
      help: limitAllows(limit),
    }));
}

/** The row filters, each with the rows it keeps. */
export function filterChoices(cat: VerificationCatalogue) {
  return Object.entries(cat.filters).map(([k, f]) => ({
    value: k,
    label: fieldLabel(k),
    help: t("admin.settings.fields.optionHelp.filter", { rows: filterText(f) }),
  }));
}

/** The statement row selectors, each with the table and column it picks rows by. */
export function rowChoices(cat: VerificationCatalogue) {
  return cat.row_selectors.map((r) => ({
    value: r.key,
    label: fieldLabel(r.key),
    help: t("admin.settings.fields.optionHelp.rows", {
      table: fieldLabel(r.table),
      column: fieldLabel(r.column),
    }),
  }));
}

// --- A source's path, as its parts ---

const LINE_PATH = /^(.+)\.(line_itr|line):(.+)$/;
/** What a source of a rule checked once per statement line reads. */
export const EACH_LINE = "{line}";

export type SourcePath =
  | { type: "field"; doc: string; field: string }
  | { type: "column"; doc: string; table: string; column: string }
  | { type: "line"; doc: string; form: "line" | "line_itr"; line: string }
  | { type: "other"; doc: string; raw: string };

export function parsePath(path: string): SourcePath {
  const line = path.match(LINE_PATH);
  if (line) {
    return { type: "line", doc: line[1]!, form: line[2] as "line" | "line_itr", line: line[3]! };
  }
  const parts = path.split(".");
  if (parts.length === 2) return { type: "field", doc: parts[0]!, field: parts[1]! };
  if (parts.length === 3) {
    return { type: "column", doc: parts[0]!, table: parts[1]!, column: parts[2]! };
  }
  return { type: "other", doc: parts[0] ?? "", raw: path };
}

/** The document type a path reads. */
export function pathDoc(path: string | null | undefined): string | null {
  return path ? parsePath(path).doc : null;
}

/** Whether two paths read the same thing (an income tax return's lines are its own either way). */
export function samePath(a: string, b: string): boolean {
  if (a === b) return true;
  const x = parsePath(a);
  const y = parsePath(b);
  return x.type === "line" && y.type === "line" && x.doc === y.doc && x.line === y.line;
}

/** Everything a document type can be read for, grouped as the picker shows it. */
export function readOptions(
  doc: CatalogueDocumentType | undefined,
  cat: VerificationCatalogue,
  withEachLine: boolean,
) {
  if (!doc) return [];
  const groups: { label: string; options: { value: string; label: string; kind: string }[] }[] = [];
  if (doc.fields.length) {
    groups.push({
      label: t("admin.settings.fields.sources.fieldsGroup"),
      options: doc.fields.map((f) => ({
        value: `${doc.id}.${f.name}`,
        label: fieldLabel(f.name),
        kind: f.kind,
      })),
    });
  }
  for (const table of doc.tables) {
    groups.push({
      label: t("admin.settings.fields.sources.tableGroup", { table: fieldLabel(table.name) }),
      options: table.columns.map((c) => ({
        value: `${doc.id}.${table.name}.${c.name}`,
        label: fieldLabel(c.name),
        kind: c.kind,
      })),
    });
  }
  for (const family of doc.line_families) {
    const form = family === "itr" ? "line_itr" : "line";
    const lines = cat.lines.filter((l) =>
      family === "itr" ? l.family === "itr" : l.family !== "itr",
    );
    const options = lines.map((l) => ({
      value: `${doc.id}.${form}:${l.id}`,
      label: l.label,
      kind: "amount",
    }));
    if (withEachLine && family === "statement") {
      options.unshift({
        value: `${doc.id}.line:${EACH_LINE}`,
        label: t("admin.settings.fields.sources.eachLine"),
        kind: "amount",
      });
    }
    groups.push({
      label: t(
        `admin.settings.fields.sources.${family === "itr" ? "itrLinesGroup" : "linesGroup"}`,
      ),
      options,
    });
  }
  return groups;
}

/** A document type's name. */
export function docName(cat: VerificationCatalogue, id: string | null | undefined): string {
  if (!id) return "";
  return cat.document_types.find((d) => d.id === id)?.name ?? fieldLabel(id);
}

/** What a path reads, in words: "Legal name", "Related parties · PAN", "Revenue from operations". */
export function pathText(cat: VerificationCatalogue, path: string): string {
  const p = parsePath(path);
  if (p.type === "field") return fieldLabel(p.field);
  if (p.type === "column") return `${fieldLabel(p.table)} · ${fieldLabel(p.column)}`;
  if (p.type === "line") {
    if (p.line === EACH_LINE) return t("admin.settings.fields.sources.eachLine");
    return cat.lines.find((l) => l.id === p.line)?.label ?? fieldLabel(p.line);
  }
  return p.raw;
}

export function deriveLabel(cat: VerificationCatalogue, name: string): string {
  return optionLabel("derives", name, cat.derives.find((d) => d.name === name)?.label);
}

/** A source in words: "GSTR-3B · Legal name", "Business credits in bank statements". */
export function sourceText(
  cat: VerificationCatalogue,
  s: {
    from?: string | null | undefined;
    derive?: string | null | undefined;
    label?: string | null | undefined;
  },
): string {
  if (s.from) {
    const base = `${s.label || docName(cat, pathDoc(s.from))} · ${pathText(cat, s.from)}`;
    return s.derive ? `${base} (${deriveLabel(cat, s.derive)})` : base;
  }
  return s.label || (s.derive ? deriveLabel(cat, s.derive) : "");
}

/** The kind of value a source gives: its computed value's, or what its path reads. */
export function sourceKind(
  cat: VerificationCatalogue,
  s: { from?: string | null | undefined; derive?: string | null | undefined },
): string | null {
  if (s.derive) return cat.derives.find((d) => d.name === s.derive)?.value_kind ?? null;
  if (!s.from) return null;
  const p = parsePath(s.from);
  const doc = cat.document_types.find((d) => d.id === p.doc);
  if (p.type === "line") return "amount";
  if (p.type === "field") return doc?.fields.find((f) => f.name === p.field)?.kind ?? null;
  if (p.type === "column") {
    return (
      doc?.tables.find((x) => x.name === p.table)?.columns.find((c) => c.name === p.column)?.kind ??
      null
    );
  }
  return null;
}

/** The comparison methods that suit every kind of value given (and the one in use, whatever it is). */
export function methodsFor(
  options: VerificationOptions,
  kinds: (string | null)[],
  current?: string,
) {
  const known = kinds.filter((k): k is string => k !== null);
  return options.methods.filter(
    (m) => m === current || known.every((k) => (options.method_kinds[m] ?? []).includes(k)),
  );
}

// --- A rule in one line ---

/** A key's or detail's name in words, digits apart: "bank_and_last4" → "Bank and last 4". */
export function keyLabel(name: string): string {
  return fieldLabel(name.replace(/([a-z])(\d)/gi, "$1_$2"));
}

/** The limit a comparison is held to: its own, else the shared one it names. */
export function compareLimit(
  cat: VerificationCatalogue,
  compare: Pick<CompareSpec, "tolerance" | "limit"> | undefined,
): Limit | null {
  if (compare?.limit) return compare.limit;
  const tol = compare?.tolerance ? cat.tolerances.find((x) => x.key === compare.tolerance) : null;
  return tol ? sharedAsLimit(tol) : null;
}

function limitText(cat: VerificationCatalogue, compare: CompareSpec | undefined): string | null {
  if (!compare || compare.method === "exact" || compare.method === "none") return null;
  const held = compareLimit(cat, compare);
  // A name limit is a similarity: "names at least 90% alike", not "within 0.9".
  if (held && has(held.similarity)) {
    return t("admin.settings.fields.summary.similar", { n: Math.round(held.similarity * 100) });
  }
  const limit = limitWords(held) ?? compare.tolerance;
  if (!limit) return null;
  return compare.base
    ? t("admin.settings.fields.summary.withinOf", { limit, base: docName(cat, compare.base) })
    : t("admin.settings.fields.summary.within", { limit });
}

/** The compare a rule is judged by: its own, or (with years) its windows'. */
export function ruleCompare(f: VerificationField): CompareSpec | undefined {
  return f.windows?.completed_years?.compare ?? f.windows?.year_to_date?.compare ?? f.compare;
}

/** How a rule works, in one line: what it reads, how it compares, over which years, against what. */
export function describeField(cat: VerificationCatalogue, f: VerificationField): string {
  const parts: string[] = [];
  if (f.kind === "set" && f.members) {
    const lists = f.members.lists.filter((l) => l.enabled);
    parts.push(t("admin.settings.fields.summary.listsMany", { n: lists.length }));
    const docs = [...new Set(lists.map((l) => listText(cat, l)))];
    parts.push(docs.join(", "));
    parts.push(
      t("admin.settings.fields.summary.matchedOn", {
        keys: f.members.match_on.map((k) => keyLabel(k)).join(", "),
      }),
    );
    return parts.join(" · ");
  }
  const sources = (f.sources ?? []).filter((s) => s.enabled);
  const docs = [
    ...new Set(sources.map((s) => (s.from ? docName(cat, pathDoc(s.from)) : sourceText(cat, s)))),
  ];
  parts.push(docs.join(", "));
  const compare = ruleCompare(f);
  if (compare) parts.push(optionLabel("methods", compare.method));
  const years = f.windows?.completed_years;
  const ytd = f.windows?.year_to_date;
  const spans = [
    years
      ? years.count === 1
        ? t("admin.settings.fields.summary.lastYear")
        : t("admin.settings.fields.summary.lastYears", { n: years.count })
      : null,
    ytd ? t("admin.settings.fields.summary.yearToDate") : null,
  ].filter(Boolean);
  if (spans.length) parts.push(spans.join(", "));
  const limit = limitText(cat, compare);
  if (limit) parts.push(limit);
  if (f.lines?.length)
    parts.push(t("admin.settings.fields.summary.linesMany", { n: f.lines.length }));
  return parts.join(" · ");
}

export function listText(cat: VerificationCatalogue, l: MemberListSpec): string {
  if (l.from) return docName(cat, pathDoc(l.from));
  return l.derive ? deriveLabel(cat, l.derive) : "";
}

// --- Shared definitions in words ---

/** A row filter in words: "Relationship contains director, promoter"; one that excludes,
 * "All rows except where Status contains closed". */
export function filterText(f: RowFilter): string {
  const key = f.exclude ? "admin.settings.fields.shared.filterSummaryExcept" : "admin.settings.fields.shared.filterSummary";
  return t(key, {
    column: fieldLabel(f.column),
    match: optionLabel("filter_match", f.match),
    values: f.values.join(", "),
  });
}

/** A key in words: "Bank name / Bank + last 4 digits of Account number". */
export function keyText(k: CompositeKey): string {
  return k.parts
    .map((p) => {
      const columns = p.columns.map((c) => fieldLabel(c)).join(" / ");
      return p.last ? t("admin.settings.fields.shared.keyLast", { n: p.last, columns }) : columns;
    })
    .join(" + ");
}

// --- New rules and sources ---

/** The next free id in the rules' own series: VF-11 is followed by VF-12. */
export function nextFieldId(ids: string[]): string {
  const series = ids
    .map((id) => id.match(/^(.*?)(\d+)$/))
    .filter((m): m is RegExpMatchArray => m !== null);
  if (!series.length) return "VF-01";
  const prefix = series[0]![1]!;
  const width = series[0]![2]!.length;
  const next = Math.max(...series.filter((m) => m[1] === prefix).map((m) => Number(m[2]))) + 1;
  return `${prefix}${String(next).padStart(width, "0")}`;
}

export function emptySource(): SourceSpec {
  return {
    from: null,
    grain: "document",
    combine: "each",
    role: "judged",
    optional: false,
    period_offset: 0,
    documents_differ: "review",
    enabled: true,
  };
}

export function emptyList(): MemberListSpec {
  return { from: null, enabled: true, complete: true };
}

export function emptyField(
  id: string,
  kind: VerificationField["kind"],
  area: VerificationField["area"],
): VerificationField {
  const base = {
    id,
    title: "",
    area,
    kind,
    enabled: true,
    severity: "moderate" as const,
    blocking: false,
  };
  if (kind === "set") {
    return {
      ...base,
      members: {
        match_on: [],
        lists: [emptyList()],
        report: "missing_from_a_list",
        per_member: false,
      },
      attributes: {},
    };
  }
  return { ...base, sources: [emptySource(), emptySource()], compare: { method: "exact" } };
}

// --- Changes to review ---

const CONTAINERS = new Set(["members", "compare", "windows"]);

/** A changed part of a rule, in words: "sources[1].tolerance" is "Source 2 · Limit". */
export function pathLabel(path: string): string {
  const words: string[] = [];
  const tokens = path.split(".");
  for (let i = 0; i < tokens.length; i += 1) {
    const token = tokens[i]!;
    const indexed = token.match(/^(\w+)\[(\d+)\]$/);
    if (indexed) {
      const [, name = "", n = "0"] = indexed;
      words.push(
        tOr(`admin.settings.fields.path.${name}`, name).replace("{n}", String(Number(n) + 1)),
      );
      continue;
    }
    if (CONTAINERS.has(token)) continue;
    if (token === "attributes" && tokens[i + 1]) {
      words.push(fieldLabel(tokens[i + 1]!));
      i += 1;
      continue;
    }
    if (token === "sources" && i === tokens.length - 1) {
      words.push(t("admin.settings.fields.path.sources_list"));
      continue;
    }
    words.push(tOr(`admin.settings.fields.path.${token}`, token));
  }
  return words.join(" · ");
}

const LEAF_GROUP: Record<string, OptionGroup> = {
  method: "methods",
  grain: "grains",
  combine: "combines",
  role: "roles",
  coverage: "coverage",
  documents_differ: "documents_differ",
  report: "set_reports",
  case_field: "case_fields",
  side: "list_sides",
  kind: "kinds",
  match: "filter_match",
  normalise: "normalise",
  severity: "severities",
  derive: "derives",
  pass_when: "pass_when",
};

/** A changed value of a rule in words, where it names something; null to show it as it is. */
export function changeValueText(
  cat: VerificationCatalogue | undefined,
  change: SettingChange,
  value: SettingChange["before"],
): string | null {
  if (change.section !== "verification_fields" || !cat) return null;
  const leaf = change.field
    .split(".")
    .pop()!
    .replace(/\[\d+\]$/, "");
  if (typeof value === "number") {
    if (leaf === "percent") return `${NUMBER.format(value)}%`;
    if (leaf === "amount") return formatInr(value);
    if (leaf === "similarity") return `${Math.round(value * 100)}%`;
    return null;
  }
  if (typeof value !== "string") return null;
  if (leaf === "from" || /^sources\[\d+\]$/.test(change.field.split(".").pop()!)) {
    return sourceText(cat, { from: value });
  }
  if (leaf === "tolerance") {
    const tol = cat.tolerances.find((x) => x.key === value);
    const limit = tol ? sharedAsLimit(tol) : null;
    return tol
      ? `${tol.label} (${limit ? limitWords(limit) : formatAmount(tol.value, tol.unit)})`
      : value;
  }
  if (leaf === "base") return docName(cat, value);
  if (leaf === "area") return areaLabel(value);
  const group = LEAF_GROUP[leaf];
  return group ? optionLabel(group, value) : null;
}
