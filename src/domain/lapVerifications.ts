// Loan against property: the legal, technical and RCU verifications of a case (FRD L-15). The engine
// proposes them from config/lap_verifications.yaml as the case now stands (a property's tasks follow
// it on and off the case) and keeps every change with who, when and why; the screen reads them, sends
// a change with its reason, and shows what came back.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type {
  LapVerificationChange,
  LapVerificationLabel,
  LapVerifications,
  LapVerificationTask,
} from "@/api/types";
import type { Tone } from "@/components/common/Panel";
import { useDocViewer } from "@/components/docviewer/DocViewer";
import { t } from "@/config/terminology";

/** The shortest reason the engine accepts (engine/contracts/lap_verifications.py). */
export const REASON_MIN_CHARS = 3;
export const REASON_MAX_CHARS = 500;
export const VENDOR_MAX_CHARS = 120;
export const REMARKS_MAX_CHARS = 1000;
/** The scope of a task made once for the whole case. */
export const CASE_SCOPE = "case";

const verificationsKey = (caseId: string) => ["cases", caseId, "verifications"];

/** The case's verifications. Only a loan against property case has them (`enabled` is false on any
 * other, so nothing is asked of the engine). */
export function useLapVerifications(caseId: string, enabled = true) {
  return useQuery({
    queryKey: verificationsKey(caseId),
    queryFn: () => api.lapVerifications(caseId),
    enabled,
    retry: false,
  });
}

/** Send a change to one verification. What comes back is every verification as it now stands; the
 * appraisal's record (its trail) is read again. */
export function useChangeLapVerification(caseId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ taskId, change }: { taskId: string; change: LapVerificationChange }) =>
      api.changeLapVerification(caseId, taskId, change),
    onSuccess: (view) => {
      client.setQueryData(verificationsKey(caseId), view);
      void client.invalidateQueries({ queryKey: ["case", caseId, "trail"] });
    },
  });
}

// --- Words and tones ---

const STATUS_TONE: Record<string, Tone> = {
  proposed: "muted",
  initiated: "info",
  report_received: "info",
  read: "info",
  reviewed: "positive",
};
const OUTCOME_TONE: Record<string, Tone> = {
  positive: "positive",
  negative: "critical",
  refer: "flag",
  clear: "positive",
  clear_with_conditions: "flag",
  not_clear: "critical",
};

/** A status's chip tone: still to start is quiet, under way is blue, reviewed is done. */
export function statusTone(status: string): Tone {
  return STATUS_TONE[status] ?? "muted";
}

/** An outcome's chip tone: a negative report is red, one referred is amber. */
export function outcomeTone(outcome: string): Tone {
  return OUTCOME_TONE[outcome] ?? "muted";
}

/** The configuration's word for an id (its label is a terminology key), or the id itself. */
export function labelOf(list: LapVerificationLabel[], id: string): string {
  const found = list.find((item) => item.id === id);
  return found ? t(found.label) : id;
}

/** Opens a document of the case in the viewer, at a page (a report's value, a document for risk containment). */
export function useDocumentOpener(caseId: string) {
  const viewer = useDocViewer();
  return (documentId: string, page: number) => viewer.open({ caseId, documentId, page });
}

/** The outcomes a kind of task may carry, in the configuration's order. */
export function outcomesOf(view: LapVerifications, kind: string): LapVerificationLabel[] {
  const ids = view.kinds.find((k) => k.id === kind)?.outcomes ?? [];
  return ids.map((id) => view.outcomes.find((o) => o.id === id)).filter((o) => o !== undefined);
}

/** A task as the screen names it: its kind, and which of several ("Technical (valuation) · Valuer 2"). */
export function taskName(view: LapVerifications, task: LapVerificationTask): string {
  const kind = view.kinds.find((k) => k.id === task.kind);
  const name = kind ? t(kind.label) : task.kind;
  if (!kind?.slot_label) return name;
  return t("lap.verifications.slotted", { kind: name, slot: t(kind.slot_label, { n: task.slot }) });
}

/** Whether a task at this status may carry an outcome: from the configured status on. */
export function allowsOutcome(view: LapVerifications, status: string): boolean {
  const ids = view.statuses.map((s) => s.id);
  return ids.indexOf(status) >= ids.indexOf(view.outcome_from) && ids.includes(status);
}

/** A document a report can be linked to, named by its file and pages. */
export function documentName(view: LapVerifications, id: string): string {
  const doc = view.documents.find((d) => d.id === id);
  if (!doc) return id;
  return doc.page_from === doc.page_to
    ? t("lap.verifications.documentPage", { file: doc.file_name, n: doc.page_from })
    : t("lap.verifications.documentPages", {
        file: doc.file_name,
        from: doc.page_from,
        to: doc.page_to,
      });
}

// --- Groups and counts ---

/** The tasks of one property, or of the case, in the engine's order. */
export type VerificationGroup = {
  scope: string;
  /** The property as the case names it; null for the case. */
  label: string | null;
  /** The property is no longer on the case: its tasks are kept, no longer needed. */
  removed: boolean;
  tasks: LapVerificationTask[];
};

/** The tasks grouped by property, then the case, keeping the engine's order. */
export function groupTasks(tasks: LapVerificationTask[]): VerificationGroup[] {
  const groups: VerificationGroup[] = [];
  for (const task of tasks) {
    const last = groups[groups.length - 1];
    if (last && last.scope === task.scope) last.tasks.push(task);
    else
      groups.push({
        scope: task.scope,
        label: task.scope_label ?? null,
        removed: false,
        tasks: [task],
      });
  }
  return groups.map((g) => ({
    ...g,
    removed: g.tasks.every((task) => task.not_needed === "property_removed"),
  }));
}

/** How many needed tasks stand at each status, in order, and their total. The counts add up to the
 * total: every needed task has exactly one status. */
export function statusCounts(view: LapVerifications): {
  total: number;
  byStatus: { id: string; count: number }[];
  byOutcome: { id: string; count: number }[];
} {
  const needed = view.tasks.filter((task) => task.needed);
  const byStatus = view.statuses.map((s) => ({
    id: s.id,
    count: needed.filter((task) => task.status === s.id).length,
  }));
  const counted = byStatus.reduce((sum, s) => sum + s.count, 0);
  if (counted !== needed.length) {
    throw new Error(`verification counts do not add up: ${counted} of ${needed.length}`);
  }
  const byOutcome = view.outcomes
    .map((o) => ({ id: o.id, count: needed.filter((task) => task.outcome === o.id).length }))
    .filter((o) => o.count > 0);
  return { total: needed.length, byStatus, byOutcome };
}

// --- A change ---

/** The values the Update box edits, as typed (an empty string is "not given"). */
export type VerificationDraft = {
  status: string;
  vendor: string;
  date_initiated: string;
  date_report_received: string;
  outcome: string;
  remarks: string;
  document_id: string;
};

/** The task as it is stored, as the box holds it. */
export function storedDraftOf(task: LapVerificationTask): VerificationDraft {
  return {
    status: task.status,
    vendor: task.vendor ?? "",
    date_initiated: task.date_initiated ?? "",
    date_report_received: task.date_report_received ?? "",
    outcome: task.outcome ?? "",
    remarks: task.remarks ?? "",
    document_id: task.document_id ?? "",
  };
}

/** The box's starting values: the task as it stands, with the outcome read from its report offered when
 * no outcome is recorded yet. The person confirms it by saving; nothing is recorded until they do. */
export function draftOf(task: LapVerificationTask): VerificationDraft {
  const stored = storedDraftOf(task);
  return task.outcome ? stored : { ...stored, outcome: task.outcome_read ?? "" };
}

type Field = keyof VerificationDraft;
const FIELDS: Field[] = [
  "status",
  "vendor",
  "date_initiated",
  "date_report_received",
  "outcome",
  "remarks",
  "document_id",
];

/** Only what differs from the task as it stands, text trimmed and an emptied value sent as null: the
 * engine changes only the fields sent. */
export function changedValues(
  task: LapVerificationTask,
  draft: VerificationDraft,
): Omit<LapVerificationChange, "reason"> {
  const before = storedDraftOf(task);
  const out: Record<string, string | null> = {};
  for (const field of FIELDS) {
    const now = draft[field].trim();
    if (now === before[field].trim()) continue;
    out[field] = now === "" ? null : now;
  }
  return out;
}
