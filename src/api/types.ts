// Types for the engine API, generated from its OpenAPI schema
// (docs/functional-requirements.md AD-4). Run `npm run gen:api` after
// changing engine/contracts; never edit schema.gen.ts by hand.
import type { components } from "./schema.gen";

type S = components["schemas"];

export type CaseSummary = S["CaseSummary"];
/** The opening Workbench, one page of in-flight cases with the counts over every case. */
export type Dashboard = S["Dashboard"];
export type DashboardReadiness = S["DashboardReadiness"];
export type CaseDetail = S["CaseDetail"];
export type CaseCreate = S["CaseCreate"];
export type HeaderField = S["HeaderField"];
export type Stage = CaseSummary["stage"];
export type FileRecord = S["FileRecord"];
/** One integrity check on a file (F-07A): an indicator for a person, never a verdict. */
export type IntegrityFinding = S["IngestIntegrityFinding"];
/** What a file says about itself, as the integrity stage read it (F-07A). */
export type IntegrityFacts = S["IngestIntegrityFacts"];
export type IntegrityFigure = S["IngestIntegrityFigure"];
export type FileStatus = FileRecord["status"];
export type LogicalDocument = S["LogicalDocument"];
export type DocumentStatus = LogicalDocument["status"];
export type Grade = LogicalDocument["grade"];
export type PageInfo = S["PageInfo"];
export type Classification = S["Classification"];
export type ExitTier = Classification["exit_tier"];
export type Candidate = S["Candidate"];
export type FieldValue = S["FieldValue"];
export type DocumentExtra = S["DocumentExtra"];
export type FieldStatus = FieldValue["status"];
export type FieldMethod = FieldValue["method"];
export type Recalculation = S["Recalculation"];
export type RecalculationChange = S["RecalculationChange"];
export type Evidence = S["Evidence"];
export type Readiness = S["Readiness"];
export type ChecklistItemState = S["ChecklistItemState"];
/** Loan against property: a requirement that does not apply, and why (L-06.5). */
export type NotApplicableItem = S["NotApplicableItem"];
export type ChecklistStatus = ChecklistItemState["status"];
export type ChecklistTaxonomy = S["ChecklistTaxonomySection"];
export type ChecklistItemDef = S["ChecklistItemDef"];
export type QueryItem = S["QueryItem"];
export type QueryGroup = QueryItem["group"];
export type Finding = S["Finding"];
export type ReviewItem = S["ReviewItem"];
export type ReviewKind = ReviewItem["kind"];
export type ReviewDecision = NonNullable<ReviewItem["decision"]>;
export type ReviewDecisionRequest = S["ReviewDecisionRequest"];
export type SessionUser = S["SessionUser"];
export type LoginResponse = S["LoginResponse"];
export type Meta = S["Meta"];
export type ModelUsageSummary = S["ModelUsageSummary"];
export type ModelUsageRow = S["ModelUsageRow"];
export type ModelCalls = S["ModelCalls"];
export type ModelCall = S["ModelCall"];
export type DisplayUnit = S["DisplayUnit"];
export type Option = S["Option"];
export type CaseProposal = S["CaseProposal"];
export type ProposalRequest = S["ProposalRequest"];
export type ChecklistPreview = S["ChecklistPreview"];
export type ChecklistPreviewItem = S["ChecklistPreviewItem"];
export type ChecklistPreviewRequest = S["ChecklistPreviewRequest"];
export type ProposedField = S["ProposedField"];
export type ProposedStatus = ProposedField["status"];
export type ProposedCandidate = S["ProposedCandidate"];
export type Span = S["Span"];
export type StrippedSpan = S["StrippedSpan"];
export type CoverageRule = S["CoverageRule"];
export type UploadResult = S["UploadResult"];
/** A product a case is opened under, with the lists a case of it carries (config/app.yaml). */
export type ProductMeta = S["ProductMeta"];
/** The New appraisal form of one product (config/intake.yaml): its start rules and sections. */
export type IntakeProduct = S["IntakeProduct"];
export type IntakeSection = S["IntakeSection"];
export type IntakeField = S["IntakeField"];
export type IntakeFieldType = IntakeField["type"];
export type IntakeIdentifier = S["IntakeIdentifier"];
/** POST /api/cases/intake: the case and its files, created together. */
export type IntakeCreated = S["IntakeCreated"];
/** Why POST /api/cases/intake created nothing (its 422 detail). */
export type IntakeRefusal = S["IntakeRefusal"];
/** One row of a repeating section: each field with its own provenance (F-01.2). */
export type GroupRow = NonNullable<CaseCreate["groups"]>[string][number];
export type Party = S["Party"];
export type PartyRole = Party["role"];
export type DocumentTypeDef = S["DocumentTypeDef"];
export type DocumentTypeGroup = DocumentTypeDef["group"];
export type DocumentTypes = S["DocumentTypesSection"];
/** A document type a person made for one appraisal (F-09.8); never offered to the classifier. */
export type CaseDocumentType = S["CaseDocumentType"];
export type CaseDocumentTypeField = S["CaseDocumentTypeField"];
export type NewCaseDocumentType = S["NewCaseDocumentType"];
/** A case document type mapped to a checklist item (F-09.9). */
export type CaseTypeMapping = S["CaseTypeMapping"];
export type NewCaseTypeMapping = S["NewCaseTypeMapping"];
/** Case document types of one name across appraisals, for the Administrator (F-09.10). */
export type CaseDocumentTypeProposal = S["CaseDocumentTypeProposal"];
/** A document type saved for every appraisal of one product (F-09.11); a person assigns it, never
 * the classifier, and the appraisal then has its own type made from it. */
export type UserDocumentType = S["UserDocumentType"];
/** Where a field came from: the published schema, named by a person, or proposed by the model. */
export type FieldOrigin = NonNullable<FieldValue["origin"]>;
export type CaseProgress = S["CaseProgress"];
export type AssessmentGate = S["AssessmentGate"];
export type StageProgress = S["StageProgress"];
export type StageKey = StageProgress["key"];
export type StageStatus = StageProgress["status"];
export type FindingSide = S["FindingSide"];
export type FindingOutcome = Finding["outcome"];
export type FindingArea = NonNullable<Finding["area"]>;
export type FindingSeverity = Finding["severity"];
export type FindingDetail = S["FindingDetail"];
export type SourceColumn = S["SourceColumn"];
export type ColumnUnit = SourceColumn["unit"];
export type Provenance = NonNullable<SourceColumn["provenance"]>[number];
export type EvidenceRow = S["EvidenceRow"];
export type EvidenceRowKind = EvidenceRow["kind"];
export type GapLeg = S["GapLeg"];
export type CrossVerificationView = S["CrossVerificationView"];
export type XvArea = S["XvArea"];
export type XvAreaStatus = XvArea["status"];
export type XvItem = S["XvItem"];
export type XvCounts = S["XvCounts"];
export type XvRun = S["XvRun"];
export type XvDecision = S["XvDecision"];
export type XvDecisionKind = XvDecision["decision"];
export type XvReopened = S["XvReopened"];
export type XvDecisionRequest = S["XvDecisionRequest"];
export type XvHighlight = S["XvHighlight"];
export type XvFact = S["XvFact"];
export type FactValue = S["FactValue"];
export type PersonEntry = S["PersonEntry"];
export type CaseFacts = S["CaseFacts"];
export type TurnoverYear = S["TurnoverYear"];
export type TurnoverFigure = S["TurnoverFigure"];
export type AccountCredits = S["AccountCredits"];
export type Obligation = S["Obligation"];
export type AccountFact = S["AccountFact"];
export type FacilityFact = S["FacilityFact"];
export type PolicyAssessment = S["PolicyAssessment"];
export type NormResult = S["NormResult"];
export type NormOutcome = NormResult["outcome"];
export type NormFamily = NormResult["family"];
export type NormPart = S["NormPart"];
export type NormStep = S["NormStep"];
export type NormFigure = S["NormFigure"];
export type PolicyCounts = S["PolicyCounts"];
export type PolicyGroup = S["PolicyGroup"];
export type PolicyGroupStatus = PolicyGroup["status"];
export type Spread = S["Spread"];
export type TxnRow = S["TxnRow"];
export type TxnPage = S["TxnPage"];
export type TxnSummary = S["TxnSummary"];
export type TxnCategoryRef = S["TxnCategoryRef"];
export type TxnCategoryTotal = S["TxnCategoryTotal"];
export type TxnCategoryRequest = S["TxnCategoryRequest"];
export type BankConduct = S["BankConduct"];
export type ConductFlag = S["ConductFlag"];
export type MonthConduct = S["MonthConduct"];
export type PartyShare = S["PartyShare"];
export type RoundTrip = S["RoundTrip"];
export type AccountBalances = S["AccountBalances"];
export type SpreadRow = S["SpreadRow"];
export type SpreadCell = S["SpreadCell"];
export type SpreadCheck = S["SpreadCheck"];
export type CellWorking = S["CellWorking"];
export type CellInput = S["CellInput"];
export type CellSource = S["CellSource"];
export type CellEdit = S["CellEdit"];
export type EditTarget = S["EditTarget"];
export type WorkingCapitalAssessment = S["WorkingCapitalAssessment"];
export type Cam = S["Cam"];
export type CamText = S["CamText"];
export type CamSection = S["CamSection"];
export type CamPart = S["CamPart"];
export type CamReview = S["CamReview"];
export type CamOverride = S["CamOverride"];
export type CamRequest = S["CamRequest"];
export type CamWordsRequest = S["CamWordsRequest"];
export type CamRegenerateRequest = S["CamRegenerateRequest"];
export type CamRegenerateResult = S["CamRegenerateResult"];
export type CamOverrideRequest = S["CamOverrideRequest"];
export type CamDataRequest = S["CamDataRequest"];
export type CamTemplate = S["CamTemplate"];
export type CamTemplates = S["CamTemplates"];
export type CamTemplateSection = S["CamTemplateSection"];
export type CamTemplateCreate = S["CamTemplateCreate"];
export type CamBlock = S["CamBlock"];
export type CamBlockKind = CamBlock["kind"];
export type CamFact = S["CamFact"];
export type CamTable = S["CamTable"];
export type CamSummaryItem = S["CamSummaryItem"];
export type CamSummaryKind = CamSummaryItem["kind"];
export type CamSignOff = S["CamSignOff"];
export type OutputSource = S["OutputSource"];
export type PdNote = S["PdNote"];
export type PdQuestion = S["PdQuestion"];
export type PdArea = PdQuestion["area"];
export type PdTopic = S["PdTopic"];
export type PdPerson = S["PdPerson"];
export type PdRef = S["PdRef"];
/** The files the draft CAM and the PD note download as (F-23.5, F-24.3); only the CAM is a workbook. */
export type OutputFormat = "docx" | "pdf" | "xlsx";
/** The outputs that download, as the decision log names them. */
export type OutputKind = "cam" | "pd_note";
export type NormInput = S["NormInput"];
export type NormComponent = S["NormComponent"];
export type ApprovingAuthority = S["ApprovingAuthority"];
export type AuthorityStep = S["AuthorityStep"];
export type AuthorityRef = S["AuthorityRef"];
export type ApprovalMatrixConfig = S["ApprovalMatrixSection"];
export type CaseComparison = S["CaseComparison"];
export type ComparisonItem = S["ComparisonItem"];
export type ComparisonArea = ComparisonItem["area"];
export type ComparisonStatus = ComparisonItem["status"];
export type ComparisonNote = NonNullable<ComparisonItem["notes"]>[number];
export type ReferenceRecord = S["ReferenceRecord"];
export type AdjudicationRequest = S["AdjudicationRequest"];
export type Verdict = AdjudicationRequest["verdict"];
export type AreaScore = S["AreaScore"];

export type ConfigVersion = S["ConfigVersion"];
export type DirectoryUser = S["DirectoryUser"];
export type AuditEntry = S["AuditEntry"];
export type AuditPage = S["AuditPage"];
export type CaseTrail = S["CaseTrail"];
export type OutboxMessage = S["OutboxMessage"];
export type MessageRequest = S["MessageRequest"];
export type PolicyConfig = S["PolicySection"];
export type EditableSettings = S["EditableSettings"];
export type EditableTolerance = S["EditableTolerance"];
export type EditableRatio = S["EditableRatio"];
export type EditableNorm = S["EditableNorm"];
export type EditableRule = S["EditableRule"];
export type RuleSeverity = EditableRule["severity"];
export type EditableMatrix = S["EditableMatrix"];
export type EditableAuthority = S["EditableAuthority"];
export type EditableProduct = S["EditableProduct"];
export type EditableBand = S["EditableBand"];
export type EditableDeviation = S["EditableDeviation"];
export type SettingsChanges = S["SettingsChanges"];
export type SettingsPublishRequest = S["SettingsPublishRequest"];
export type SettingChange = S["SettingChange"];
export type SettingsPreview = S["SettingsPreview"];
export type SettingsPublished = S["SettingsPublished"];
// Verification fields on the Settings screen: the rules as published, what they may be built from,
// a draft's problems and a draft tried on an appraisal.
export type VerificationCatalogue = S["VerificationCatalogue"];
export type VerificationOptions = S["VerificationOptions"];
export type CatalogueDocumentType = S["CatalogueDocumentType"];
export type CatalogueLine = S["CatalogueLine"];
export type VerificationField = S["VerificationField"];
export type SourceSpec = S["SourceSpec"];
export type CompareSpec = S["CompareSpec"];
export type Limit = S["Limit"];
export type WindowsSpec = S["WindowsSpec"];
export type CompletedYearsWindow = S["CompletedYearsWindow"];
export type YearToDateWindow = S["YearToDateWindow"];
export type MembersSpec = S["MembersSpec"];
export type MemberListSpec = S["MemberListSpec"];
export type AttributeSpec = S["AttributeSpec"];
export type AttributeSource = S["AttributeSource"];
export type RowFilter = S["RowFilter"];
export type CompositeKey = S["CompositeKey"];
export type KeyPart = S["KeyPart"];
export type FieldDraft = S["FieldDraft"];
export type FieldCheck = S["FieldCheck"];
export type FieldTrialRequest = S["FieldTrialRequest"];
export type FieldTrial = S["FieldTrial"];
export type TrialCombined = S["TrialCombined"];

/** A product of config/app.yaml; one with `form` set is created from its own form. */
export type ProductOption = S["ProductMeta"];
/** Loan against property: the form a case is created from (config/lap_intake.yaml). */
export type LapForm = S["LapForm"];
export type LapSection = S["LapSection"];
export type LapField = S["LapField"];
export type LapOption = S["LapOption"];
export type LapRow = S["LapRow"];
export type LapCaseCreate = S["LapCaseCreate"];
export type LapCaseDetail = S["LapCaseDetail"];
export type LapApplicant = S["LapApplicant"];
export type LapProperty = S["LapProperty"];
/** Changes to a loan against property case after it was created (L-03.7): each with a reason. */
export type LapApplicantChange = S["LapApplicantChange"];
export type LapPropertyChange = S["LapPropertyChange"];
export type LapLoanChange = S["LapLoanChange"];
export type LapRemoval = S["LapRemoval"];
/** Loan against property, the intake extras: a pasted message read into proposed values (L-02.1),
 * a form saved as a draft (L-02.4), the indicative eligibility from declared values (L-05), and the
 * document types a person may assign by hand (TC-L14). */
export type LapPrefill = S["LapPrefill"];
export type LapProposedValue = S["LapProposedValue"];
export type LapDraftBody = S["LapDraftBody"];
export type LapDraft = S["LapDraft"];
export type LapDraftSummary = S["LapDraftSummary"];
export type IndicativeEligibility = S["IndicativeEligibility"];
export type EligibilityLimit = S["EligibilityLimit"];
export type LapDocumentType = S["LapDocumentType"];
/** Loan against property: the legal, technical and RCU verifications of a case (L-15), and a change
 * to one, sent with its reason. */
export type LapVerifications = S["LapVerifications"];
export type LapVerificationTask = S["LapVerificationTask"];
export type LapVerificationKind = S["LapVerificationKind"];
export type LapVerificationLabel = S["LapVerificationLabel"];
export type LapVerificationDocument = S["LapVerificationDocument"];
export type LapVerificationReport = S["LapVerificationReport"];
export type LapReportDocument = S["LapReportDocument"];
export type LapReportValue = S["LapReportValue"];
export type LapReportTable = S["LapReportTable"];
export type LapOutcomeEvidence = S["LapOutcomeEvidence"];
export type LapRcuPack = S["LapRcuPack"];
export type LapRcuPick = S["LapRcuPick"];
export type LapVerificationChange = S["LapVerificationChange"];
/** Loan against property: each applicant's income by program (L-20), and the analyst's choice of the
 * program applied or of an other-income line, sent with its reason. */
export type LapIncomeAssessment = S["LapIncomeAssessment"];
export type LapApplicantIncome = S["ApplicantIncome"];
export type LapIncomeProgram = S["IncomeProgram"];
export type LapIncomeFigure = S["IncomeFigure"];
export type LapIncomeFactor = S["IncomeFactor"];
export type LapOtherIncomeLine = S["OtherIncomeLine"];
export type LapIncomeChoiceRecord = S["IncomeChoiceRecord"];
export type LapIncomeChoice = S["LapIncomeChoice"];
