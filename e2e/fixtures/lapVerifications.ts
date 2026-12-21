// The verifications of the loan against property case (LAP-2026-000007) as the engine serves them
// (engine/lap/verifications.py, config/lap_verifications.yaml): legal and one valuer for its property
// (the loan is under INR 1 crore), RCU for the case, and a second property taken off the case whose
// verifications are kept, no longer needed. The change the mock engine applies is checked as the engine
// checks it. Every name here is fictional.
import type {
  LapVerificationChange,
  LapVerifications,
  LapVerificationTask,
  SessionUser,
} from "../../src/api/types";
import type { MockApi } from "../support/api";
import { LAP_CASE } from "./lapChecklist";

const task = (
  id: string,
  kind: string,
  scope: string,
  scopeLabel: string | null,
  rest: Partial<LapVerificationTask> = {},
): LapVerificationTask => ({
  id,
  kind,
  scope,
  scope_label: scopeLabel,
  slot: 1,
  needed: true,
  not_needed: null,
  status: "proposed",
  vendor: null,
  date_initiated: null,
  date_report_received: null,
  outcome: null,
  remarks: null,
  document_id: null,
  linked_by: null,
  outcome_read: null,
  outcome_read_evidence: null,
  flagged: false,
  review_item_id: null,
  report: null,
  rcu: null,
  reports: [],
  changed_at: null,
  changed_by: null,
  changed_by_name: null,
  ...rest,
});

const value = (field: string, text: string | null, page: number | null) => ({
  field,
  label: `lap.verifications.field.${field}`,
  format: "text" as const,
  value: text,
  page,
  document_id: "lap-doc-title",
  awaiting_review: false,
  corrected: false,
});

const P1 = "Property 1 · Pune 411038";
const P2 = "Property 2 · Nashik 422001";
const A1 = "Meera Joshi · Applicant";

export const LAP_VERIFICATIONS: LapVerifications = {
  case_id: LAP_CASE,
  kinds: [
    {
      id: "legal",
      label: "lap.verifications.kind.legal",
      scope: "property",
      slot_label: null,
      outcomes: ["clear", "clear_with_conditions", "not_clear"],
    },
    {
      id: "technical",
      label: "lap.verifications.kind.technical",
      scope: "property",
      slot_label: "lap.verifications.slot.valuer",
      outcomes: ["positive", "negative", "refer"],
    },
    {
      id: "fi_residence",
      label: "lap.verifications.kind.fi_residence",
      scope: "applicant",
      slot_label: null,
      outcomes: ["positive", "negative", "refer"],
    },
    {
      id: "fi_office",
      label: "lap.verifications.kind.fi_office",
      scope: "applicant",
      slot_label: null,
      outcomes: ["positive", "negative", "refer"],
    },
    {
      id: "rcu",
      label: "lap.verifications.kind.rcu",
      scope: "case",
      slot_label: null,
      outcomes: ["positive", "negative", "refer"],
    },
  ],
  statuses: [
    { id: "proposed", label: "lap.verifications.status.proposed" },
    { id: "initiated", label: "lap.verifications.status.initiated" },
    { id: "report_received", label: "lap.verifications.status.report_received" },
    { id: "read", label: "lap.verifications.status.read" },
    { id: "reviewed", label: "lap.verifications.status.reviewed" },
  ],
  outcomes: [
    { id: "positive", label: "lap.verifications.outcome.positive" },
    { id: "negative", label: "lap.verifications.outcome.negative" },
    { id: "refer", label: "lap.verifications.outcome.refer" },
    { id: "clear", label: "lap.verifications.outcome.clear" },
    { id: "clear_with_conditions", label: "lap.verifications.outcome.clear_with_conditions" },
    { id: "not_clear", label: "lap.verifications.outcome.not_clear" },
  ],
  review_outcomes: ["negative", "refer", "not_clear"],
  outcome_from: "report_received",
  tasks: [
    task("VT-LEGAL-P1", "legal", "p1", P1, {
      status: "report_received",
      vendor: "Gokhale and Associates, Advocates",
      date_initiated: "2026-11-24",
      date_report_received: "2026-11-30",
      outcome: "not_clear",
      outcome_read: "not_clear",
      outcome_read_evidence: {
        field: "opinion",
        label: "lap.verifications.field.opinion",
        value: "Not clear",
        document_id: "lap-doc-title",
        page: 6,
        awaiting_review: true,
      },
      flagged: true,
      review_item_id: "RV-LEGAL",
      linked_by: "system",
      report: {
        primary: {
          document_id: "lap-doc-title",
          type: "title_search_report",
          label: null,
          values: [
            value("advocate", "Gokhale and Associates, Advocates", 1),
            value("period_searched", "1995 to 2026", 2),
            value("owners", "Meera Joshi, Ravi Joshi", 2),
            { ...value("opinion", "Not clear", 6), awaiting_review: true },
            value("encumbrances_found", null, null),
          ],
          tables: [
            {
              table: "chain_of_title",
              label: "lap.verifications.table.chain_of_title",
              columns: ["lap.verifications.column.date", "lap.verifications.column.instrument"],
              column_ids: ["date", "instrument"],
              rows: [
                ["2001", "Sale deed"],
                ["2012", "Gift deed"],
              ],
              pages: [3, 3],
              document_id: "lap-doc-title",
              awaiting_review: false,
            },
          ],
        },
        related: [],
        related_missing: ["lap.verifications.related.cersai_search_report"],
      },
      remarks:
        "Title chain has a gap between 2009 and 2011; the society share certificate is awaited.",
      document_id: "lap-doc-title",
      changed_at: "2026-11-30T10:15:00Z",
      changed_by: "ananya-krishnan",
      changed_by_name: "Ananya Krishnan",
    }),
    task("VT-TECH-P1", "technical", "p1", P1, {
      status: "initiated",
      vendor: "Deshmukh Valuers",
      date_initiated: "2026-11-25",
      changed_at: "2026-11-25T08:40:00Z",
      changed_by: "arjun-deshpande",
      changed_by_name: "Arjun Deshpande",
    }),
    task("VT-LEGAL-P2", "legal", "p2", P2, { needed: false, not_needed: "property_removed" }),
    task("VT-TECH-P2", "technical", "p2", P2, { needed: false, not_needed: "property_removed" }),
    task("VT-FIR-A1", "fi_residence", "a1", A1, { reports: ["lap-doc-fi"] }),
    task("VT-FIO-A1", "fi_office", "a1", A1),
    task("VT-RCU", "rcu", "case", null, {
      rcu: {
        status: "provisional",
        frozen_at: null,
        picks: [
          {
            document_id: "lap-doc-title",
            file_name: "sale-deed.pdf",
            page_from: 1,
            page_to: 4,
            types: ["property_title"],
            reasons: [
              { code: "property", label: "lap.verifications.rcu.rule.property", detail: null },
            ],
            added_since_initiation: false,
          },
          {
            document_id: "lap-doc-valuation",
            file_name: "pan-card.pdf",
            page_from: 1,
            page_to: 1,
            types: ["pan_card"],
            reasons: [
              { code: "kyc", label: "lap.verifications.rcu.rule.kyc", detail: null },
              {
                code: "integrity",
                label: "lap.verifications.rcu.risk.integrity",
                detail: "needs_review",
              },
            ],
            added_since_initiation: true,
          },
        ],
      },
    }),
  ],
  documents: [
    {
      id: "lap-doc-title",
      file_name: "title-search-report.pdf",
      page_from: 1,
      page_to: 6,
      types: ["title_search_report"],
    },
    {
      id: "lap-doc-valuation",
      file_name: "valuation-report.pdf",
      page_from: 1,
      page_to: 1,
      types: ["valuation_report"],
    },
    {
      id: "lap-doc-fi",
      file_name: "residence-fi-report.pdf",
      page_from: 1,
      page_to: 2,
      types: ["fi_report"],
    },
  ],
};

/** The LAP case's verifications in the mock engine. */
export function withLapVerifications(api: MockApi): MockApi {
  api.lapVerifications.set(LAP_CASE, structuredClone(LAP_VERIFICATIONS));
  return api;
}

type Reply = { status: number; json: unknown };
const REASON_MIN_CHARS = 3;
const FIELDS = [
  "status",
  "vendor",
  "date_initiated",
  "date_report_received",
  "outcome",
  "remarks",
  "document_id",
] as const;

const refused = (status: number, detail: string): Reply => ({ status, json: { detail } });

/** engine/lap/verifications.py change(): the fields sent, checked against the configuration, with a
 * reason of at least three characters; an outcome only once the report is received (409); a change
 * that changes nothing is refused. What comes back is every verification. */
export function applyVerificationChange(
  view: LapVerifications,
  taskId: string,
  body: Partial<LapVerificationChange>,
  user: SessionUser,
): { reply: Reply; view: LapVerifications } {
  const unchanged = (reply: Reply) => ({ reply, view });
  const current = view.tasks.find((x) => x.id === taskId);
  if (!current) return unchanged(refused(404, `no verification ${taskId}`));
  if ((body.reason ?? "").trim().length < REASON_MIN_CHARS) {
    return unchanged({
      status: 422,
      json: { detail: [{ msg: "a reason of at least 3 characters is needed" }] },
    });
  }
  const given = FIELDS.filter((f) => f in body);
  const after: LapVerificationTask = { ...current };
  for (const f of given) {
    const value = body[f];
    (after as Record<string, unknown>)[f] =
      typeof value === "string" ? value.trim() || null : (value ?? null);
  }
  const statuses = view.statuses.map((s) => s.id);
  if (!statuses.includes(after.status)) return unchanged(refused(422, "status is not one of them"));
  const allowed = view.kinds.find((k) => k.id === current.kind)?.outcomes ?? [];
  if (after.outcome && !allowed.includes(after.outcome))
    return unchanged(refused(422, "outcome is not one of them"));
  if (after.outcome && statuses.indexOf(after.status) < statuses.indexOf(view.outcome_from))
    return unchanged(refused(409, "an outcome is recorded only once the report is received"));
  if (given.every((f) => after[f] === current[f]))
    return unchanged(refused(422, "the change changes nothing"));
  const changed: LapVerificationTask = {
    ...after,
    changed_at: new Date().toISOString(),
    changed_by: user.id,
    changed_by_name: user.name,
  };
  const next = { ...view, tasks: view.tasks.map((x) => (x.id === taskId ? changed : x)) };
  return { reply: { status: 200, json: next }, view: next };
}
