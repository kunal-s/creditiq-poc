import type { AttachGroup } from "@copilot-ui";
import type { FileRecord, LogicalDocument } from "@/api/types";
import { t, tList } from "@/config/terminology";

// The documents the case assistant can be asked about one at a time (the "+" beside its question box): the
// appraisal's documents grouped by their type, the groups in name order, then those not identified. Each is named by
// its file and pages. Superseded and duplicate copies are left out: their figures live on the copy that replaced them.

const LEFT_OUT = new Set<LogicalDocument["status"]>(["superseded", "duplicate"]);

function pages(doc: Pick<LogicalDocument, "page_from" | "page_to">): string {
  return doc.page_from === doc.page_to
    ? t("assistant.attach.page", { page: doc.page_from })
    : t("assistant.attach.pages", { from: doc.page_from, to: doc.page_to });
}

export function documentGroups(
  documents: readonly LogicalDocument[],
  files: readonly Pick<FileRecord, "id" | "original_name">[],
  typeName: (id: string) => string,
): AttachGroup[] {
  const fileName = new Map(files.map((f) => [f.id, f.original_name]));
  const groups = new Map<string, AttachGroup>();
  const unknown: AttachGroup = { label: t("document.unclassified"), options: [] };
  for (const d of documents) {
    if (LEFT_OUT.has(d.status)) continue;
    const types = d.classification?.types ?? [];
    const option = { id: d.id, label: fileName.get(d.file_id) ?? d.file_id, detail: pages(d) };
    if (types.length === 0) {
      unknown.options.push(option);
      continue;
    }
    const label = types.map(typeName).join(" + ");
    const group = groups.get(label) ?? { label, options: [] };
    group.options.push(option);
    groups.set(label, group);
  }
  return [...[...groups.values()].sort((a, b) => a.label.localeCompare(b.label)), unknown];
}

// The starting questions while one document is chosen, from the terminology file
// (assistant.documentSuggestions): the list of the first of its types that has one, the default
// list for a type with none, and the notIdentified list for a document no type was recognised for.
export function documentSuggestions(types: readonly string[]): string[] {
  const lists = "assistant.documentSuggestions";
  if (types.length === 0) return tList(`${lists}.notIdentified`);
  const own = types.map((id) => tList(`${lists}.${id}`)).find((list) => list.length > 0);
  return own ?? tList(`${lists}.default`);
}
