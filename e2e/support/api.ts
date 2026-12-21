/// <reference types="node" />
// The engine API, answered in the browser with page.route (no engine runs
// during screen tests). State is per test: created cases and uploads persist
// for the rest of that test.
import type { Locator, Page, Request, Route } from "@playwright/test";
import type {
  FieldDraft,
  VerificationCatalogue,
  VerificationField,
  CaseDocumentType,
  NewCaseDocumentType,
  NewCaseTypeMapping,
  UserDocumentType,
  ChecklistPreviewRequest,
  AdjudicationRequest,
  ApprovingAuthority,
  Cam,
  CamReview,
  CamTemplate,
  CamTemplateCreate,
  CamTemplates,
  CamSection,
  CaseComparison,
  CaseCreate,
  CaseDetail,
  CaseFacts,
  CaseProgress,
  CaseProposal,
  CaseSummary,
  ConfigVersion,
  IntakeCreated,
  IntakeRefusal,
  ProposalRequest,
  ProposedField,
  CrossVerificationView,
  Dashboard,
  DashboardReadiness,
  DocumentTypes,
  EditableSettings,
  FieldValue,
  Recalculation,
  FileRecord,
  Finding,
  LapCaseCreate,
  LapCaseDetail,
  LapForm,
  LapVerificationChange,
  LapIncomeAssessment,
  LapIncomeChoice,
  LapVerifications,
  LogicalDocument,
  OutputFormat,
  OutputKind,
  Party,
  PdNote,
  PolicyAssessment,
  QueryItem,
  Readiness,
  ReviewDecisionRequest,
  ReviewItem,
  SessionUser,
  SettingChange,
  SettingsChanges,
  SettingsPublishRequest,
  Spread,
  Stage,
  TxnCategoryRequest,
  TxnRow,
  TxnSummary,
  BankConduct,
  StageProgress,
  UploadResult,
  XvDecisionRequest,
  XvItem,
} from "../../src/api/types";
import { checklistPreview } from "../fixtures/data";
import { usageCalls, usageSummary } from "../fixtures/modelUsage";
import { LAP_FORM, lapLabel } from "../fixtures/lap";
import { applyVerificationChange } from "../fixtures/lapVerifications";
import { applyIncomeChoice } from "../fixtures/lapIncome";
import {
  APPROVAL,
  APPROVAL_MATRIX,
  NO_COMPARISON,
  SAFFRON_POLICY,
  AUDIT,
  TRAIL,
  MESSAGES,
  CONFIG_VERSIONS,
  POLICY_CONFIG,
  USERS,
  ANALYST,
  API,
  CAM,
  CASES,
  DOCUMENTS,
  DOWNLOAD_BYTES,
  FACTS,
  FINDINGS,
  DOCUMENT_TYPES,
  FIELDS,
  EXTRA_DATA,
  KESTREL,
  KESTREL_CHECKLIST,
  KESTREL_QUERIES,
  LOOSE_FILES,
  META,
  ORIEL,
  PD_NOTE,
  POLICY,
  ORIEL_CHECKLIST,
  PAGE_PNG,
  PARTIES,
  REVIEW,
  SAFFRON,
  SPREAD,
  SAFFRON_CHECKLIST,
  DISPLAY_UNITS,
  SETTINGS,
  TAXONOMY,
  VF_CATALOGUE,
  VF_TRIAL,
  XV_DECIDED_AT,
  XV_RULES,
  ZIP_FILES,
  detail,
  kestrelBoard,
  proposal,
  xvDecision,
  xvView,
} from "../fixtures/data";

/** One value of the loan against property form: text, a number, a tick, a list. */
type LapValue = string | number | boolean | string[] | null;

type Reply = {
  status?: number;
  json?: unknown;
  body?: Buffer;
  contentType?: string;
  headers?: Record<string, string>;
};
type Handler = (req: Request, match: RegExpMatchArray) => Reply | Promise<Reply>;

/** engine/api.py: the media type of each download format. */
const DOWNLOAD_TYPES: Record<OutputFormat, string> = {
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  pdf: "application/pdf",
  xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
};
const DOWNLOAD_STEM: Record<OutputKind, string> = { cam: "CAM-draft", pd_note: "PD-note" };

/** A download as engine/api.py answers it: the file as an attachment, named for the case. The
 * header is exposed to the page, which runs on another origin. */
export function attachment(output: OutputKind, caseId: string, format: OutputFormat): Reply {
  return {
    body: DOWNLOAD_BYTES[format],
    contentType: DOWNLOAD_TYPES[format],
    headers: {
      "content-disposition": `attachment; filename="${DOWNLOAD_STEM[output]}-${caseId}.${format}"`,
      "access-control-expose-headers": "content-disposition",
    },
  };
}

export const NOT_YET: Reply = { status: 501, json: { detail: "not implemented yet" } };
const FORBIDDEN: Reply = { status: 403, json: { detail: "role lacks 'comparison.adjudicate'" } };
/** engine/xv.py: only the Credit Manager (finding.escalation) decides an escalated discrepancy. */
const ESCALATED: Reply = {
  status: 403,
  json: { detail: "an escalated discrepancy is decided by the Credit Manager" },
};
const refused = (status: number, detail: string): Reply => ({ status, json: { detail } });
/** A field name as engine/case_types.py keeps it: lower case, words joined by underscores. */
const fieldName = (name: string) =>
  name
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
/** engine/figure_edits.py shown(): an amount in Indian digit grouping. */
const shown = (v: unknown) =>
  typeof v === "number" ? v.toLocaleString("en-IN") : v == null ? "—" : String(v);
/** engine/review.py: every decision on a discrepancy, confirmed or waived, escalated or not, is
 * kept with a comment of at least 3 characters. */
const FINDING_COMMENT_MIN = 3;
const FINDING_COMMENT = "a comment is required for every decision on a discrepancy";
/** engine/xv.py: a discrepancy already with the Credit Manager is not escalated again. */
const ALREADY_ESCALATED = "this discrepancy has already been escalated to the Credit Manager";
/** engine/admin_config.py: a publish needs a note of at least 3 characters. */
const NOTE_MIN = 3;

export class MockApi {
  user: SessionUser = ANALYST;
  cases: CaseSummary[] = structuredClone(CASES);
  details = new Map<string, CaseDetail>(this.cases.map((c) => [c.id, detail(c)]));
  /** Identifiers taken from the documents onto a case, as sent. */
  identifierRecords: { caseId: string; field: string; value: string }[] = [];
  checklists = new Map<string, Readiness>([
    [KESTREL, KESTREL_CHECKLIST],
    [SAFFRON, SAFFRON_CHECKLIST],
    [ORIEL, ORIEL_CHECKLIST],
  ]);
  queries = new Map<string, QueryItem[]>([[KESTREL, KESTREL_QUERIES]]);
  files = new Map<string, FileRecord[]>([[KESTREL, [...ZIP_FILES, ...LOOSE_FILES]]]);
  documents = new Map<string, LogicalDocument[]>([[KESTREL, DOCUMENTS]]);
  fields = new Map<string, FieldValue[]>([[KESTREL, FIELDS]]);
  /** Each case's recalculations after approved changes on the Extractions tab (none unless a test sets them). */
  recalculations = new Map<string, Recalculation[]>();
  extraData = new Map([[KESTREL, EXTRA_DATA]]);
  parties = new Map<string, Party[]>([[KESTREL, PARTIES]]);
  review: ReviewItem[] = structuredClone(REVIEW);
  /** The case trail and the messages recorded; a message sent is added to both, as the engine does. */
  trail = structuredClone(TRAIL);
  messages = structuredClone(MESSAGES);
  /** Figures changed for a check, as sent (engine/figure_edits.py): value, reason, file name. */
  figureEdits: {
    caseId: string;
    fieldId: string;
    value: string;
    reason: string;
    file: string | null;
  }[] = [];
  findings = new Map<string, Finding[]>([[KESTREL, FINDINGS]]);
  facts = new Map<string, CaseFacts>([[KESTREL, FACTS]]);
  /** The spread per case; a case without one answers Kestrel's (F-22). */
  spreads = new Map<string, Spread>();
  /** The classified bank transactions per case, and the conduct of the accounts; a case without any has none. */
  transactions = new Map<string, TxnRow[]>();
  conducts = new Map<string, BankConduct>();
  policy = new Map<string, PolicyAssessment>([
    [KESTREL, POLICY],
    [SAFFRON, SAFFRON_POLICY],
  ]);
  /** The approving authority per case; a case without one answers 503 (matrix not published). */
  authority = new Map<string, ApprovingAuthority>([[KESTREL, APPROVAL]]);
  /** RBL's record compared, per case; none means no record imported yet. */
  comparisons = new Map<string, CaseComparison>();
  /** The CAM templates made beside the default (FRD decision C.4-12). */
  camTemplates: CamTemplate[] = [];
  /** Document types made for an appraisal (F-09.8), as engine/case_types.py keeps them. */
  caseTypes = new Map<string, CaseDocumentType[]>();
  /** Document types saved for every appraisal of one product (F-09.11), as the published
   * configuration keeps them. */
  userTypes: UserDocumentType[] = [];
  /** The transactions, narrowed as the engine narrows them (category, month, account, status, needs_review, q). */
  txnList(caseId: string, p: URLSearchParams): Reply {
    const limit = Number(p.get("limit") ?? 200);
    const q = (p.get("q") ?? "").toLowerCase();
    const items = (this.transactions.get(caseId) ?? []).filter(
      (r) =>
        (!p.get("category") || r.category === p.get("category")) &&
        (!p.get("month") || (r.date ?? "").startsWith(p.get("month")!)) &&
        (!p.get("account") || r.account === p.get("account")) &&
        (p.get("status") !== "manual" || r.method === "manual") &&
        (p.get("needs_review") !== "true" || r.needs_review) &&
        (!q ||
          r.narration.toLowerCase().includes(q) ||
          (r.counterparty ?? "").toLowerCase().includes(q)),
    );
    return { json: { items: items.slice(0, limit), total: items.length, limit, offset: 0 } };
  }

  txnFile(caseId: string, txnId: string, body: TxnCategoryRequest): Reply {
    const row = (this.transactions.get(caseId) ?? []).find((r) => r.txn_id === txnId);
    if (!row) return refused(404, `no transaction '${txnId}' in this case`);
    const cat = TXN_CATALOGUE.find((c) => c.id === body.category);
    if (!cat) return refused(422, `unknown category '${body.category}'`);
    if (cat.direction !== (row.credit ? "credit" : "debit"))
      return refused(
        422,
        `a ${row.credit ? "credit" : "debit"} cannot be filed under ${cat.label.toLowerCase()}`,
      );
    Object.assign(row, {
      category: cat.id,
      category_label: cat.label,
      method: "manual",
      status: "matched",
      confidence: 1,
      needs_review: false,
      candidates: [],
      rule_id: null,
    });
    return { json: row };
  }

  txnClear(caseId: string, txnId: string): Reply {
    const row = (this.transactions.get(caseId) ?? []).find((r) => r.txn_id === txnId);
    if (!row || row.method !== "manual")
      return refused(404, "that transaction has no decision to remove");
    Object.assign(row, {
      category: row.credit ? "other_credit" : "other_debit",
      category_label: row.credit ? "Other credit" : "Other debit",
      method: "rule",
      status: "unmatched",
      confidence: 0,
      needs_review: true,
    });
    return { json: row };
  }

  camTemplateList(): CamTemplates {
    const parts = [
      ["snapshot", "Proposal at a glance"],
      ["borrower_profile", "Borrower profile"],
      ["promoters", "Promoters and management"],
      ["proposal", "Proposal and facilities"],
      ["financial_performance", "Financial performance"],
      ["working_capital", "Assessment of working-capital requirement"],
      ["turnover", "Turnover across sources (GST, income tax and banking)"],
      ["banking", "Banking and account conduct"],
      ["existing_facilities", "Existing facilities and obligations"],
      ["cross_verification", "Cross-verification of sources"],
      ["policy", "Compliance with policy norms"],
      ["documentation", "Documentation status"],
    ].map(([kind, title]) => ({ kind: kind!, id: kind!, title: title! }));
    // engine/cam_templates.py: two built-in templates, both the configured layout.
    const builtIn = (id: string, name: string): CamTemplate => ({
      id,
      name,
      description: null,
      default: true,
      sections: CAM.sections.map((sec) => ({
        id: sec.id,
        title: sec.title,
        purpose: sec.purpose ?? null,
        parts: (sec.parts ?? []).map((p) => p.kind),
      })),
    });
    return {
      templates: [
        builtIn("default", "Default Template One"),
        builtIn("default_two", "Default Template Two"),
        ...this.camTemplates,
      ],
      parts,
      closing: ["Risk Assessment and Rating", "Recommendation"],
    };
  }
  /** What the CAM review was sent, in order (F-23). */
  camCalls: { kind: string; section: string; body: unknown }[] = [];
  /** The draft CAM and the PD note every case answers (F-23, F-24). */
  cam: Cam = structuredClone(CAM);
  pdNote: PdNote = structuredClone(PD_NOTE);
  /** The files downloaded, in order, with the Authorization header each request carried. */
  downloads: { output: OutputKind; format: string; authorization: string | null }[] = [];
  /** The published document types (the board's tests add those of its documents). */
  documentTypes: DocumentTypes = DOCUMENT_TYPES;
  /** The cross-verification board per case (F-19). Decisions and query additions change it as
   * engine/xv.py does; its order, ranks, counts, areas, blocked state, first open blocking
   * discrepancy and top discrepancy are derived from its items on every read, under the enabled
   * rules (`xvRules`, in configured order). A case without one answers an empty board, as a case
   * whose checks have not run does. */
  boards = new Map<string, CrossVerificationView>([[KESTREL, kestrelBoard()]]);
  xvRules = XV_RULES;

  /** Change a CAM section's review, the risk assessment's or the recommendation's. */
  reviewCam(
    sectionId: string,
    change: (review: CamReview, section: CamSection | undefined) => void,
  ) {
    const blank = (): CamReview => ({
      state: "machine",
      paragraphs: [],
      overrides: [],
      requests: [],
    });
    if (sectionId === "summary") {
      this.cam.summary_review = this.cam.summary_review ?? blank();
      change(this.cam.summary_review, undefined);
    } else if (sectionId === "recommendation") {
      this.cam.recommendation_review = this.cam.recommendation_review ?? blank();
      change(this.cam.recommendation_review, undefined);
      if (this.cam.recommendation_review.paragraphs?.length)
        this.cam.recommendation = this.cam.recommendation_review.paragraphs.join("\n\n");
    } else {
      const section = this.cam.sections.find((s) => s.id === sectionId)!;
      section.review = section.review ?? blank();
      change(section.review, section);
    }
  }
  /** Document reads still to answer as "received" before the final state. */
  pendingReads = new Map<string, number>();
  proposal: CaseProposal = proposal();
  /** The published configuration versions, newest first; a publish from Settings adds one. */
  configVersions: ConfigVersion[] = CONFIG_VERSIONS.map((v) => ({ ...v, origin: "cli" }));
  /** Administration > Model usage: the summary and the call log the engine reads together. */
  modelUsage = usageSummary();
  modelCalls = usageCalls();
  /** The settings an Administrator edits, as the version in force has them (F-00.6). */
  settings: EditableSettings = structuredClone(SETTINGS);
  /** What the rule editor builds from. The older rules run by default, so nothing is editable
   * whole; a test that edits verification fields sets VF_CATALOGUE (and VF_RULES). */
  verificationCatalogue: VerificationCatalogue = {
    ...structuredClone(VF_CATALOGUE),
    legacy_rules: true,
  };
  /** Problems the engine finds in any change, for a test to set: a preview lists them and a
   * publish is refused with them. */
  settingsProblems: string[] = [];
  /** What a publish reports: the cases re-checked and those that could not be. */
  casesRerun = 3;
  casesFailed: string[] = [];
  /** The loan against property form (GET /api/lap/form). */
  lapForm: LapForm = structuredClone(LAP_FORM);
  /** Loan against property cases created from the form, with what each was created with. */
  lapCases = new Map<string, LapCaseDetail>();
  /** The changes made to those cases after creation, as the engine's decision log would hold them. */
  lapChanges: {
    caseId: string;
    kind: string;
    key: string | null;
    reason: string;
    values: Record<string, LapValue> | undefined;
  }[] = [];
  /** The verifications of loan against property cases (GET /api/lap/cases/{id}/verifications). */
  lapVerifications = new Map<string, LapVerifications>();
  /** The changes made to them, as the engine's decision log would hold them. */
  verificationChanges: { caseId: string; taskId: string; body: Partial<LapVerificationChange> }[] =
    [];
  /** The income by program of loan against property cases (GET /api/lap/cases/{id}/income). */
  lapIncome = new Map<string, LapIncomeAssessment>();
  /** The choices made on them, as the engine's decision log would hold them. */
  incomeChoices: { caseId: string; key: string; body: LapIncomeChoice }[] = [];
  /** Requests received, as "METHOD /path" with the parsed JSON body if any. */
  calls: { key: string; body: unknown }[] = [];
  overrides: [string, RegExp, Handler][] = [];

  /** Replace one endpoint's answer, e.g. on("POST", /^\/api\/cases\/proposals$/, () => NOT_YET). */
  on(method: string, path: RegExp, handler: Handler) {
    this.overrides.unshift([method, path, handler]);
    return this;
  }

  called(method: string, path: string) {
    return this.calls.filter((c) => c.key === `${method} ${path}`);
  }

  /** The stage progress, derived from the mock's documents and checklist as the engine does. */
  /** engine/dashboard.py: one page of the cases in flight (newest first), filtered, with the counts over every case. */
  dashboard(p: URLSearchParams): Dashboard {
    const limit = Number(p.get("limit") ?? 10);
    const offset = Number(p.get("offset") ?? 0);
    const stage = p.get("stage") ?? "";
    const mine = p.get("mine") === "true";
    const review = p.get("review") === "true";
    const all = this.cases;
    const matching = all.filter(
      (c) =>
        (stage ? c.stage === stage : c.stage !== "Completed") &&
        (!mine || c.rm === this.user.name) &&
        (!review || c.open_review_items > 0),
    );
    const inProgress = all.filter((c) => c.stage !== "Completed");
    const byStage = new Map<Stage, number>();
    for (const c of all) byStage.set(c.stage, (byStage.get(c.stage) ?? 0) + 1);
    const flagged = all
      .filter((c) => c.open_review_items > 0)
      .sort((a, b) => b.open_review_items - a.open_review_items);
    return {
      items: matching.slice(offset, offset + limit),
      total: matching.length,
      offset,
      limit,
      cases: all.length,
      in_progress: inProgress.length,
      borrowers: new Set(inProgress.map((c) => c.borrower)).size,
      open_review_items: all.reduce((n, c) => n + c.open_review_items, 0),
      stages: [...byStage].map(([s, count]) => ({ stage: s, count })),
      flagged: flagged.length,
      attention: flagged.slice(0, 3),
      names: Object.fromEntries(all.map((c) => [c.id, c.borrower])),
    };
  }

  /** engine/dashboard.py: ready for credit and open blocking items over the cases in progress. */
  dashboardReadiness(): DashboardReadiness {
    const inProgress = this.cases.filter((c) => c.stage !== "Completed");
    const lists = inProgress.map((c) => this.checklists.get(c.id));
    return {
      in_progress: inProgress.length,
      ready: lists.filter((r) => r?.ready_for_credit).length,
      blocking: lists.reduce((n, r) => n + (r?.blocking_open ?? 0), 0),
    };
  }

  progress(caseId: string): CaseProgress {
    const docs = (this.documents.get(caseId) ?? []).filter(
      (d) => d.status !== "duplicate" && d.status !== "superseded",
    );
    const classified = docs.filter((d) =>
      ["classified", "extracted", "accepted", "in_review"].includes(d.status),
    );
    const blocked = docs.filter((d) => d.status === "unclassified" || d.status === "in_exception");
    const busy = docs.some((d) => ["received", "graded", "split"].includes(d.status));
    const items = this.checklists.get(caseId)?.items ?? [];
    const status = (started: boolean, running: boolean, attention: number, done: boolean) =>
      !started
        ? ("not_started" as const)
        : running
          ? ("in_progress" as const)
          : attention > 0 || !done
            ? ("needs_attention" as const)
            : ("done" as const);
    const documents: StageProgress = {
      key: "documents",
      done: classified.length,
      total: docs.length,
      attention: blocked.length,
      status: status(docs.length > 0, busy, blocked.length, true),
    };
    const inReview = classified.filter((d) => d.status === "in_review").length;
    const extraction: StageProgress = {
      key: "extraction",
      done: classified.filter((d) => d.status === "accepted").length,
      total: classified.length,
      attention: inReview,
      status: status(classified.length > 0, false, inReview, true),
    };
    const open = items.filter((i) => i.status === "missing" || i.status === "insufficient");
    const completeness: StageProgress = {
      key: "completeness",
      done: items.filter((i) => i.status === "satisfied" || i.status === "waived").length,
      total: items.length,
      attention: open.length,
      status: status(docs.length > 0, busy, 0, this.checklists.get(caseId)?.gate_met ?? false),
    };
    const later = (key: StageProgress["key"]): StageProgress => ({
      key,
      status: "not_started",
      done: 0,
      total: 0,
      attention: 0,
    });
    // A product with a tab list neither counts nor points at the stages of the tabs it hides
    // (engine/progress.py `_shown_stages`).
    const tabs = META.products.find((p) => p.id === this.details.get(caseId)?.product)?.tabs;
    const stages = [
      documents,
      extraction,
      completeness,
      later("cross_verification"),
      later("policy"),
      later("outputs"),
    ].filter(
      (s) => !tabs || tabs.includes(s.key === "cross_verification" ? "crossVerification" : s.key),
    );
    const names = ["Documents", "Extraction", "Completeness", "CrossVerification"] as const;
    const first = stages.findIndex((s) => s.status !== "done");
    return {
      case_id: caseId,
      stage: docs.length === 0 ? "Intake" : names[Math.min(first, 3)]!,
      stages,
    };
  }

  private routes(): [string, RegExp, Handler][] {
    const id = "([^/]+)";
    const one =
      <T>(map: Map<string, T>, fallback: T): Handler =>
      (_req, m) => ({ json: map.get(decodeURIComponent(m[1]!)) ?? fallback });
    return [
      ...this.overrides,
      ["GET", /^\/api\/auth\/session$/, () => ({ json: this.user })],
      [
        "POST",
        /^\/api\/auth\/login$/,
        () => ({ json: { token: "session-token", user: this.user } }),
      ],
      ["POST", /^\/api\/auth\/logout$/, () => ({ status: 204 })],
      ["GET", /^\/api\/meta$/, () => ({ json: META })],
      [
        "GET",
        /^\/api\/config\/display-unit$/,
        () => {
          const spec = DISPLAY_UNITS[this.settings.display.unit];
          return { json: { unit: this.settings.display.unit, ...spec } };
        },
      ],
      ["GET", /^\/api\/config\/document-types$/, () => ({ json: this.documentTypes })],
      ["GET", /^\/api\/config\/checklist-taxonomy$/, () => ({ json: TAXONOMY })],
      ["GET", /^\/api\/config\/policy$/, () => ({ json: POLICY_CONFIG })],
      ["GET", /^\/api\/config\/versions$/, () => ({ json: this.configVersions })],
      [
        "GET",
        /^\/api\/config\/version$/,
        () => ({ json: { published_at: "2026-10-01T09:30:00Z", author: "admin" } }),
      ],
      [
        "GET",
        /^\/api\/admin\/settings$/,
        () => (this.can("config.read") ? { json: this.settings } : this.denied("config.read")),
      ],
      [
        "POST",
        /^\/api\/admin\/settings\/preview$/,
        (req) => {
          if (!this.can("config.publish")) return this.denied("config.publish");
          const { changes, problems } = this.applySettings(req.postDataJSON() as SettingsChanges);
          return { json: { changes, problems } };
        },
      ],
      [
        "GET",
        /^\/api\/admin\/verification-fields$/,
        () =>
          this.can("config.read")
            ? { json: this.verificationCatalogue }
            : this.denied("config.read"),
      ],
      [
        "POST",
        /^\/api\/admin\/verification-fields\/check$/,
        (req) =>
          this.can("config.publish")
            ? { json: { problems: this.fieldProblems(req.postDataJSON() as FieldDraft) } }
            : this.denied("config.publish"),
      ],
      [
        "POST",
        /^\/api\/admin\/verification-fields\/try$/,
        (req) => {
          if (!this.can("config.publish")) return this.denied("config.publish");
          const problems = this.fieldProblems(req.postDataJSON() as FieldDraft);
          return { json: problems.length ? { problems } : VF_TRIAL };
        },
      ],
      [
        "POST",
        /^\/api\/admin\/settings\/publish$/,
        (req) => this.publishSettings(req.postDataJSON() as SettingsPublishRequest),
      ],
      [
        "GET",
        /^\/api\/admin\/model-usage\/summary$/,
        () =>
          this.can("model_usage.read")
            ? { json: this.modelUsage }
            : this.denied("model_usage.read"),
      ],
      [
        "GET",
        /^\/api\/admin\/model-usage\/calls$/,
        (req) => {
          if (!this.can("model_usage.read")) return this.denied("model_usage.read");
          const q = new URL(req.url()).searchParams;
          const rows = this.modelCalls.filter(
            (c) =>
              (!q.get("service") || c.service === q.get("service")) &&
              (!q.get("task") || c.task === q.get("task")) &&
              (!q.get("status") || c.status === q.get("status")) &&
              (!q.get("kind") || (c.kind ?? c.error_code) === q.get("kind")) &&
              (!q.get("case_ref") || c.case_ref === q.get("case_ref")),
          );
          const offset = Number(q.get("offset") ?? 0);
          const limit = Number(q.get("limit") ?? 50);
          return {
            json: {
              total: rows.length,
              rows: rows.slice(offset, offset + limit),
              unavailable: this.modelUsage.unavailable ?? [],
            },
          };
        },
      ],
      ["GET", /^\/api\/users$/, () => ({ json: USERS })],
      ["GET", /^\/api\/audit$/, () => ({ json: AUDIT })],
      ["GET", new RegExp(`^/api/cases/${id}/trail$`), () => ({ json: this.trail })],
      [
        "GET",
        new RegExp(`^/api/cases/${id}/messages$`),
        (_req, m) => ({
          json: this.messages.filter((x) => x.case_id === decodeURIComponent(m[1]!)),
        }),
      ],
      [
        "POST",
        new RegExp(`^/api/cases/${id}/messages$`),
        (req, m) => {
          const body = req.postDataJSON() as { to: string; subject: string; body: string };
          const caseId = decodeURIComponent(m[1]!);
          const at = new Date().toISOString();
          const sent = {
            id: this.messages.length + 1,
            case_id: caseId,
            ...body,
            status: "recorded" as const,
            created_at: at,
            created_by: this.user.id,
          };
          this.messages.unshift(sent);
          this.trail.entries.unshift({
            seq: Math.max(...this.trail.entries.map((e) => e.seq)) + 1,
            at,
            actor: this.user.id,
            actor_name: this.user.name,
            case_id: caseId,
            action: "message.send",
            detail: { outbox_id: sent.id, to: sent.to, subject: sent.subject },
          });
          return { json: sent };
        },
      ],
      ["GET", /^\/api\/cases$/, () => ({ json: this.cases })],
      [
        "POST",
        /^\/api\/cases\/proposals$/,
        (req) => ({ json: this.propose(req.postDataJSON() as ProposalRequest) }),
      ],
      [
        "GET",
        /^\/api\/dashboard$/,
        (req) => ({ json: this.dashboard(new URL(req.url()).searchParams) }),
      ],
      ["GET", /^\/api\/dashboard\/readiness$/, () => ({ json: this.dashboardReadiness() })],
      ["POST", /^\/api\/cases\/proposals$/, () => ({ json: this.proposal })],
      [
        "POST",
        /^\/api\/cases\/checklist-preview$/,
        (req) => ({ json: checklistPreview(req.postDataJSON() as ChecklistPreviewRequest) }),
      ],
      ["POST", /^\/api\/cases$/, (req) => this.create(req.postDataJSON() as CaseCreate)],
      ["GET", /^\/api\/lap\/form$/, () => ({ json: this.lapForm })],
      ["POST", /^\/api\/lap\/cases$/, (req) => this.createLap(req.postDataJSON() as LapCaseCreate)],
      [
        "GET",
        new RegExp(`^/api/lap/cases/${id}$`),
        (_req, m) => {
          const c = this.lapCases.get(decodeURIComponent(m[1]!));
          return c
            ? { json: c }
            : { status: 404, json: { detail: "no loan against property case" } };
        },
      ],
      [
        "PUT",
        new RegExp(`^/api/lap/cases/${id}/applicants/${id}$`),
        (req, m) => this.changeLap(m[1]!, "applicant", m[2]!, req.postDataJSON()),
      ],
      [
        "POST",
        new RegExp(`^/api/lap/cases/${id}/applicants$`),
        (req, m) => this.changeLap(m[1]!, "add", null, req.postDataJSON()),
      ],
      [
        "POST",
        new RegExp(`^/api/lap/cases/${id}/applicants/${id}/removal$`),
        (req, m) => this.changeLap(m[1]!, "remove", m[2]!, req.postDataJSON()),
      ],
      [
        "PUT",
        new RegExp(`^/api/lap/cases/${id}/properties/${id}$`),
        (req, m) => this.changeLap(m[1]!, "property", m[2]!, req.postDataJSON()),
      ],
      [
        "PUT",
        new RegExp(`^/api/lap/cases/${id}/loan$`),
        (req, m) => this.changeLap(m[1]!, "loan", null, req.postDataJSON()),
      ],
      [
        "GET",
        new RegExp(`^/api/lap/cases/${id}/verifications$`),
        (_req, m) => {
          const view = this.lapVerifications.get(decodeURIComponent(m[1]!));
          return view ? { json: view } : refused(404, "no loan against property form");
        },
      ],
      [
        "PATCH",
        new RegExp(`^/api/lap/cases/${id}/verifications/${id}$`),
        (req, m) => this.changeVerification(m[1]!, m[2]!, req.postDataJSON()),
      ],
      [
        "GET",
        new RegExp(`^/api/lap/cases/${id}/income$`),
        (_req, m) => {
          if (!this.can("finding.read")) return this.denied("finding.read");
          const view = this.lapIncome.get(decodeURIComponent(m[1]!));
          return view ? { json: view } : refused(404, "no loan against property form");
        },
      ],
      [
        "PUT",
        new RegExp(`^/api/lap/cases/${id}/income/${id}$`),
        (req, m) => this.chooseIncome(m[1]!, m[2]!, req.postDataJSON()),
      ],
      ["POST", /^\/api\/cases\/intake$/, (req) => this.intake(req)],
      [
        "GET",
        new RegExp(`^/api/cases/${id}$`),
        (_req, m) => {
          const c = this.details.get(decodeURIComponent(m[1]!));
          return c ? { json: c } : { status: 404, json: { detail: "no case" } };
        },
      ],
      [
        "DELETE",
        new RegExp(`^/api/cases/${id}$`),
        (_req, m) => {
          const caseId = decodeURIComponent(m[1]!);
          if (!this.details.has(caseId)) return { status: 404, json: { detail: "no case" } };
          this.details.delete(caseId);
          this.cases = this.cases.filter((c) => c.id !== caseId);
          return { status: 204 };
        },
      ],
      [
        "GET",
        new RegExp(`^/api/cases/${id}/progress$`),
        (_req, m) => ({ json: this.progress(decodeURIComponent(m[1]!)) }),
      ],
      [
        "GET",
        new RegExp(`^/api/cases/${id}/checklist$`),
        one(this.checklists, {
          score_pct: 0,
          gate_pct: 85,
          gate_met: false,
          blocking_open: 0,
          provisional: true,
          ready_for_credit: false,
          items: [],
        } satisfies Readiness),
      ],
      ["GET", new RegExp(`^/api/cases/${id}/queries$`), one(this.queries, [])],
      ["GET", new RegExp(`^/api/cases/${id}/files$`), one(this.files, [])],
      ["POST", new RegExp(`^/api/cases/${id}/files$`), (req, m) => this.upload(req, m[1]!)],
      [
        "DELETE",
        new RegExp(`^/api/cases/${id}/files/([^/]+)$`),
        (_req, m) => this.removeFile(m[1]!, m[2]!),
      ],
      [
        "POST",
        new RegExp(`^/api/cases/${id}/files/([^/]+)/replace$`),
        (req, m) => {
          const gone = this.removeFile(m[1]!, m[2]!);
          return gone.status === 204 ? this.upload(req, m[1]!) : gone;
        },
      ],
      [
        "GET",
        new RegExp(`^/api/cases/${id}/documents$`),
        (_req, m) => {
          const caseId = decodeURIComponent(m[1]!);
          const docs = this.documents.get(caseId) ?? [];
          const pending = this.pendingReads.get(caseId) ?? 0;
          if (pending > 0) {
            this.pendingReads.set(caseId, pending - 1);
            return { json: docs.map((d) => ({ ...d, status: "received" })) };
          }
          return { json: docs };
        },
      ],
      [
        "GET",
        new RegExp(`^/api/cases/${id}/documents/${id}/pages/(\\d+)$`),
        () => ({ body: PAGE_PNG, contentType: "image/png" }),
      ],
      [
        "POST",
        new RegExp(`^/api/cases/${id}/identifiers/(pan|gstin|cin)$`),
        (req, m) => {
          // As the engine: the value goes on the case with the document it came from.
          const c = this.details.get(decodeURIComponent(m[1]!));
          if (!c) return { status: 404, json: { detail: "no case" } };
          const field = m[2] as "pan" | "gstin" | "cin";
          const value = String((req.postDataJSON() as { value: string }).value).toUpperCase();
          this.identifierRecords.push({ caseId: c.id, field, value });
          const updated = {
            ...c,
            [field]: value,
            header: { ...c.header, [field]: { value, proposed: c[field], source: "document" } },
          };
          this.details.set(c.id, updated);
          return { json: updated };
        },
      ],
      ["GET", new RegExp(`^/api/cases/${id}/fields$`), one(this.fields, [])],
      ["GET", new RegExp(`^/api/cases/${id}/recalculations$`), one(this.recalculations, [])],
      ["GET", new RegExp(`^/api/cases/${id}/extra-data$`), one(this.extraData, [])],
      ["GET", new RegExp(`^/api/cases/${id}/parties$`), one(this.parties, [])],
      ["GET", new RegExp(`^/api/cases/${id}/findings$`), one(this.findings, [])],
      [
        "GET",
        new RegExp(`^/api/cases/${id}/cross-verification$`),
        (_req, m) => this.board(decodeURIComponent(m[1]!)),
      ],
      [
        "POST",
        new RegExp(`^/api/cases/${id}/cross-verification/findings/${id}/decision$`),
        (req, m) =>
          this.decideFinding(
            decodeURIComponent(m[1]!),
            decodeURIComponent(m[2]!),
            req.postDataJSON() as XvDecisionRequest,
          ),
      ],
      [
        "POST",
        new RegExp(`^/api/cases/${id}/cross-verification/findings/${id}/query$`),
        (_req, m) => this.addFindingQuery(decodeURIComponent(m[1]!), decodeURIComponent(m[2]!)),
      ],
      [
        "GET",
        new RegExp(`^/api/cases/${id}/transactions/summary$`),
        (_req, m) => ({
          json: txnSummary(
            decodeURIComponent(m[1]!),
            this.transactions.get(decodeURIComponent(m[1]!)) ?? [],
          ),
        }),
      ],
      [
        "GET",
        new RegExp(`^/api/cases/${id}/transactions/conduct$`),
        (_req, m) => ({
          json:
            this.conducts.get(decodeURIComponent(m[1]!)) ?? emptyConduct(decodeURIComponent(m[1]!)),
        }),
      ],
      [
        "GET",
        new RegExp(`^/api/cases/${id}/transactions$`),
        (req, m) => this.txnList(decodeURIComponent(m[1]!), new URL(req.url()).searchParams),
      ],
      [
        "PUT",
        new RegExp(`^/api/cases/${id}/transactions/${id}/category$`),
        (req, m) =>
          this.txnFile(
            decodeURIComponent(m[1]!),
            decodeURIComponent(m[2]!),
            req.postDataJSON() as TxnCategoryRequest,
          ),
      ],
      [
        "DELETE",
        new RegExp(`^/api/cases/${id}/transactions/${id}/category$`),
        (_req, m) => this.txnClear(decodeURIComponent(m[1]!), decodeURIComponent(m[2]!)),
      ],
      [
        "GET",
        new RegExp(`^/api/cases/${id}/spread$`),
        (_req, m) => ({ json: this.spreads.get(decodeURIComponent(m[1]!)) ?? SPREAD }),
      ],
      ["GET", new RegExp(`^/api/cases/${id}/cam$`), () => ({ json: this.cam })],
      // CAM templates (FRD decision C.4-12): the default and those made here.
      ["GET", /^\/api\/cam\/templates$/, () => ({ json: this.camTemplateList() })],
      [
        "POST",
        /^\/api\/cam\/templates$/,
        (req) => {
          const body = req.postDataJSON() as CamTemplateCreate;
          this.camCalls.push({ kind: "template", section: "", body });
          if (this.camTemplates.some((x) => x.name.toLowerCase() === body.name.toLowerCase()))
            return {
              status: 409,
              json: { detail: `A template named “${body.name}” already exists.` },
            };
          const made: CamTemplate = {
            id: `tpl-${this.camTemplates.length + 1}`,
            name: body.name,
            description: body.description || null,
            default: false,
            created_by: "ananya-krishnan",
            created_by_name: "Ananya Krishnan",
            created_at: "2026-10-21T10:00:00.000+00:00",
            sections: body.sections.map((sec, i) => ({ ...sec, id: `s${i + 1}` })),
          };
          this.camTemplates.push(made);
          return { status: 201, json: made };
        },
      ],
      [
        "PUT",
        new RegExp(`^/api/cases/${id}/cam/template$`),
        (req) => {
          const { template_id } = req.postDataJSON() as { template_id: string };
          this.camCalls.push({ kind: "choose", section: "", body: { template_id } });
          const tpl = this.camTemplateList().templates.find((x) => x.id === template_id);
          if (!tpl) return { status: 404, json: { detail: `no template '${template_id}'` } };
          this.cam = { ...this.cam, template_id: tpl.id, template_name: tpl.name };
          if (!tpl.default)
            this.cam.sections = tpl.sections.map((sec, i) => ({
              id: sec.id,
              number: i + 1,
              title: sec.title,
              purpose: sec.purpose ?? null,
              blocks: [],
              parts: [],
              blank: (sec.parts ?? []).length === 0,
              empty:
                (sec.parts ?? []).length === 0
                  ? "For the analyst to write."
                  : "Nothing on file yet.",
              review: { state: "machine", paragraphs: [], overrides: [], requests: [] },
            }));
          return { json: this.cam };
        },
      ],
      // The CAM review (F-23), applied as engine/cam_review.py lays it over the draft.
      [
        "PUT",
        new RegExp(`^/api/cases/${id}/cam/sections/${id}/words$`),
        (req, m) => {
          const body = req.postDataJSON() as {
            paragraphs: string[];
            source?: string;
            model?: string;
          };
          this.camCalls.push({ kind: "words", section: decodeURIComponent(m[2]!), body });
          this.reviewCam(decodeURIComponent(m[2]!), (r, section) => {
            r.state = body.source === "copilot" ? "regenerated" : "edited";
            r.by = "ananya-krishnan";
            r.by_name = "Ananya Krishnan";
            r.at = "2026-10-19T10:00:00.000+00:00";
            r.model = body.source === "copilot" ? (body.model ?? null) : null;
            r.paragraphs = body.paragraphs;
            if (section) {
              const left = [...body.paragraphs];
              section.blocks = (section.blocks ?? []).map((b) =>
                b.kind === "paragraph" && b.paragraph && left.length
                  ? { ...b, paragraph: { ...b.paragraph, text: left.shift()! } }
                  : b,
              );
            }
          });
          return { json: this.cam };
        },
      ],
      [
        "POST",
        new RegExp(`^/api/cases/${id}/cam/sections/${id}/overrides$`),
        (req, m) => {
          const body = req.postDataJSON() as {
            figure: string;
            original: string;
            value: string;
            reason: string;
          };
          this.camCalls.push({ kind: "override", section: decodeURIComponent(m[2]!), body });
          this.reviewCam(decodeURIComponent(m[2]!), (r) => {
            r.overrides = [
              ...(r.overrides ?? []),
              {
                id: `ov-${(r.overrides ?? []).length + 1}`,
                ...body,
                by: "ananya-krishnan",
                by_name: "Ananya Krishnan",
                at: "2026-10-19T10:00:00.000+00:00",
              },
            ];
          });
          return { json: this.cam };
        },
      ],
      [
        "POST",
        new RegExp(`^/api/cases/${id}/cam/sections/${id}/requests$`),
        (req, m) => {
          const body = req.postDataJSON() as { text: string };
          this.camCalls.push({ kind: "request", section: decodeURIComponent(m[2]!), body });
          this.reviewCam(decodeURIComponent(m[2]!), (r) => {
            r.requests = [
              ...(r.requests ?? []),
              {
                id: `rq-${(r.requests ?? []).length + 1}`,
                text: body.text,
                by: "ananya-krishnan",
                by_name: "Ananya Krishnan",
                at: "2026-10-19T10:00:00.000+00:00",
              },
            ];
          });
          return { json: this.cam };
        },
      ],
      [
        "POST",
        new RegExp(`^/api/cases/${id}/cam/sections/${id}/regenerate$`),
        (req, m) => {
          const body = req.postDataJSON() as { instruction: string };
          this.camCalls.push({ kind: "regenerate", section: decodeURIComponent(m[2]!), body });
          if (!this.cam.copilot)
            return {
              status: 503,
              json: { detail: "The copilot is not configured: its key is not set." },
            };
          const section = this.cam.sections.find((s) => s.id === decodeURIComponent(m[2]!));
          const words = (section?.blocks ?? [])
            .filter((b) => b.kind === "paragraph")
            .map((b) => b.paragraph!.text);
          return {
            json: {
              paragraphs: words.map((w) => `Redrafted: ${w}`),
              model: "gpt-5.4-nano",
              recorded: false,
            },
          };
        },
      ],
      ["GET", new RegExp(`^/api/cases/${id}/pd-note$`), () => ({ json: this.pdNote })],
      [
        "GET",
        new RegExp(`^/api/cases/${id}/(cam|pd-note)/download$`),
        (req, m) =>
          this.download(req, decodeURIComponent(m[1]!), m[2] === "cam" ? "cam" : "pd_note"),
      ],
      [
        "GET",
        new RegExp(`^/api/cases/${id}/policy$`),
        (_req, m) => {
          const caseId = decodeURIComponent(m[1]!);
          return { json: this.policy.get(caseId) ?? { case_id: caseId, period: null, norms: [] } };
        },
      ],
      [
        "GET",
        new RegExp(`^/api/cases/${id}/approving-authority$`),
        (_req, m) => {
          const found = this.authority.get(decodeURIComponent(m[1]!));
          return found
            ? { json: found }
            : { status: 503, json: { detail: "approval matrix not published" } };
        },
      ],
      ["GET", /^\/api\/config\/approval-matrix$/, () => ({ json: APPROVAL_MATRIX })],
      [
        "GET",
        new RegExp(`^/api/cases/${id}/comparison$`),
        (_req, m) => {
          if (!this.user.permissions.includes("comparison.adjudicate")) return FORBIDDEN;
          const caseId = decodeURIComponent(m[1]!);
          return { json: this.comparisons.get(caseId) ?? { ...NO_COMPARISON, case_id: caseId } };
        },
      ],
      [
        "POST",
        new RegExp(`^/api/cases/${id}/reference/confirm$`),
        (_req, m) => this.confirm(decodeURIComponent(m[1]!)),
      ],
      [
        "PUT",
        new RegExp(`^/api/cases/${id}/comparison/${id}/${id}/adjudication$`),
        (req, m) =>
          this.adjudicate(
            decodeURIComponent(m[1]!),
            decodeURIComponent(m[2]!),
            decodeURIComponent(m[3]!),
            req.postDataJSON() as AdjudicationRequest,
          ),
      ],
      [
        "GET",
        new RegExp(`^/api/cases/${id}/facts$`),
        (_req, m) => {
          const caseId = decodeURIComponent(m[1]!);
          return {
            json: this.facts.get(caseId) ?? {
              ...FACTS,
              case_id: caseId,
              turnover: [],
              credits: [],
              obligations: [],
              accounts: [],
            },
          };
        },
      ],
      [
        "GET",
        /^\/api\/review$/,
        (req) => {
          const all = new URL(req.url()).searchParams.get("include_decided") === "true";
          return { json: all ? this.review : this.review.filter((r) => r.status === "open") };
        },
      ],
      [
        "POST",
        new RegExp(`^/api/review/${id}/decision$`),
        (req, m) => this.decide(m[1]!, req.postDataJSON() as ReviewDecisionRequest),
      ],
      // Case document types (F-09.8 to F-09.10), refused as engine/case_types.py refuses them.
      [
        "GET",
        new RegExp(`^/api/cases/${id}/document-types$`),
        (_req, m) => ({ json: this.caseTypes.get(decodeURIComponent(m[1]!)) ?? [] }),
      ],
      [
        "POST",
        new RegExp(`^/api/cases/${id}/document-types$`),
        (req, m) => {
          const caseId = decodeURIComponent(m[1]!);
          const body = req.postDataJSON() as NewCaseDocumentType;
          const file = this.fileNameOf(caseId, body.document_id);
          if (file === undefined)
            return refused(404, `no document '${body.document_id}' on this case`);
          const reply = this.makeCaseType(caseId, body);
          // engine/api.py: a type made on the Files page is also saved for the product, with the
          // name of the file it was made on (F-09.11).
          if (reply.status === 201) this.saveUserType(caseId, reply.json as CaseDocumentType, file);
          return reply;
        },
      ],
      [
        "POST",
        new RegExp(`^/api/cases/${id}/document-types/${id}/mappings$`),
        (req, m) =>
          this.mapCaseType(
            decodeURIComponent(m[1]!),
            decodeURIComponent(m[2]!),
            req.postDataJSON() as NewCaseTypeMapping,
          ),
      ],
      // User-defined document types (F-09.11), as engine/api.py answers them.
      [
        "GET",
        /^\/api\/user-document-types$/,
        (req) => {
          const product = new URL(req.url()).searchParams.get("product");
          return { json: this.userTypes.filter((u) => !product || u.product === product) };
        },
      ],
      [
        "GET",
        new RegExp(`^/api/cases/${id}/user-document-types$`),
        (_req, m) => {
          const product = this.details.get(decodeURIComponent(m[1]!))?.product;
          if (!product) return refused(404, "no case");
          return { json: this.userTypes.filter((u) => u.product === product) };
        },
      ],
      [
        "POST",
        new RegExp(`^/api/cases/${id}/user-document-types/${id}/use$`),
        (_req, m) => this.useUserType(decodeURIComponent(m[1]!), decodeURIComponent(m[2]!)),
      ],
      [
        "GET",
        /^\/api\/admin\/case-document-types$/,
        () => ({
          json: [...this.caseTypes.values()].flat().map((c) => ({
            name: c.name,
            description: c.description ?? null,
            fields: c.fields ?? [],
            cases: 1,
            documents: 1,
            first_made: c.made_at,
            last_made: c.made_at,
          })),
        }),
      ],
      [
        "POST",
        new RegExp(`^/api/cases/${id}/fields/${id}/edit$`),
        (req, m) =>
          this.editField(
            decodeURIComponent(m[1]!),
            decodeURIComponent(m[2]!),
            req.postDataBuffer()?.toString("latin1") ?? "",
          ),
      ],
      [
        "GET",
        new RegExp(`^/api/review/${id}/attachment$`),
        (_req, m) => {
          const item = this.review.find((r) => r.id === decodeURIComponent(m[1]!));
          const paper = item?.edit?.attachment;
          if (!paper) return refused(404, "this change has no attachment");
          return {
            body: Buffer.from("%PDF-1.7\n"),
            contentType: paper.content_type,
            headers: {
              "content-disposition": `inline; filename="${paper.name}"`,
              "access-control-expose-headers": "content-disposition",
            },
          };
        },
      ],
    ];
  }

  /** F-00.6: the changes applied to the settings in force, as engine/admin_config.py applies
   * them: each value that differs, in order, with its label and its value before and after; the
   * problems the test set; "Nothing has changed." when nothing would. */
  /** The engine's check of a draft rule, as far as the screen relies on it: every source reads
   * something, and a name is compared only by a name method. */
  private fieldProblems(draft: FieldDraft): string[] {
    const f = draft.field as unknown as VerificationField;
    const problems: string[] = [];
    (f.sources ?? []).forEach((src, i) => {
      if (!src.from && !src.derive)
        problems.push(
          `Source ${i + 1}: choose what the source reads: a document's value or a computed one`,
        );
    });
    if (!f.title?.trim()) problems.push("title: give the rule a title");
    return problems;
  }

  private applySettings(body: SettingsChanges) {
    const next = structuredClone(this.settings);
    const changes: SettingChange[] = [];
    const problems: string[] = [];
    const add = (
      section: SettingChange["section"],
      item: string,
      label: string,
      field: string,
      before: SettingChange["before"],
      after: SettingChange["after"],
      unit: string | null = null,
    ) => changes.push({ section, item, label, field, unit, before, after });
    const authority = (key: string | null | undefined) =>
      key ? (next.matrix.authorities.find((a) => a.key === key)?.label ?? key) : null;
    for (const [key, value] of Object.entries(body.tolerances ?? {})) {
      const x = next.tolerances.find((t) => t.key === key);
      if (!x) problems.push(`There is no tolerance '${key}'.`);
      else if (value !== x.value) {
        add("tolerances", key, x.label, "value", x.value, value, x.unit);
        x.value = value;
      }
    }
    for (const [key, change] of Object.entries(body.ratios ?? {})) {
      const r = next.ratios.find((x) => x.key === key);
      if (!r) {
        problems.push(`There is no financial ratio '${key}'.`);
        continue;
      }
      for (const field of ["acceptable", "marginal"] as const) {
        const after = change[field];
        if (typeof after === "number" && after !== r[field]) {
          add("policy", key, r.label, field, r[field], after, r.unit);
          r[field] = after;
        }
      }
    }
    for (const [id, value] of Object.entries(body.norms ?? {})) {
      const n = next.norms.find((x) => x.id === id);
      if (!n) problems.push(`There is no policy norm '${id}'.`);
      else if (value !== n.threshold) {
        add("policy", id, `${n.id} ${n.label}`, "threshold", n.threshold, value, n.unit);
        if (id === "EL-05") {
          // The turnover method's requirement follows the norm: the norm plus the 5% margin.
          const label = "Turnover method: working-capital requirement";
          add("policy", "working_capital", label, "turnover_requirement_pct", 25, value + 5, "%");
        }
        n.threshold = value;
      }
    }
    for (const [id, change] of Object.entries(body.rules ?? {})) {
      const r = next.rules.find((x) => x.id === id);
      if (!r) {
        problems.push(`There is no cross-verification rule '${id}'.`);
        continue;
      }
      for (const field of ["enabled", "severity", "blocking"] as const) {
        const after = change[field];
        if (after !== undefined && after !== null && after !== r[field]) {
          add("crosschecks", id, `${r.id} ${r.title}`, field, r[field], after);
          Object.assign(r, { [field]: after });
        }
      }
    }
    // Verification fields edited whole: a new one is "added"; an edited one, a change per value moved.
    const fieldsHeld = this.verificationCatalogue.fields;
    for (const [id, raw] of Object.entries(body.verification_fields ?? {})) {
      const f = raw as unknown as VerificationField;
      const old = fieldsHeld.find((x) => x.id === id);
      if (!old) {
        add("verification_fields", id, `${id} ${f.title}`, "added", null, f.title);
        continue;
      }
      const leaves = (v: unknown, path: string, out: Record<string, unknown>) => {
        if (v && typeof v === "object" && !Array.isArray(v)) {
          for (const [k, x] of Object.entries(v)) leaves(x, path ? `${path}.${k}` : k, out);
        } else if (Array.isArray(v) && v.some((x) => x && typeof x === "object")) {
          v.forEach((x, i) => leaves(x, `${path}[${i}]`, out));
        } else out[path] = v ?? null;
        return out;
      };
      const before = leaves(old, "", {});
      const after = leaves(f, "", {});
      for (const path of new Set([...Object.keys(before), ...Object.keys(after)])) {
        if (JSON.stringify(before[path] ?? null) !== JSON.stringify(after[path] ?? null))
          add(
            "verification_fields",
            id,
            `${id} ${f.title}`,
            path,
            (before[path] ?? null) as SettingChange["before"],
            (after[path] ?? null) as SettingChange["after"],
          );
      }
    }
    for (const [key, bands] of Object.entries(body.bands ?? {})) {
      const p = next.matrix.products.find((x) => x.key === key);
      if (!p) {
        problems.push(`There is no product '${key}' in the approval matrix.`);
        continue;
      }
      if (bands.length !== p.bands.length) {
        problems.push(`${p.label}: give all ${p.bands.length} amount bands.`);
        continue;
      }
      p.bands.forEach((old, i) => {
        const band = bands[i]!;
        const label = `${p.label}, band ${i + 1}`;
        const [before, after] = [old.up_to_inr ?? null, band.up_to_inr ?? null];
        if (after !== before) add("approval_matrix", key, label, "up_to_inr", before, after, "inr");
        if (band.authority !== old.authority) {
          const [was, now] = [authority(old.authority), authority(band.authority)];
          add("approval_matrix", key, label, "authority", was, now);
        }
      });
      p.bands = bands;
    }
    for (const [category, change] of Object.entries(body.deviations ?? {})) {
      const d = next.matrix.deviations.find((x) => x.category === category);
      if (!d) {
        problems.push(`There is no deviation step for '${category}'.`);
        continue;
      }
      if (typeof change.levels_above === "number" && change.levels_above !== d.levels_above) {
        const [before, after] = [d.levels_above, change.levels_above];
        add("approval_matrix", category, d.label, "levels_above", before, after);
        d.levels_above = after;
      }
      if (change.at_least !== undefined) {
        const after = change.at_least || null;
        if (after !== d.at_least) {
          const [was, now] = [authority(d.at_least), authority(after)];
          add("approval_matrix", category, d.label, "at_least", was, now);
          d.at_least = after;
        }
      }
    }
    if (body.display_unit && body.display_unit !== next.display.unit) {
      const label = (id: string) => next.display.options.find((o) => o.id === id)?.label ?? id;
      add(
        "statements",
        "display_unit",
        "Unit for financial figures",
        "display_unit",
        label(next.display.unit),
        label(body.display_unit),
      );
      next.display.unit = body.display_unit;
    }
    problems.push(...this.settingsProblems);
    if (problems.length === 0 && changes.length === 0) problems.push("Nothing has changed.");
    return { next, changes, problems };
  }

  /** F-00.6: publish the changes as a new version (origin "app") and re-run every case; 422 with
   * the problems, a short note among them, when they cannot be published. */
  private publishSettings(body: SettingsPublishRequest): Reply {
    if (!this.can("config.publish")) return this.denied("config.publish");
    const note = body.note.trim();
    const { next, changes, problems } = this.applySettings(body.changes);
    if (note.length < NOTE_MIN) {
      problems.unshift(`A note of at least ${NOTE_MIN} characters is required.`);
    }
    if (problems.length > 0) return { status: 422, json: { detail: { problems } } };
    const version = `v${this.configVersions.length + 1}hash`;
    const publishedAt = "2026-10-12T11:00:00+00:00";
    this.settings = {
      ...next,
      version,
      published_at: publishedAt,
      author: this.user.name,
      origin: "app",
    };
    this.configVersions = [
      {
        version,
        author: this.user.name,
        note,
        published_at: publishedAt,
        prior_version: this.configVersions[0]?.version ?? null,
        sections_changed: [...new Set(changes.map((c) => c.section))],
        current: true,
        origin: "app",
      },
      ...this.configVersions.map((v) => ({ ...v, current: false })),
    ];
    return {
      json: {
        version,
        published_at: publishedAt,
        changes,
        cases_rerun: this.casesRerun,
        cases_failed: this.casesFailed,
      },
    };
  }

  /** A new case as engine/cases.py numbers it: a sequence per product prefix (BBG continues
   * after the fixtures, at 31; LAP starts at 1). A loan against property with no borrower named
   * takes its primary applicant's name; a business's facility lines give its facilities and
   * amount when the case leaves them out. */
  private create(body: CaseCreate): Reply {
    const product = body.product ?? META.product_default ?? "bbg";
    const prefix = META.products.find((p) => p.id === product)?.prefix ?? "BBG";
    const made = this.cases.filter(
      (c) => c.id.startsWith(`${prefix}-`) && !CASES.some((k) => k.id === c.id),
    ).length;
    const id = `${prefix}-2026-${String((prefix === "BBG" ? 31 : 1) + made).padStart(6, "0")}`;
    const lines = body.groups?.["facilities"] ?? [];
    const applicants = body.groups?.["applicants"] ?? [];
    const primary =
      applicants.find((r) => r["role"]?.value === "applicant") ?? applicants.find((r) => r["name"]);
    const facilities = body.facilities?.length
      ? body.facilities
      : [...new Set(lines.map((r) => r["facility"]?.value ?? "").filter(Boolean))];
    const amount =
      body.amount_inr ||
      lines.reduce((sum, r) => sum + (Number(r["amount_inr"]?.value ?? 0) || 0), 0);
    const s: CaseSummary = {
      id,
      borrower: body.borrower || primary?.["name"]?.value || "",
      constitution: body.constitution ?? "unknown",
      facilities,
      amount_inr: amount,
      stage: "Intake",
      rm: this.user.name,
      created_at: "2026-09-29T09:00:00Z",
      open_review_items: 0,
      files_attention: 0,
      files_altered: 0,
      product,
      case_type: body.case_type ?? "unknown",
      customer_type: body.customer_type ?? null,
      bank_stage: body.bank_stage ?? "login",
    };
    this.cases.unshift(s);
    const d = detail(s, {
      pan: body.pan ?? null,
      gstin: body.gstin ?? null,
      header: body.header ?? {},
      groups: body.groups ?? {},
      tenure_months: body.tenure_months ?? null,
      application_id: body.application_id ?? null,
    });
    this.details.set(s.id, d);
    return { status: 201, json: d };
  }

  /** engine/lap/create.py: an applicant's PAN already on another case is a 409 naming those
   * cases unless a reason is given; otherwise the case LAP-2026-00000N, listed with the others.
   * Nothing else is checked here (the engine's own tests check the form's rules). */
  private createLap(body: LapCaseCreate): Reply {
    const text = (v: unknown) => (typeof v === "string" && v ? v : null);
    const pans = new Set(body.applicants.map((a) => text(a.values?.["pan"])).filter(Boolean));
    const matches = this.cases.filter((c) => pans.has(this.details.get(c.id)?.pan ?? null));
    if (matches.length > 0 && !body.duplicate_override_reason?.trim()) {
      return {
        status: 409,
        json: {
          detail: {
            message: "an appraisal for the same applicant already exists",
            duplicates: matches,
          },
        },
      };
    }
    const id = `LAP-2026-${String(this.lapCases.size + 1).padStart(6, "0")}`;
    const main = body.applicants[0]?.values ?? {};
    const s: CaseSummary = {
      id,
      borrower: text(main["name"]) ?? "",
      constitution: "unknown",
      facilities: [],
      amount_inr: Number(body.loan["loan_amount_inr"] ?? 0),
      stage: "Intake",
      rm: this.user.name,
      created_at: "2026-11-30T09:00:00Z",
      open_review_items: 0,
      files_attention: 0,
      files_altered: 0,
      product: "lap",
      case_type: text(body.loan["case_type"]),
    };
    this.cases.unshift(s);
    const d = detail(s, {
      pan: text(main["pan"]),
      gstin: text(main["gstin"]),
      udyam: text(main["udyam"]),
      collateral_present: true,
      channel: "other",
      application_id: text(body.loan["application_id"]),
      customer_id: text(body.loan["customer_id"]),
      branch: text(body.loan["branch"]),
      header: {},
    });
    this.details.set(id, d);
    this.lapCases.set(id, {
      case_id: id,
      loan: body.loan,
      applicants: body.applicants.map((a, i) => {
        const role = text(a.values?.["role"]) ?? "";
        const profile = text(a.values?.["profile"]);
        return {
          key: a.key,
          seq: i + 1,
          name: text(a.values?.["name"]) ?? "",
          role,
          profile,
          values: a.values ?? {},
          role_label: lapLabel("roles", role) ?? role,
          profile_label: lapLabel("profiles", profile),
        };
      }),
      properties: body.properties.map((p, i) => ({
        key: p.key,
        seq: i + 1,
        values: p.values ?? {},
      })),
    });
    return { status: 201, json: d };
  }

  /** engine/lap/edit.py: a change to a loan against property case after creation. A blank reason or
   * a PAN that is not a PAN is a 422, the main applicant cannot be removed (409), a new applicant
   * takes the next key and a removed key is not given again. Each accepted change is kept in
   * `lapChanges` (the engine writes it to the decision log). Nothing else is checked here. */
  private changeLap(
    rawId: string,
    kind: "applicant" | "add" | "remove" | "property" | "loan",
    rawKey: string | null,
    body: {
      reason?: string;
      values?: Record<string, LapValue>;
      loan?: Record<string, LapValue>;
    },
  ): Reply {
    const caseId = decodeURIComponent(rawId);
    const key = rawKey === null ? null : decodeURIComponent(rawKey);
    const lap = this.lapCases.get(caseId);
    if (!lap) return { status: 404, json: { detail: "no loan against property case" } };
    if (!body.reason?.trim())
      return { status: 422, json: { detail: [{ msg: "a reason is needed" }] } };
    const pan = body.values?.["pan"];
    if (typeof pan === "string" && !/^[A-Z]{5}[0-9]{4}[A-Z]$/.test(pan)) {
      return {
        status: 422,
        json: {
          detail: {
            message: "the case cannot be created: 1 value refused",
            missing: [],
            invalid: [{ field: "values.pan", reason: "is not a valid PAN" }],
          },
        },
      };
    }
    const text = (v: LapValue | undefined) => (typeof v === "string" && v ? v : null);
    const person = (k: string, values: Record<string, LapValue>, seq: number) => {
      const role = text(values["role"]) ?? "";
      const profile = text(values["profile"]);
      return {
        key: k,
        seq,
        name: text(values["name"]) ?? "",
        role,
        profile,
        values,
        role_label: lapLabel("roles", role) ?? role,
        profile_label: lapLabel("profiles", profile),
      };
    };
    let next: LapCaseDetail = lap;
    if (kind === "applicant" || kind === "remove") {
      const row = lap.applicants.find((a) => a.key === key);
      if (!row) return { status: 404, json: { detail: `no applicant ${key}` } };
      if (kind === "remove" && row.role === "applicant") {
        return {
          status: 409,
          json: { detail: "the applicant cannot be removed; every case has one" },
        };
      }
      next =
        kind === "remove"
          ? {
              ...lap,
              applicants: lap.applicants
                .filter((a) => a.key !== key)
                .map((a, i) => ({ ...a, seq: i + 1 })),
              properties: lap.properties.map((p) => ({
                ...p,
                values: Array.isArray(p.values["owners"])
                  ? { ...p.values, owners: p.values["owners"].filter((o) => o !== key) }
                  : p.values,
              })),
            }
          : {
              ...lap,
              applicants: lap.applicants.map((a) =>
                a.key === key ? person(a.key, { ...(body.values ?? {}) }, a.seq) : a,
              ),
            };
    } else if (kind === "add") {
      const used = [
        ...lap.applicants.map((a) => a.key),
        ...this.lapChanges.map((c) => c.key ?? ""),
      ];
      const n = Math.max(0, ...used.map((k) => Number(/^a(\d+)$/.exec(k)?.[1] ?? 0))) + 1;
      const added = person(`a${n}`, { ...(body.values ?? {}) }, lap.applicants.length + 1);
      this.lapChanges.push({
        caseId,
        kind,
        key: added.key,
        reason: body.reason,
        values: body.values,
      });
      this.lapCases.set(caseId, { ...lap, applicants: [...lap.applicants, added] });
      return { json: this.lapCases.get(caseId) };
    } else if (kind === "property") {
      if (!lap.properties.some((p) => p.key === key))
        return { status: 404, json: { detail: `no property ${key}` } };
      next = {
        ...lap,
        properties: lap.properties.map((p) =>
          p.key === key ? { ...p, values: { ...(body.values ?? {}) } } : p,
        ),
      };
    } else {
      next = { ...lap, loan: { ...(body.loan ?? {}) } };
      const summary = this.cases.find((c) => c.id === caseId);
      if (summary) summary.case_type = text(next.loan["case_type"]);
    }
    this.lapChanges.push({
      caseId,
      kind,
      key,
      reason: body.reason,
      values: body.values ?? body.loan,
    });
    this.lapCases.set(caseId, next);
    return { json: next };
  }

  /** engine/lap/verifications.py: a change to one verification, with the permission to create
   * cases (403 otherwise); an accepted change is kept in `verificationChanges`. */
  private changeVerification(
    rawId: string,
    rawTask: string,
    body: Partial<LapVerificationChange>,
  ): Reply {
    if (!this.can("case.create")) return this.denied("case.create");
    const caseId = decodeURIComponent(rawId);
    const taskId = decodeURIComponent(rawTask);
    const view = this.lapVerifications.get(caseId);
    if (!view) return refused(404, "no loan against property form");
    const { reply, view: next } = applyVerificationChange(view, taskId, body, this.user);
    if (reply.status === 200) {
      this.lapVerifications.set(caseId, next);
      this.verificationChanges.push({ caseId, taskId, body });
    }
    return reply;
  }

  /** engine/lap/income.py: a choice of program or of an other-income line, with the permission to
   * decide (403 otherwise); an accepted choice is kept in `incomeChoices`. */
  private chooseIncome(rawId: string, rawKey: string, body: LapIncomeChoice): Reply {
    if (!this.can("review.decide")) return this.denied("review.decide");
    const caseId = decodeURIComponent(rawId);
    const key = decodeURIComponent(rawKey);
    const view = this.lapIncome.get(caseId);
    if (!view) return refused(404, "no loan against property form");
    const { reply, view: next } = applyIncomeChoice(view, key, body, this.user);
    if (reply.status === 200) {
      this.lapIncome.set(caseId, next);
      this.incomeChoices.push({ caseId, key, body });
    }
    return reply;
  }

  /** POST /api/cases/intake as engine/api.py answers it: the case part and the files together,
   * refused whole (422, an IntakeRefusal) when the case part is unreadable or fewer files than the
   * product needs arrive. */
  private intake(req: Request): Reply {
    if (!this.can("case.create")) return this.denied("case.create");
    if (!this.can("document.upload")) return this.denied("document.upload");
    const { fields, files } = multipartBody(req);
    const refuse = (detail: IntakeRefusal): Reply => ({ status: 422, json: { detail } });
    let body: CaseCreate;
    try {
      body = JSON.parse(fields["case"] ?? "") as CaseCreate;
    } catch {
      return refuse({
        code: "case_part",
        message: "no case in the request (multipart field 'case')",
      });
    }
    const product = body.product ?? META.product_default ?? "bbg";
    const min = META.intake?.[product]?.start.documents.min_files ?? 1;
    if (files.length < min)
      return refuse({
        code: "too_few_files",
        message: `at least ${min} document needed to create the case; ${files.length} received as new documents`,
        min_files: min,
        registered: files.length,
      });
    const created = this.create(body).json as CaseDetail;
    const upload = this.register(created.id, files);
    const result: IntakeCreated = { case: this.details.get(created.id)!, upload };
    return { status: 201, json: result };
  }

  /** POST /api/cases/proposals: the message read (the fixture proposal) when there is text, the
   * typed values on top with their source (an identifier box, or the form), and the duplicate
   * check, with or without a message. */
  private propose(body: ProposalRequest): CaseProposal {
    const product = body.product ?? META.product_default ?? "bbg";
    const boxes = META.intake?.[product]?.start.identifiers ?? [];
    const customerType = body.fields?.["customer_type"] ?? null;
    const typed: Record<string, ProposedField> = {};
    for (const [key, raw] of Object.entries(body.fields ?? {})) {
      const value = (raw ?? "").trim();
      if (!value) continue;
      const box = boxes.find((b) => b.id === key);
      const code = box ? box.type !== "text" : ["pan", "gstin", "cin", "udyam"].includes(key);
      const v = code ? value.toUpperCase() : value;
      const pan = box ? box.type === "pan" : key === "pan";
      const lifted = (box?.unless?.["customer_type"] ?? []).includes(customerType ?? "");
      const note = pan ? panProblem(v, lifted ? null : (box?.holder ?? null)) : null;
      typed[key] = {
        value: v,
        status: note ? "invalid" : "found",
        note,
        source: box ? "identifier" : "person",
        candidates: [],
      };
    }
    const read: CaseProposal = body.text
      ? this.proposal
      : { text_sha256: null, fields: {}, stripped: [], duplicates: [], missing_minimum: [] };
    const fields = { ...read.fields, ...typed };
    return {
      ...read,
      duplicates: this.proposal.duplicates ?? [],
      fields,
      missing_minimum: minimumMissing(product, fields, body.groups ?? {}),
    };
  }

  private upload(req: Request, rawId: string): Reply {
    const caseId = decodeURIComponent(rawId);
    const text = req.postDataBuffer()?.toString("latin1") ?? "";
    const names = Array.from(text.matchAll(/filename="([^"]+)"/g), (m) => m[1]!);
    return { status: 202, json: this.register(caseId, names) };
  }

  /** Files received for a case, by name, as the engine registers them (archives list members). */
  private register(caseId: string, names: string[]): UploadResult {
    const existing = this.files.get(caseId) ?? [];
    const added: FileRecord[] = names.flatMap((name, i) => {
      if (name.endsWith(".zip")) {
        // The archive's members, each read in turn: documents appear first
        // as received, then final after a few polls (F-02.2).
        this.documents.set(
          caseId,
          DOCUMENTS.map((d) => ({ ...d, case_id: caseId })),
        );
        this.pendingReads.set(caseId, 2);
        return ZIP_FILES.map((f) => ({ ...f, case_id: caseId }));
      }
      const loose = LOOSE_FILES.find((f) => f.original_name === name);
      if (loose?.status === "rejected") return [{ ...loose, case_id: caseId }];
      const same = existing.find((f) => f.original_name === name);
      return [
        {
          ...(loose ?? ZIP_FILES[0]!),
          id: `up-${existing.length + i}`,
          case_id: caseId,
          original_name: name,
          archive_path: null,
          status: same ? "duplicate" : "registered",
          duplicate_of: same ? same.id : null,
          reason: null,
        } satisfies FileRecord,
      ];
    });
    this.files.set(caseId, [...existing, ...added]);
    return { files: added, job_id: "job-1" };
  }

  /** A file taken off the case with its documents; its content no longer counts as received. */
  private removeFile(rawId: string, rawFile: string): Reply {
    if (!this.user.permissions.includes("document.upload")) return FORBIDDEN;
    const caseId = decodeURIComponent(rawId);
    const fileId = decodeURIComponent(rawFile);
    const existing = this.files.get(caseId) ?? [];
    if (!existing.some((f) => f.id === fileId))
      return { status: 404, json: { detail: `no file ${fileId}` } };
    this.files.set(
      caseId,
      existing.filter((f) => f.id !== fileId && f.duplicate_of !== fileId),
    );
    this.documents.set(
      caseId,
      (this.documents.get(caseId) ?? []).filter((d) => d.file_id !== fileId),
    );
    return { status: 204 };
  }

  /** F-25.1: the reviewer confirms RBL's record; never the person who imported it. */
  private confirm(caseId: string): Reply {
    if (!this.user.permissions.includes("comparison.adjudicate")) return FORBIDDEN;
    const c = this.comparisons.get(caseId);
    if (!c?.record) return { status: 404, json: { detail: "no reference record for this case" } };
    if (c.record.confirmed_by) return { status: 409, json: { detail: "already confirmed" } };
    if (c.record.imported_by === this.user.id)
      return {
        status: 409,
        json: { detail: "the person who imported the record cannot confirm it" },
      };
    Object.assign(c.record, {
      confirmed_by: this.user.id,
      confirmed_by_name: this.user.name,
      confirmed_at: "2026-10-02T09:00:00Z",
    });
    for (const item of c.items)
      item.adjudicable = item.status === "differ" || item.status === "new";
    c.counts.to_adjudicate = c.items.filter((i) => i.adjudicable && !i.adjudication).length;
    return { json: c.record };
  }

  /** F-25.4: a verdict with a reason on a difference or a new deviation. */
  private adjudicate(caseId: string, area: string, key: string, body: AdjudicationRequest): Reply {
    if (!this.user.permissions.includes("comparison.adjudicate")) return FORBIDDEN;
    const c = this.comparisons.get(caseId);
    if (!c?.record?.confirmed_by)
      return { status: 409, json: { detail: "the reference record must be confirmed first" } };
    const item = c.items.find((i) => i.area === area && i.key === key);
    if (!item) return { status: 404, json: { detail: "no comparison item" } };
    if (item.status !== "differ" && item.status !== "new")
      return { status: 409, json: { detail: `a ${item.status} item is not adjudicated` } };
    if ((body.reason ?? "").trim().length < 3)
      return { status: 422, json: { detail: "a reason is required" } };
    item.adjudication = {
      verdict: body.verdict,
      reason: body.reason,
      decided_by: this.user.id,
      decided_by_name: this.user.name,
      decided_at: "2026-10-02T10:00:00Z",
      stale: false,
    };
    c.counts.to_adjudicate = c.items.filter(
      (i) => i.adjudicable && (!i.adjudication || i.adjudication.stale),
    ).length;
    return { json: item };
  }

  private can(permission: string): boolean {
    return this.user.permissions.includes(permission);
  }

  /** The engine's answer to a role without the permission (engine/deps.py). */
  private denied(permission: string): Reply {
    return refused(403, `role '${this.user.role}' lacks '${permission}'`);
  }

  /** F-23.5, F-24.3: the memo or the note as a Word or PDF file, refused as engine/api.py refuses
   * it. */
  private async download(req: Request, caseId: string, output: OutputKind): Promise<Reply> {
    if (!this.can("output.read")) return this.denied("output.read");
    if (!this.details.has(caseId)) return refused(404, "no case");
    const format = new URL(req.url()).searchParams.get("format");
    // engine/api.py: the CAM as Word, PDF or Excel; the PD note as Word or PDF.
    const formats: string[] = output === "cam" ? ["docx", "pdf", "xlsx"] : ["docx", "pdf"];
    if (!format || !formats.includes(format))
      return refused(422, `format must be one of ${formats.join(", ")}`);
    const authorization = await req.headerValue("authorization");
    this.downloads.push({ output, format, authorization });
    return attachment(output, caseId, format as OutputFormat);
  }

  private boardItem(caseId: string, findingId: string): XvItem | undefined {
    return this.boards.get(caseId)?.items.find((i) => i.finding.id === findingId);
  }

  /** F-19: the board, assembled from its items as engine/xv.py does (xvView). */
  private board(caseId: string): Reply {
    if (!this.can("finding.read")) return this.denied("finding.read");
    if (!this.details.has(caseId)) return refused(404, "no case");
    const view = this.boards.get(caseId);
    return {
      json: view
        ? xvView(caseId, view.items, view.run, this.xvRules)
        : xvView(caseId, [], null, this.xvRules),
    };
  }

  /** F-19: accept, dismiss or escalate a discrepancy, refused as engine/xv.py refuses it. Accept
   * and dismiss close its review item; escalate keeps it open and blocking, with the Credit
   * Manager. The request body is in `calls`, as every request's is. */
  private decideFinding(caseId: string, findingId: string, body: XvDecisionRequest): Reply {
    if (!this.can("review.decide")) return this.denied("review.decide");
    const comment = (body.comment ?? "").trim();
    if (comment.length < 3) return refused(422, "a comment is required for every decision");
    const item = this.boardItem(caseId, findingId);
    if (!item) return refused(404, `no finding '${findingId}' on this case`);
    if (item.finding.outcome !== "fail") return refused(409, "only a discrepancy is adjudicated");
    if (item.adjudicated) return refused(409, "this discrepancy has already been decided");
    if (!item.review_item_id) return refused(409, "this discrepancy has no review item");
    if (item.escalation && !this.can("finding.escalation")) return ESCALATED;
    if (body.decision === "escalate" && item.escalation) return refused(409, ALREADY_ESCALATED);
    const record = xvDecision(body.decision, comment, XV_DECIDED_AT, this.user);
    const review = this.review.find(
      (r) => r.id === item.review_item_id || r.ref === `finding:${findingId}`,
    );
    if (body.decision === "escalate") {
      item.escalation = record;
      if (review) review.escalated = true;
    } else {
      item.decision = record;
      item.adjudicated = true;
      if (review)
        Object.assign(review, {
          status: "decided",
          decision: body.decision === "accept" ? "confirm" : "waive",
          reason: comment,
          decided_by: this.user.name,
          decided_at: XV_DECIDED_AT,
        });
    }
    return { json: item };
  }

  /** F-14: what would complete a check that could not run goes on the query list (once), until
   * the check completes. */
  private addFindingQuery(caseId: string, findingId: string): Reply {
    if (!this.can("review.decide")) return this.denied("review.decide");
    const item = this.boardItem(caseId, findingId);
    if (!item) return refused(404, `no finding '${findingId}' on this case`);
    const f = item.finding;
    if (f.outcome !== "incomplete" || !f.request)
      return refused(
        409,
        "only a check that could not run, with something to ask for, goes on the query list",
      );
    const ref = `${f.rule_id}:${f.scope ?? ""}:request`;
    const queries = this.queries.get(caseId) ?? [];
    if (!queries.some((q) => q.source_ref === ref)) {
      const text = `Please provide ${f.request}, so that the check “${f.compares ?? f.title}” can be completed.`;
      const added: QueryItem = {
        id: `q-${f.id}`,
        case_id: caseId,
        group: "documents_needed",
        text,
        source_kind: "finding",
        source_ref: ref,
        resolved: false,
        no_longer_needed: false,
        evidence: [],
      };
      this.queries.set(caseId, [...queries, added]);
    }
    item.in_query_list = true;
    return { json: item };
  }

  /** engine/figure_edits.py: a maker's change to a figure, with its reason and optional paper,
   * waiting for a checker; the field itself is untouched until the check. */
  private editField(caseId: string, fieldId: string, form: string): Reply {
    if (!this.can("manual.make")) return this.denied("manual.make");
    const part = (name: string) =>
      new RegExp(`name="${name}"\\r\\n\\r\\n([\\s\\S]*?)\\r\\n--`).exec(form)?.[1] ?? "";
    const reason = part("reason").trim();
    if (reason.length < 10)
      return refused(422, "say why the figure changes (at least 10 characters)");
    const field = this.fields.get(caseId)?.find((f) => f.id === fieldId);
    if (!field) return refused(404, "no such field on this case");
    const current =
      field.status === "corrected" && field.corrected_value != null
        ? field.corrected_value
        : field.value;
    const raw = part("value").trim();
    let to: string | number = raw;
    if (typeof field.value === "number" || (field.value === null && /^[\d,.\s()-]+$/.test(raw))) {
      const n = Number(raw.replace(/[,\s]/g, ""));
      if (raw === "" || Number.isNaN(n)) return refused(422, `'${raw}' is not a number`);
      to = n;
    }
    if (to === current) return refused(422, "the new figure is the same as the one on record");
    const file = /name="files"; filename="([^"]+)"/.exec(form)?.[1] ?? null;
    const ref = `field:${fieldId}`;
    const at = "2026-11-12T10:00:00Z";
    const existing = this.review.find(
      (r) => r.status === "open" && r.kind === "manual_entry" && r.ref === ref,
    );
    const item: ReviewItem = {
      id: existing?.id ?? `r-edit-${fieldId}`,
      case_id: caseId,
      kind: "manual_entry",
      ref,
      summary: `${this.user.name} changed ${field.field.replace(/_/g, " ")} from ${shown(current)} to ${shown(to)}; awaiting the Credit Manager's check`,
      status: "open",
      escalated: false,
      created_at: at,
      maker: this.user.id,
      edit: {
        field_value_id: fieldId,
        document_id: field.document_id,
        field: field.field,
        from_value: typeof current === "boolean" ? String(current) : current,
        to_value: to,
        reason,
        maker_name: this.user.name,
        at,
        attachment: file ? { name: file, size: 24_576, content_type: "application/pdf" } : null,
      },
    };
    if (existing) Object.assign(existing, item);
    else this.review.push(item);
    this.figureEdits.push({ caseId, fieldId, value: raw, reason, file });
    return { json: item };
  }

  /** F-09.8: a type made for one appraisal; a published name, or a field named twice, is refused. */
  private makeCaseType(caseId: string, body: NewCaseDocumentType): Reply {
    if (!this.can("review.decide")) return this.denied("review.decide");
    const name = body.name.trim().replace(/\s+/g, " ");
    if (!name) return refused(422, "a case document type needs a name of up to 80 characters");
    const fields = (body.fields ?? []).map((f) => ({
      name: fieldName(f.name),
      hint: f.hint ?? null,
    }));
    if (new Set(fields.map((f) => f.name)).size !== fields.length)
      return refused(422, "the field is named twice");
    const list = this.caseTypes.get(caseId) ?? [];
    const made: CaseDocumentType = {
      id: `CDT-${list.length + 1}`,
      case_id: caseId,
      name,
      description: body.description ?? null,
      fields,
      replaces: body.replaces ?? null,
      made_by: this.user.id,
      made_at: "2026-09-29T10:00:00Z",
      mappings: [],
    };
    this.caseTypes.set(caseId, [...list, made]);
    return { status: 201, json: made };
  }

  /** F-09.11: the type just made, saved for every appraisal of the case's product as
   * engine/admin_config.py saves it: nothing when the product has one of that name already, and no
   * person stored. */
  private saveUserType(caseId: string, made: CaseDocumentType, file: string | null) {
    const product = this.details.get(caseId)?.product;
    const folded = made.name.toLowerCase();
    const taken = this.userTypes.some(
      (u) => u.product === product && u.name.toLowerCase() === folded,
    );
    if (!product || taken) return;
    const saved: UserDocumentType = {
      id: `UDT-${this.userTypes.length + 1}`,
      product,
      name: made.name,
      description: made.description ?? null,
      made_from_file: file,
      fields: made.fields ?? [],
      saved_at: "2026-09-29T10:00:00Z",
    };
    this.userTypes = [...this.userTypes, saved];
  }

  /** F-09.11: the name of the file of the document a type is made on, as engine/case_types.py
   * finds it (the last part of the path inside an archive); null with no document, undefined
   * when the case has no such document. */
  private fileNameOf(caseId: string, documentId: string | null | undefined) {
    if (!documentId) return null;
    const doc = (this.documents.get(caseId) ?? []).find((d) => d.id === documentId);
    if (!doc) return undefined;
    const file = (this.files.get(caseId) ?? []).find((f) => f.id === doc.file_id);
    if (!file) return undefined;
    return (file.archive_path ?? file.original_name).replace(/\\/g, "/").split("/").pop() ?? null;
  }

  /** F-09.11: the appraisal's own type made from a saved one, or the one of that name it has. */
  private useUserType(caseId: string, typeId: string): Reply {
    if (!this.can("review.decide")) return this.denied("review.decide");
    const product = this.details.get(caseId)?.product;
    const saved = this.userTypes.find((u) => u.id === typeId && u.product === product);
    if (!saved) return refused(404, `no user-defined document type '${typeId}' for this product`);
    const folded = saved.name.toLowerCase();
    const own = (this.caseTypes.get(caseId) ?? []).find((c) => c.name.toLowerCase() === folded);
    if (own) return { status: 201, json: own };
    return this.makeCaseType(caseId, {
      name: saved.name,
      description: saved.description ?? null,
      fields: saved.fields ?? [],
    });
  }

  /** F-09.9: a mapping to a mandatory item is proposed for a checker, with a reason; one to an
   * item that is not mandatory is recorded at once. */
  private mapCaseType(caseId: string, typeId: string, body: NewCaseTypeMapping): Reply {
    const made = (this.caseTypes.get(caseId) ?? []).find((c) => c.id === typeId);
    if (!made) return refused(404, `no case document type '${typeId}' on this case`);
    const item = this.checklists.get(caseId)?.items.find((i) => i.item_id === body.item_id);
    if (!item) return refused(422, `'${body.item_id}' is not a checklist item of this case`);
    const reason = (body.reason ?? "").trim() || null;
    if (item.blocking && !reason)
      return refused(422, "mapping to a mandatory item needs a reason for the checker");
    made.mappings = [
      ...(made.mappings ?? []),
      {
        id: `MAP-${(made.mappings ?? []).length + 1}`,
        item_id: body.item_id,
        status: item.blocking ? "proposed" : "confirmed",
        reason,
        proposed_by: this.user.id,
        proposed_at: "2026-09-29T10:00:00Z",
        decided_by: item.blocking ? null : this.user.id,
        decided_at: item.blocking ? null : "2026-09-29T10:00:00Z",
      },
    ];
    return { status: 201, json: made };
  }

  /** F-17.5: a review decision, refused as engine/review.py refuses it. */
  private decide(rawId: string, body: ReviewDecisionRequest): Reply {
    const item = this.review.find((r) => r.id === decodeURIComponent(rawId));
    if (!item) return { status: 404, json: { detail: "no item" } };
    if (item.status !== "open") return refused(409, "this item has already been decided");
    const reason = (body.reason ?? "").trim() || null;
    if (item.kind === "manual_entry" && item.edit) {
      // A changed figure: the checker, never the maker, approves it or sends it back.
      if (!this.can("manual.check")) return this.denied("manual.check");
      if (item.maker === this.user.id)
        return refused(403, "the checker must be a different person from the maker");
      if (body.decision === "waive" && !reason)
        return refused(422, "a reason is required to waive");
      if (body.decision === "confirm") {
        // A new list: the fixture's fields are shared by every test.
        const edit = item.edit;
        const list = this.fields.get(item.case_id) ?? [];
        this.fields.set(
          item.case_id,
          list.map((f) =>
            f.id === edit.field_value_id
              ? { ...f, corrected_value: edit.to_value ?? null, status: "corrected" as const }
              : f,
          ),
        );
      }
    }
    if (item.kind === "finding") {
      // Escalated from the cross-verification board, the Credit Manager decides it; every
      // decision on a discrepancy, confirmed or waived, has a comment.
      if (item.escalated && !this.can("finding.escalation")) return ESCALATED;
      if ((reason ?? "").length < FINDING_COMMENT_MIN) return refused(422, FINDING_COMMENT);
    }
    if ((body.decision === "correct" || body.decision === "waive") && !reason)
      return refused(422, `a reason is required to ${body.decision}`);
    Object.assign(item, {
      status: "decided",
      decision: body.decision,
      reason,
      decided_by: this.user.name,
      decided_at: "2026-09-29T10:00:00Z",
    });
    // A discrepancy decided in the queue is decided on the board too (confirm accepts it, waive
    // dismisses it), as the engine reads the board from the review items.
    const found = this.boards
      .get(item.case_id)
      ?.items.find((i) => i.review_item_id === item.id || item.ref === `finding:${i.finding.id}`);
    if (found && !found.adjudicated && (body.decision === "confirm" || body.decision === "waive")) {
      const decision = body.decision === "confirm" ? "accept" : "dismiss";
      found.decision = xvDecision(decision, reason ?? "", item.decided_at ?? "", this.user);
      found.adjudicated = true;
    }
    return { json: item };
  }

  async install(page: Page) {
    await page.route(`${API}/api/**`, (route) => this.handle(route));
  }

  private async handle(route: Route) {
    const req = route.request();
    const url = new URL(req.url());
    const method = req.method();
    if (method === "OPTIONS") return route.fulfill({ status: 204, headers: cors() });
    let body: unknown = null;
    try {
      body = isMultipart(req) ? multipartBody(req) : req.postDataJSON();
    } catch {
      body = null;
    }
    this.calls.push({ key: `${method} ${url.pathname}`, body });
    for (const [m, path, handler] of this.routes()) {
      const match = url.pathname.match(path);
      if (m === method && match) {
        const reply = await handler(req, match);
        return route.fulfill({
          status: reply.status ?? 200,
          headers: { ...cors(), ...reply.headers },
          contentType: reply.contentType ?? "application/json",
          body: reply.body ?? (reply.json === undefined ? "" : JSON.stringify(reply.json)),
        });
      }
    }
    return route.fulfill({
      status: 404,
      headers: cors(),
      contentType: "application/json",
      body: JSON.stringify({ detail: `no mock for ${method} ${url.pathname}` }),
    });
  }
}

function isMultipart(req: Request): boolean {
  return (req.headers()["content-type"] ?? "").startsWith("multipart/form-data");
}

/** A multipart body as the engine reads it: its text fields, and the names of its files. */
export function multipartBody(req: Request): { fields: Record<string, string>; files: string[] } {
  const boundary = /boundary=(.+)$/.exec(req.headers()["content-type"] ?? "")?.[1];
  const raw = req.postDataBuffer()?.toString("utf8") ?? "";
  const fields: Record<string, string> = {};
  const files: string[] = [];
  if (!boundary) return { fields, files };
  for (const part of raw.split(`--${boundary}`)) {
    const at = part.indexOf("\r\n\r\n");
    if (at < 0) continue;
    const head = part.slice(0, at);
    const name = /name="([^"]*)"/.exec(head)?.[1];
    const filename = /filename="([^"]*)"/.exec(head)?.[1];
    if (filename !== undefined) files.push(filename);
    else if (name) fields[name] = part.slice(at + 4).replace(/\r\n$/, "");
  }
  return { fields, files };
}

/** engine/intake.py missing_minimum, as engine/proposal.py feeds it: the product's minimum still
 * lacking among the values proposed or typed (not those found invalid) and the rows. */
function minimumMissing(
  product: string,
  fields: Record<string, ProposedField>,
  groups: NonNullable<ProposalRequest["groups"]>,
): string[] {
  const p = META.products.find((x) => x.id === product);
  const value = (k: string) => {
    const f = fields[k];
    return f && f.value && f.status !== "invalid" && f.status !== "not_found" ? f.value : "";
  };
  const rows = (section: string, field: string) =>
    (groups[section] ?? []).some((r) => (r[field]?.value ?? "").trim() !== "");
  const applicant = (groups["applicants"] ?? []).some((r) => (r["name"]?.value ?? "").trim());
  const present: Record<string, boolean> = {
    borrower: value("borrower") !== "" || applicant,
    facilities: value("facilities") !== "" || rows("facilities", "facility"),
    amount_inr: Number(value("amount_inr").replace(/,/g, "")) > 0,
    applicants: rows("applicants", "name"),
    customer_type: (p?.customer_types ?? []).some((c) => c.id === value("customer_type")),
    tenure_months: Number(value("tenure_months")) > 0,
    properties: rows("properties", "property_type"),
  };
  return (p?.minimum ?? []).filter((name) => present[name] === false);
}

/** engine/intake.py's PAN check: the format, then an individual's fourth letter. */
function panProblem(value: string, holder: string | null): string | null {
  if (!/^[A-Z]{5}\d{4}[A-Z]$/.test(value))
    return "Not a valid PAN (five letters, four digits, one letter).";
  if (holder === "individual" && value[3] !== "P")
    return "An individual's PAN has P as its fourth letter.";
  return null;
}

function cors() {
  return {
    "access-control-allow-origin": "*",
    "access-control-allow-headers": "*",
    "access-control-allow-methods": "*",
  };
}

/** Start signed in: the stored session the screens read on load. */
export async function signedIn(page: Page, api: MockApi, user: SessionUser = api.user) {
  api.user = user;
  await api.install(page);
  await page.addInitScript(
    (session) => window.localStorage.setItem("creditiq.session", JSON.stringify(session)),
    { token: "session-token", user },
  );
  // The assistant opens on arrival on a laptop; screens are tested with it closed unless the
  // test opens it.
  await page.addInitScript(() => {
    if (window.sessionStorage.getItem("creditiq.assistant.open") === null)
      window.sessionStorage.setItem("creditiq.assistant.open", "0");
  });
}

/** Select an area on the Cross-checks board by its card; the board shows one area's section at a time. */
export async function showArea(page: Page, area: string): Promise<void> {
  const card = page.getByTestId(`xv-area-card-${area}`);
  if ((await card.getAttribute("data-active")) !== "true")
    await card.getByTestId("xv-area-open-section").click();
}

/** Select the area whose section holds `el` (a card, a row, a list), by its card. */
export async function showAreaOf(page: Page, el: Locator): Promise<void> {
  const area = await el.evaluate(
    (node) => node.closest('section[id^="xv-area-"]')?.id.replace("xv-area-", "") ?? null,
  );
  if (area) await showArea(page, area);
}

/** True when the page scrolls sideways (F-06.1 forbids it at phone width). */
export async function scrollsSideways(page: Page): Promise<boolean> {
  return page.evaluate(() =>
    [document.documentElement, document.querySelector("main")]
      .filter((el): el is HTMLElement => el !== null)
      .some((el) => el.scrollWidth > el.clientWidth + 1),
  );
}

/** The boxes within `scope` whose content is wider than they are, so that the reader would have
 * to scroll them sideways: each named by its own or its nearest test id, with its widths. The
 * page not scrolling is not enough: a table can scroll inside its own box. */
export async function scrollingBoxes(scope: Locator): Promise<string[]> {
  return scope.evaluate((root) =>
    [root, ...Array.from(root.querySelectorAll("*"))]
      .filter((el): el is HTMLElement => el instanceof HTMLElement)
      .filter((el) => {
        const overflow = getComputedStyle(el).overflowX;
        return (
          (overflow === "auto" || overflow === "scroll") && el.scrollWidth > el.clientWidth + 1
        );
      })
      .map((el) => {
        const named = el.closest("[data-testid]");
        const section = el.closest("[data-section]")?.getAttribute("data-section");
        return `${named?.getAttribute("data-testid") ?? el.tagName}${section ? ` in ${section}` : ""}: ${el.scrollWidth} in ${el.clientWidth}`;
      }),
  );
}

/** Every category a transaction may be filed under, as the engine publishes them. */
export const TXN_CATALOGUE = [
  { id: "customer_receipt", label: "Receipt from a customer", direction: "credit" },
  { id: "loan_disbursal", label: "Loan disbursal or limit drawdown", direction: "credit" },
  { id: "cash_deposit", label: "Cash deposit", direction: "credit" },
  { id: "other_credit", label: "Other credit", direction: "credit" },
  { id: "supplier_payment", label: "Payment to a supplier", direction: "debit" },
  { id: "salary", label: "Salary and wages", direction: "debit" },
  { id: "statutory_gst", label: "GST payment", direction: "debit" },
  { id: "loan_emi", label: "Loan instalment", direction: "debit" },
  { id: "bank_charges", label: "Bank charges and penalties", direction: "debit" },
  { id: "other_debit", label: "Other debit", direction: "debit" },
] as const satisfies readonly { id: string; label: string; direction: "credit" | "debit" }[];

/** The summary the engine would give for these rows. */
export function txnSummary(caseId: string, rows: TxnRow[]): TxnSummary {
  const totals = new Map<string, { count: number; amount: number }>();
  const months = new Map<string, { credits: number; debits: number; by: Record<string, number> }>();
  for (const r of rows) {
    const t = totals.get(r.category) ?? { count: 0, amount: 0 };
    t.count += 1;
    t.amount += r.credit || r.debit;
    totals.set(r.category, t);
    if (r.date) {
      const m = months.get(r.date.slice(0, 7)) ?? { credits: 0, debits: 0, by: {} };
      m[r.credit ? "credits" : "debits"] += r.credit || r.debit;
      m.by[r.category] = (m.by[r.category] ?? 0) + (r.credit || r.debit);
      months.set(r.date.slice(0, 7), m);
    }
  }
  return {
    case_id: caseId,
    config_version: "mock",
    total: rows.length,
    by_rule: rows.filter((r) => r.method === "rule" && !r.needs_review).length,
    by_model: rows.filter((r) => r.method === "model").length,
    by_person: rows.filter((r) => r.method === "manual").length,
    unsettled: rows.filter((r) => r.needs_review).length,
    categories: TXN_CATALOGUE.filter((c) => totals.has(c.id)).map((c) => ({
      category: c.id,
      label: c.label,
      direction: c.direction,
      ...totals.get(c.id)!,
    })),
    months: [...months.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([month, m]) => ({ month, credits: m.credits, debits: m.debits, by_category: m.by })),
    accounts: [...new Set(rows.map((r) => r.account))].sort(),
    catalogue: TXN_CATALOGUE.map((c) => ({ ...c })),
    model_error: null,
  };
}

export function emptyConduct(caseId: string): BankConduct {
  return {
    case_id: caseId,
    accounts: [],
    months: [],
    customers: [],
    suppliers: [],
    round_trips: [],
    balances: [],
    promoter_in: 0,
    promoter_out: 0,
    flags: [],
    unsettled_count: 0,
  };
}
