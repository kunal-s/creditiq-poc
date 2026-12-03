import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { FieldValue } from "@/api/types";
import { t, tOr } from "@/config/terminology";

export function useFields(caseId: string) {
  return useQuery({
    queryKey: ["cases", caseId, "fields"],
    queryFn: () => api.caseFields(caseId),
  });
}

/** Each document's extra data (what no field or table claimed), shown folded under it on Extracted data. */
export function useExtraData(caseId: string) {
  return useQuery({
    queryKey: ["cases", caseId, "extra-data"],
    queryFn: () => api.caseExtraData(caseId),
  });
}

/** The case's recalculations: each approved change to an extracted value and what it moved. Read again with
 * everything under the case, so it follows an approval at once. */
export function useRecalculations(caseId: string) {
  return useQuery({
    queryKey: ["cases", caseId, "recalculations"],
    queryFn: () => api.caseRecalculations(caseId),
  });
}

export function useParties(caseId: string) {
  return useQuery({
    queryKey: ["cases", caseId, "parties"],
    queryFn: () => api.caseParties(caseId),
  });
}

const ACRONYMS = new Set([
  "cin",
  "pan",
  "gst",
  "gstin",
  "din",
  "roc",
  "itr",
  "gstr",
  "emi",
  "cc",
  "tl",
  "ebitda",
  "moa",
  "aoa",
  "kyc",
  "ocr",
  "npa",
  "dscr",
  "tnw",
  "od",
  "id",
  "uin",
  "udin",
  "ifsc",
  "pat",
  "pbt",
  "itc",
  "igst",
  "cgst",
  "sgst",
  "dpd",
]);

/** One word of a field name as a person writes it: acronyms in capitals,
 * financial years as FY25, GSTR-3B style return names as GSTR-3B. */
function word(w: string): string {
  if (ACRONYMS.has(w)) return w.toUpperCase();
  // A plural acronym: "dins" -> "DINs".
  if (w.endsWith("s") && ACRONYMS.has(w.slice(0, -1))) return `${w.slice(0, -1).toUpperCase()}s`;
  if (/^fy\d+$/.test(w)) return w.toUpperCase();
  const ret = w.match(/^(gstr)(\d+[a-z]?)$/);
  if (ret) return `${ret[1]!.toUpperCase()}-${ret[2]!.toUpperCase()}`;
  return w;
}

function words(s: string): string {
  const out = s.split("_").map(word).join(" ");
  return out.charAt(0).toUpperCase() + out.slice(1);
}

/** A person-readable name for a dictionary field. An entry in the
 * terminology file (`fieldLabels.<field>`) wins; otherwise the field name is
 * spelled out: "turnover_fy25" -> "Turnover FY25"; a table cell
 * "gstr3b[2].outward_supplies" -> "GSTR-3B, row 3 · Outward supplies". */
export function fieldLabel(field: string): string {
  const named = tOr(`fieldLabels.${field}`, "");
  if (named) return named;
  const cell = field.match(/^(\w+)\[(\d+)\]\.(\w+)$/);
  if (cell) {
    const [, table = "", row = "0", column = ""] = cell;
    return t("data.cell", { table: words(table), row: Number(row) + 1, column: words(column) });
  }
  // One entry of a list: "authorized_person_dins[0]" -> "Authorized person DINs 1".
  const entry = field.match(/^(\w+)\[(\d+)\]$/);
  if (entry) return `${words(entry[1]!)} ${Number(entry[2]) + 1}`;
  return words(field);
}

export interface FieldTable {
  /** The table's name as extracted, e.g. "monthly". */
  name: string;
  title: string;
  columns: { key: string; label: string }[];
  rows: { index: number; cells: Record<string, FieldValue> }[];
}

/** Splits a document's fields into plain fields and tables. Table cells are
 * named `table[row].column`; they are grouped by table, with rows in order and
 * columns in the order first seen. A cell a row lacks is simply absent. */
export function groupFields(fields: FieldValue[]): { plain: FieldValue[]; tables: FieldTable[] } {
  const plain: FieldValue[] = [];
  const byName = new Map<
    string,
    { columns: string[]; rows: Map<number, Record<string, FieldValue>> }
  >();
  for (const f of fields) {
    const m = f.field.match(/^(\w+)\[(\d+)\]\.(\w+)$/);
    if (!m) {
      plain.push(f);
      continue;
    }
    const [, name = "", row = "0", column = ""] = m;
    let table = byName.get(name);
    if (!table) byName.set(name, (table = { columns: [], rows: new Map() }));
    if (!table.columns.includes(column)) table.columns.push(column);
    const cells = table.rows.get(Number(row)) ?? {};
    cells[column] = f;
    table.rows.set(Number(row), cells);
  }
  const tables = [...byName].map(([name, t]) => ({
    name,
    title: tOr(`tableTitle.${name}`, words(name)),
    columns: t.columns.map((key) => ({
      key,
      label: tOr(`tableColumn.${name}.${key}`, words(key)),
    })),
    rows: [...t.rows].sort(([a], [b]) => a - b).map(([index, cells]) => ({ index, cells })),
  }));
  return { plain, tables };
}

export function formatValue(value: FieldValue["value"]): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") return value.toLocaleString("en-IN");
  if (typeof value === "boolean") return value ? t("term.yes") : t("term.no");
  return value;
}

/** The value in force: a person's correction wins, the system value is kept. */
export function effectiveValue(f: FieldValue): FieldValue["value"] {
  return f.corrected_value ?? f.value;
}

export function confidencePct(c: number | null | undefined): string {
  return typeof c === "number" ? `${Math.round(c * 100)}%` : "—";
}
