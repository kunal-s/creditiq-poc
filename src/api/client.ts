import type {
  IntegrityFigure,
  AdjudicationRequest,
  BankConduct,
  CamDataRequest,
  CamOverrideRequest,
  CamTemplate,
  CamTemplateCreate,
  CamTemplates,
  CamRegenerateRequest,
  CamRegenerateResult,
  CamWordsRequest,
  ApprovalMatrixConfig,
  ApprovingAuthority,
  Cam,
  CaseComparison,
  CaseCreate,
  CaseDetail,
  CaseFacts,
  CaseProgress,
  CaseProposal,
  ChecklistPreview,
  ChecklistPreviewRequest,
  CaseSummary,
  ChecklistTaxonomy,
  ComparisonArea,
  ComparisonItem,
  ConfigVersion,
  CrossVerificationView,
  Dashboard,
  DashboardReadiness,
  DirectoryUser,
  EditableSettings,
  AuditPage,
  CaseTrail,
  MessageRequest,
  OutboxMessage,
  PolicyConfig,
  DocumentTypes,
  CaseDocumentType,
  CaseDocumentTypeProposal,
  NewCaseDocumentType,
  NewCaseTypeMapping,
  UserDocumentType,
  FieldValue,
  DocumentExtra,
  Recalculation,
  FileRecord,
  Finding,
  LapApplicantChange,
  LapCaseCreate,
  LapCaseDetail,
  LapForm,
  IndicativeEligibility,
  LapDocumentType,
  LapDraft,
  LapDraftBody,
  LapDraftSummary,
  LapPrefill,
  LapLoanChange,
  LapPropertyChange,
  LapRemoval,
  LapVerificationChange,
  LapVerifications,
  LapIncomeAssessment,
  LapIncomeChoice,
  IntakeCreated,
  LoginResponse,
  LogicalDocument,
  DisplayUnit,
  Meta,
  ModelCalls,
  ModelUsageSummary,
  OutputFormat,
  Party,
  PdNote,
  PolicyAssessment,
  ProposalRequest,
  QueryItem,
  Readiness,
  ReferenceRecord,
  ReviewDecisionRequest,
  ReviewItem,
  SessionUser,
  SettingsChanges,
  SettingsPreview,
  SettingsPublished,
  SettingsPublishRequest,
  Spread,
  TxnCategoryRequest,
  TxnPage,
  TxnRow,
  TxnSummary,
  UploadResult,
  XvDecisionRequest,
  XvItem,
} from "./types";
import type { CopilotAsk, CopilotChat, CopilotChats, CopilotReply } from "./copilot";

const BASE_URL = import.meta.env["VITE_API_BASE_URL"] ?? "http://localhost:8010";
// The case assistant behind the Copilot panel: it takes the same session token. Without its address the Copilot is
// not offered.
const ASSISTANT_URL = import.meta.env["VITE_ASSISTANT_URL"] as string | undefined;
export const copilotAvailable = Boolean(ASSISTANT_URL);

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    /** The response's `detail` when it is structured (e.g. a 409 with duplicates). */
    public detail: unknown = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

// The session token, supplied by domain/session.ts (kept there so this
// module has no React or storage dependency).
let tokenProvider: () => string | null = () => null;
let onUnauthorised: () => void = () => undefined;

export function configureAuth(getToken: () => string | null, unauthorised: () => void) {
  tokenProvider = getToken;
  onUnauthorised = unauthorised;
}

async function send(path: string, init?: RequestInit, base: string = BASE_URL): Promise<Response> {
  const token = tokenProvider();
  // JSON bodies are strings; multipart bodies (FormData) set their own
  // Content-Type with the boundary, so it must not be overridden.
  const json = typeof init?.body === "string";
  const response = await fetch(`${base}${path}`, {
    ...init,
    headers: {
      ...(json ? { "Content-Type": "application/json" } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...init?.headers,
    },
  });
  // Only the engine's refusal of the session signs a person out; the case assistant's is shown in the Copilot.
  if (response.status === 401 && token && base === BASE_URL) onUnauthorised();
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    // The engine refuses with {detail}; the case assistant with {error, message}, kept whole as the detail.
    const detail: unknown = body.detail ?? (typeof body.error === "string" ? body : null);
    const message =
      typeof detail === "string"
        ? detail
        : detail && typeof detail === "object" && "message" in detail
          ? String((detail as { message: unknown }).message)
          : response.statusText;
    throw new ApiError(response.status, message, detail);
  }
  return response;
}

async function request<T>(path: string, init?: RequestInit, base?: string): Promise<T> {
  const response = await send(path, init, base);
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/** A file the engine composed, with the name its Content-Disposition gives it, when the browser
 * lets the page read that header (another origin must expose it). */
export type DownloadedFile = { blob: Blob; filename: string | null };

/** The file name in a Content-Disposition header: the encoded `filename*` first, then `filename`. */
function attachmentName(header: string | null): string | null {
  if (!header) return null;
  const encoded = /filename\*\s*=\s*[^']*'[^']*'([^;]+)/i.exec(header);
  if (encoded) {
    try {
      return decodeURIComponent(encoded[1]!.trim());
    } catch {
      // A malformed encoding: the plain name, if any, still serves.
    }
  }
  const plain = /filename\s*=\s*(?:"([^"]*)"|([^;]+))/i.exec(header);
  return (plain?.[1] ?? plain?.[2] ?? "").trim() || null;
}

async function download(path: string): Promise<DownloadedFile> {
  const response = await send(path);
  return {
    blob: await response.blob(),
    filename: attachmentName(response.headers.get("Content-Disposition")),
  };
}

const q = encodeURIComponent;

/** A query string from the values that are set. */
function params(p: Record<string, string | number | undefined>): string {
  const out = new URLSearchParams();
  for (const [k, v] of Object.entries(p)) if (v !== undefined && v !== "") out.set(k, String(v));
  return out.toString();
}

export const api = {
  login: (email: string, password: string) =>
    request<LoginResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  session: () => request<SessionUser>("/api/auth/session"),
  logout: () => request<undefined>("/api/auth/logout", { method: "POST" }),
  meta: () => request<Meta>("/api/meta"),
  /** Model usage (Administration): the three model call logs summarised by day, service, task and model. */
  modelUsageSummary: (p: Record<string, string | number | undefined>) =>
    request<ModelUsageSummary>(`/api/admin/model-usage/summary?${params(p)}`),
  /** Model usage: the calls that match, newest first, paged. */
  modelUsageCalls: (p: Record<string, string | number | undefined>) =>
    request<ModelCalls>(`/api/admin/model-usage/calls?${params(p)}`),
  displayUnit: () => request<DisplayUnit>("/api/config/display-unit"),

  listCases: () => request<CaseSummary[]>("/api/cases"),
  /** The Workbench: one page of the cases in flight, filtered by the engine, with the counts over every case. */
  dashboard: (p: {
    offset: number;
    limit: number;
    stage: string;
    mine: boolean;
    review: boolean;
  }) =>
    request<Dashboard>(
      `/api/dashboard?${params({ ...p, mine: p.mine ? "true" : undefined, review: p.review ? "true" : undefined })}`,
    ),
  /** Ready for credit and open blocking items over the cases in progress, in one request. */
  dashboardReadiness: () => request<DashboardReadiness>("/api/dashboard/readiness"),
  getCase: (id: string) => request<CaseDetail>(`/api/cases/${q(id)}`),
  caseProgress: (id: string) => request<CaseProgress>(`/api/cases/${q(id)}/progress`),
  proposeCase: (body: ProposalRequest) =>
    request<CaseProposal>("/api/cases/proposals", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** F-12 at intake: what the proposed application will need, before it exists. */
  checklistPreview: (body: ChecklistPreviewRequest) =>
    request<ChecklistPreview>("/api/cases/checklist-preview", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  createCase: (body: CaseCreate) =>
    request<CaseDetail>("/api/cases", { method: "POST", body: JSON.stringify(body) }),
  /** Loan against property: the form a case is created from, with its option lists. */
  lapForm: () => request<LapForm>("/api/lap/form"),
  /** Create a loan against property case from its form: 409 with the matching cases, 422 with
   * what is missing or wrong. */
  createLapCase: (body: LapCaseCreate) =>
    request<CaseDetail>("/api/lap/cases", { method: "POST", body: JSON.stringify(body) }),
  /** The loan, applicants and properties a loan against property case was created with. */
  lapCase: (id: string) => request<LapCaseDetail>(`/api/lap/cases/${q(id)}`),
  /** Read a pasted RM message into proposed values for the form, each with where it was read. */
  proposeLap: (text: string) =>
    request<LapPrefill>("/api/lap/proposals", { method: "POST", body: JSON.stringify({ text }) }),
  /** The signed-in person's saved forms, the latest first. */
  lapDrafts: () => request<LapDraftSummary[]>("/api/lap/drafts"),
  lapDraft: (id: string) => request<LapDraft>(`/api/lap/drafts/${q(id)}`),
  /** Save the form as a draft: a new one, or (with an id) the draft replaced. */
  saveLapDraft: (body: LapDraftBody, id: string | null) =>
    request<LapDraft>(id ? `/api/lap/drafts/${q(id)}` : "/api/lap/drafts", {
      method: id ? "PUT" : "POST",
      body: JSON.stringify(body),
    }),
  deleteLapDraft: (id: string) => request<void>(`/api/lap/drafts/${q(id)}`, { method: "DELETE" }),
  /** What the values declared on a loan against property case's form allow (indicative). */
  lapIndicativeEligibility: (id: string) =>
    request<IndicativeEligibility>(`/api/lap/cases/${q(id)}/indicative-eligibility`),
  /** The document types a person may assign by hand on a loan against property case. */
  lapDocumentTypes: () => request<LapDocumentType[]>("/api/lap/document-types"),
  /** Change an applicant (profile, role, other income, any value of the row), with a reason. */
  changeLapApplicant: (id: string, key: string, body: LapApplicantChange) =>
    request<LapCaseDetail>(`/api/lap/cases/${q(id)}/applicants/${q(key)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** Add a co-applicant or guarantor under the next key. */
  addLapApplicant: (id: string, body: LapApplicantChange) =>
    request<LapCaseDetail>(`/api/lap/cases/${q(id)}/applicants`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Take a co-applicant or guarantor off the case. */
  removeLapApplicant: (id: string, key: string, body: LapRemoval) =>
    request<LapCaseDetail>(`/api/lap/cases/${q(id)}/applicants/${q(key)}/removal`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Change a property's values and its owners. */
  changeLapProperty: (id: string, key: string, body: LapPropertyChange) =>
    request<LapCaseDetail>(`/api/lap/cases/${q(id)}/properties/${q(key)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** Change the loan's values, the case type among them. */
  changeLapLoan: (id: string, body: LapLoanChange) =>
    request<LapCaseDetail>(`/api/lap/cases/${q(id)}/loan`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** The legal, technical and RCU verifications of a loan against property case, as proposed for
   * it now, each with where it stands. */
  lapVerifications: (id: string) =>
    request<LapVerifications>(`/api/lap/cases/${q(id)}/verifications`),
  /** Change one verification: only the fields sent change, with the reason. */
  changeLapVerification: (id: string, taskId: string, body: LapVerificationChange) =>
    request<LapVerifications>(`/api/lap/cases/${q(id)}/verifications/${q(taskId)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  /** Each applicant's income by program, the program applied and the combined income (L-20). */
  lapIncome: (id: string) => request<LapIncomeAssessment>(`/api/lap/cases/${q(id)}/income`),
  /** Apply a program to an applicant, or include or leave out one of their other-income lines, with
   * the reason. */
  chooseLapIncome: (id: string, key: string, body: LapIncomeChoice) =>
    request<LapIncomeAssessment>(`/api/lap/cases/${q(id)}/income/${q(key)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** The New appraisal screen's Create: the case and its files in one request, stored together
   * or not at all (a 422 IntakeRefusal or a 409 duplicate leaves nothing behind). */
  createCaseWithFiles: (body: CaseCreate, files: File[]) => {
    const form = new FormData();
    // A text part (no file name): the engine reads it as the case, not as a document.
    form.append("case", JSON.stringify(body));
    for (const file of files) form.append("files", file, file.name);
    return request<IntakeCreated>("/api/cases/intake", { method: "POST", body: form });
  },
  /** F-13: create the case, opening cross-verification, policy checks and the outputs. */
  openAssessment: (id: string, reason?: string) =>
    request<CaseDetail>(`/api/cases/${q(id)}/assessment`, {
      method: "POST",
      ...(reason ? { body: JSON.stringify({ reason }) } : {}),
    }),
  /** Take the PAN, GSTIN or CIN every document agrees on onto the case (F-10). */
  recordIdentifier: (id: string, field: "pan" | "gstin" | "cin", value: string) =>
    request<CaseDetail>(`/api/cases/${q(id)}/identifiers/${q(field)}`, {
      method: "POST",
      body: JSON.stringify({ value }),
    }),

  deleteCase: (id: string, reason: string) =>
    request<undefined>(`/api/cases/${q(id)}`, {
      method: "DELETE",
      body: JSON.stringify({ reason }),
    }),

  caseFiles: (id: string) => request<FileRecord[]>(`/api/cases/${q(id)}/files`),
  uploadFiles: (id: string, files: File[]) => {
    const form = new FormData();
    for (const file of files) form.append("files", file, file.name);
    return request<UploadResult>(`/api/cases/${q(id)}/files`, { method: "POST", body: form });
  },
  /** A file taken off the case, whatever its outcome; its content may then be sent again. */
  removeFile: (id: string, fileId: string) =>
    request<void>(`/api/cases/${q(id)}/files/${q(fileId)}`, { method: "DELETE" }),
  /** A new upload in a file's place: the file is removed, then the upload registered. */
  replaceFile: (id: string, fileId: string, files: File[]) => {
    const form = new FormData();
    for (const file of files) form.append("files", file, file.name);
    return request<UploadResult>(`/api/cases/${q(id)}/files/${q(fileId)}/replace`, {
      method: "POST",
      body: form,
    });
  },
  caseDocuments: (id: string) => request<LogicalDocument[]>(`/api/cases/${q(id)}/documents`),
  /** Set the types a document's pages are read as, each a document of its own (recorded with the reason). */
  setDocumentTypes: (id: string, documentId: string, typeIds: string[], reason: string) =>
    request<{ job_id?: string | null }>(`/api/cases/${q(id)}/documents/${q(documentId)}/types`, {
      method: "PUT",
      body: JSON.stringify({ type_ids: typeIds, reason }),
    }),
  /** Set the period a document covers (recorded with the reason and what was there before). */
  setDocumentPeriod: (id: string, documentId: string, start: string, end: string, reason: string) =>
    request<{ job_id?: string | null }>(`/api/cases/${q(id)}/documents/${q(documentId)}/period`, {
      method: "PUT",
      body: JSON.stringify({ start, end, reason }),
    }),
  /** The rendered page image (PNG); `page` is the absolute page in the source file. */
  pageImage: async (id: string, documentId: string, page: number) => {
    const response = await send(`/api/cases/${q(id)}/documents/${q(documentId)}/pages/${page}`);
    return response.blob();
  },
  /** A file's integrity checks run again under the published configuration, its documents untouched. */
  recheckIntegrity: (id: string, fileId: string) =>
    request<{ queued: boolean }>(`/api/cases/${q(id)}/files/${q(fileId)}/integrity/recheck`, {
      method: "POST",
    }),
  /** A person's conclusion on a file's integrity, with the reason (F-07A). */
  reviewIntegrity: (
    id: string,
    fileId: string,
    body: { decision: "genuine" | "altered" | "unclear" | "not_completed"; reason: string },
  ) =>
    request<FileRecord>(`/api/cases/${q(id)}/files/${q(fileId)}/integrity/review`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** A file in exception sent through processing again, as received. */
  readFileAgain: (id: string, fileId: string) =>
    request<FileRecord>(`/api/cases/${q(id)}/files/${q(fileId)}/read-again`, { method: "POST" }),
  /** Every figure the integrity page checks read in a file, with its place, font and size. */
  fileFigures: (id: string, fileId: string) =>
    request<IntegrityFigure[]>(`/api/cases/${q(id)}/files/${q(fileId)}/figures`),
  /** A received file's rendered page (PNG), for its integrity view. */
  filePageImage: async (id: string, fileId: string, page: number) => {
    const response = await send(`/api/cases/${q(id)}/files/${q(fileId)}/pages/${page}`);
    return response.blob();
  },
  caseParties: (id: string) => request<Party[]>(`/api/cases/${q(id)}/parties`),
  caseFields: (id: string, documentId?: string) =>
    request<FieldValue[]>(
      `/api/cases/${q(id)}/fields${documentId ? `?document_id=${q(documentId)}` : ""}`,
    ),
  /** Each document's extra data as read: lines and tables no field claimed, with their pages. */
  caseExtraData: (id: string) => request<DocumentExtra[]>(`/api/cases/${q(id)}/extra-data`),
  /** What each approved change on the Extractions tab moved when the case was recalculated, the latest first. */
  caseRecalculations: (id: string) =>
    request<Recalculation[]>(`/api/cases/${q(id)}/recalculations`),
  caseChecklist: (id: string) => request<Readiness>(`/api/cases/${q(id)}/checklist`),
  caseQueries: (id: string) => request<QueryItem[]>(`/api/cases/${q(id)}/queries`),
  caseFindings: (id: string) => request<Finding[]>(`/api/cases/${q(id)}/findings`),
  caseCrossVerification: (id: string) =>
    request<CrossVerificationView>(`/api/cases/${q(id)}/cross-verification`),
  /** Accept, dismiss or escalate a discrepancy; every decision needs a comment (F-19). */
  decideCrossVerification: (id: string, findingId: string, body: XvDecisionRequest) =>
    request<XvItem>(`/api/cases/${q(id)}/cross-verification/findings/${q(findingId)}/decision`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Put what would complete a check that could not run on the query list (F-14). */
  queryCrossVerification: (id: string, findingId: string) =>
    request<XvItem>(`/api/cases/${q(id)}/cross-verification/findings/${q(findingId)}/query`, {
      method: "POST",
    }),
  caseFacts: (id: string) => request<CaseFacts>(`/api/cases/${q(id)}/facts`),
  casePolicy: (id: string) => request<PolicyAssessment>(`/api/cases/${q(id)}/policy`),
  caseApprovingAuthority: (id: string) =>
    request<ApprovingAuthority>(`/api/cases/${q(id)}/approving-authority`),
  caseComparison: (id: string) => request<CaseComparison>(`/api/cases/${q(id)}/comparison`),
  confirmReference: (id: string) =>
    request<ReferenceRecord>(`/api/cases/${q(id)}/reference/confirm`, { method: "POST" }),
  adjudicate: (id: string, area: ComparisonArea, key: string, body: AdjudicationRequest) =>
    request<ComparisonItem>(`/api/cases/${q(id)}/comparison/${q(area)}/${q(key)}/adjudication`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  caseSpread: (id: string) => request<Spread>(`/api/cases/${q(id)}/spread`),
  /** The case's statement transactions, each filed under a category (the Banking view). */
  caseTransactions: (id: string, filter: Record<string, string | number | boolean | undefined>) => {
    const params = new URLSearchParams();
    for (const [k, v] of Object.entries(filter))
      if (v !== undefined && v !== "") params.set(k, String(v));
    return request<TxnPage>(`/api/cases/${q(id)}/transactions?${params}`);
  },
  caseTransactionsSummary: (id: string) =>
    request<TxnSummary>(`/api/cases/${q(id)}/transactions/summary`),
  caseBankConduct: (id: string) => request<BankConduct>(`/api/cases/${q(id)}/transactions/conduct`),
  /** A person files one transaction under a category, with the reason. */
  categoriseTransaction: (id: string, txn: string, body: TxnCategoryRequest) =>
    request<TxnRow>(`/api/cases/${q(id)}/transactions/${q(txn)}/category`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  clearTransactionCategory: (id: string, txn: string) =>
    request<TxnRow>(`/api/cases/${q(id)}/transactions/${q(txn)}/category`, { method: "DELETE" }),
  caseCam: (id: string) => request<Cam>(`/api/cases/${q(id)}/cam`),
  /** A CAM section in a person's words, or a copilot redraft a person keeps (F-23). */
  camWords: (id: string, sectionId: string, body: CamWordsRequest) =>
    request<Cam>(`/api/cases/${q(id)}/cam/sections/${q(sectionId)}/words`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** Back to the engine's draft of a section. */
  camRestore: (id: string, sectionId: string) =>
    request<Cam>(`/api/cases/${q(id)}/cam/sections/${q(sectionId)}/words`, { method: "DELETE" }),
  /** The copilot's redraft of a section, not yet kept. */
  camRegenerate: (id: string, sectionId: string, body: CamRegenerateRequest) =>
    request<CamRegenerateResult>(`/api/cases/${q(id)}/cam/sections/${q(sectionId)}/regenerate`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  camOverride: (id: string, sectionId: string, body: CamOverrideRequest) =>
    request<Cam>(`/api/cases/${q(id)}/cam/sections/${q(sectionId)}/overrides`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Every CAM template, the default first, with the parts a new one may draw on. */
  camTemplates: () => request<CamTemplates>("/api/cam/templates"),
  createCamTemplate: (body: CamTemplateCreate) =>
    request<CamTemplate>("/api/cam/templates", { method: "POST", body: JSON.stringify(body) }),
  /** The template a case's memo follows. */
  chooseCamTemplate: (id: string, templateId: string) =>
    request<Cam>(`/api/cases/${q(id)}/cam/template`, {
      method: "PUT",
      body: JSON.stringify({ template_id: templateId }),
    }),
  camRequest: (id: string, sectionId: string, body: CamDataRequest) =>
    request<Cam>(`/api/cases/${q(id)}/cam/sections/${q(sectionId)}/requests`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  casePdNote: (id: string) => request<PdNote>(`/api/cases/${q(id)}/pd-note`),
  /** The draft CAM as a file: an Excel workbook, a sheet a section, or PDF (F-23.5). */
  camFile: (id: string, format: OutputFormat) =>
    download(`/api/cases/${q(id)}/cam/download?format=${q(format)}`),
  /** The PD question note as a file, with space to record each answer (F-24.3). */
  pdNoteFile: (id: string, format: OutputFormat) =>
    download(`/api/cases/${q(id)}/pd-note/download?format=${q(format)}`),
  reviewQueue: (options: { caseId?: string; includeDecided?: boolean } = {}) => {
    const params = new URLSearchParams();
    if (options.caseId) params.set("case_id", options.caseId);
    if (options.includeDecided) params.set("include_decided", "true");
    const qs = params.toString();
    return request<ReviewItem[]>(`/api/review${qs ? `?${qs}` : ""}`);
  },
  decideReview: (itemId: string, body: ReviewDecisionRequest) =>
    request<ReviewItem>(`/api/review/${q(itemId)}/decision`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** A maker's change to an extracted figure, with the reason and, optionally, the paper it rests
   * on (multipart); it waits for a checker and nothing reads it until then. */
  editField: (
    id: string,
    fieldId: string,
    body: { value: string; reason: string; file: File | null },
  ) => {
    const form = new FormData();
    form.append("value", body.value);
    form.append("reason", body.reason);
    if (body.file) form.append("files", body.file, body.file.name);
    return request<ReviewItem>(`/api/cases/${q(id)}/fields/${q(fieldId)}/edit`, {
      method: "POST",
      body: form,
    });
  },
  /** The paper attached to a changed figure. */
  editAttachment: (itemId: string) => download(`/api/review/${q(itemId)}/attachment`),

  documentTypes: () => request<DocumentTypes>("/api/config/document-types"),
  /** The document types made for this appraisal (F-09.8). */
  caseDocumentTypes: (id: string) =>
    request<CaseDocumentType[]>(`/api/cases/${q(id)}/document-types`),
  makeCaseDocumentType: (id: string, body: NewCaseDocumentType) =>
    request<CaseDocumentType>(`/api/cases/${q(id)}/document-types`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Map a case document type to a checklist item; a mandatory one waits for a checker (F-09.9). */
  mapCaseDocumentType: (id: string, typeId: string, body: NewCaseTypeMapping) =>
    request<CaseDocumentType>(`/api/cases/${q(id)}/document-types/${q(typeId)}/mappings`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Types people made on appraisals, for the Administrator to consider publishing (F-09.10). */
  caseDocumentTypeProposals: () =>
    request<CaseDocumentTypeProposal[]>("/api/admin/case-document-types"),
  /** The user-defined document types offered on this appraisal: those of its product (F-09.11). */
  caseUserDocumentTypes: (id: string) =>
    request<UserDocumentType[]>(`/api/cases/${q(id)}/user-document-types`),
  /** Every user-defined document type, or one product's (Administration). */
  userDocumentTypes: (product?: string) =>
    request<UserDocumentType[]>(
      `/api/user-document-types${product ? `?product=${q(product)}` : ""}`,
    ),
  /** This appraisal's own type made from a user-defined one (or the one of that name it has
   * already), to assign with the review decision `assign` (F-09.11). */
  takeUserDocumentType: (id: string, typeId: string) =>
    request<CaseDocumentType>(`/api/cases/${q(id)}/user-document-types/${q(typeId)}/use`, {
      method: "POST",
    }),
  checklistTaxonomy: () => request<ChecklistTaxonomy>("/api/config/checklist-taxonomy"),
  policyConfig: () => request<PolicyConfig>("/api/config/policy"),
  approvalMatrixConfig: () => request<ApprovalMatrixConfig>("/api/config/approval-matrix"),
  configVersions: () => request<ConfigVersion[]>("/api/config/versions"),
  /** The configuration in force: when and by whom it was published. */
  configInForce: () => request<{ published_at: string; author: string }>("/api/config/version"),
  /** The settings an Administrator edits, as the version in force has them (F-00.6). */
  adminSettings: () => request<EditableSettings>("/api/admin/settings"),
  /** What the changes would change and why they could not be published; publishes nothing. */
  previewSettings: (changes: SettingsChanges) =>
    request<SettingsPreview>("/api/admin/settings/preview", {
      method: "POST",
      body: JSON.stringify(changes),
    }),
  /** Publish the changes as a new version; 422 with `detail.problems` when they cannot be. */
  publishSettings: (body: SettingsPublishRequest) =>
    request<SettingsPublished>("/api/admin/settings/publish", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  users: () => request<DirectoryUser[]>("/api/users"),
  /** The customer messages recorded on an appraisal, newest first. */
  caseMessages: (caseId: string) => request<OutboxMessage[]>(`/api/cases/${q(caseId)}/messages`),
  /** Record a customer message for sending; the same idempotency key never records it twice. */
  sendCaseMessage: (caseId: string, body: MessageRequest) =>
    request<OutboxMessage>(`/api/cases/${q(caseId)}/messages`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** What happened on one appraisal, newest first (anyone who may open it). */
  caseTrail: (caseId: string, limit: number) =>
    request<CaseTrail>(`/api/cases/${encodeURIComponent(caseId)}/trail?limit=${limit}`),
  /** Copilot: one question about the open case, in a new chat or the one given; the answer comes back whole. */
  copilotAsk: (body: CopilotAsk) =>
    request<CopilotReply>("/chat", { method: "POST", body: JSON.stringify(body) }, ASSISTANT_URL),
  /** Copilot: the user's earlier chats on a case, newest first. */
  copilotChats: (caseId: string) =>
    request<CopilotChats>(`/chat/history?case_id=${q(caseId)}&limit=50`, undefined, ASSISTANT_URL),
  /** Copilot: one earlier chat, every question with its answer. */
  copilotChat: (chatId: string) =>
    request<CopilotChat>(`/chat/history/${q(chatId)}`, undefined, ASSISTANT_URL),
  audit: (params: { caseId?: string; actor?: string; action?: string; before?: number }) => {
    const q = new URLSearchParams();
    if (params.caseId) q.set("case_id", params.caseId);
    if (params.actor) q.set("actor", params.actor);
    if (params.action) q.set("action", params.action);
    if (params.before) q.set("before", String(params.before));
    q.set("limit", "50");
    return request<AuditPage>(`/api/audit?${q.toString()}`);
  },
};
