// What a verification's report says (FRD L-15.5), under its task on the Verifications step: the values the
// engine read from the linked report (the configuration names which), each with the page it was read from
// (one click opens it in the document viewer) and a mark while a person has still to confirm it; the tables
// of the report; the related documents of the appraisal beside it (a title search shows the encumbrance
// certificate and the CERSAI search).
//
// Test ids: verification-report (data-id), verification-report-toggle, verification-read-outcome
// (data-outcome), report-value (data-field, data-awaiting), report-awaiting, report-table (data-table),
// report-related (data-type), report-related-missing.
import type {
  LapReportDocument,
  LapReportTable,
  LapReportValue,
  LapVerifications,
  LapVerificationTask,
} from "@/api/types";
import { Chip } from "@/components/common/Panel";
import { t } from "@/config/terminology";
import { formatInr } from "@/domain/cases";
import { labelOf, outcomeTone, useDocumentOpener } from "@/domain/lapVerifications";

/** A value as the report shows it: rupees as rupees, a number as it is, text as read. */
function shown(value: LapReportValue["value"], format: LapReportValue["format"]): string {
  if (value === null || value === undefined) return "";
  if (format === "inr" && typeof value === "number") return formatInr(value);
  return String(value);
}

/** A page of a document as a link that opens it in the viewer. */
function PageLink({
  caseId,
  documentId,
  page,
}: {
  caseId: string;
  documentId: string;
  page: number | null | undefined;
}) {
  const open = useDocumentOpener(caseId);
  if (page === null || page === undefined) return null;
  return (
    <button
      type="button"
      onClick={() => open(documentId, page)}
      title={t("lap.verifications.report.open")}
      className="tabular ml-1.5 text-[11px] text-muted-foreground underline decoration-dotted underline-offset-2 hover:text-primary"
    >
      {t("lap.verifications.report.page", { n: page })}
    </button>
  );
}

function AwaitingMark() {
  return (
    <span data-testid="report-awaiting" className="ml-1.5 inline-block align-middle">
      <Chip tone="flag" title={t("lap.verifications.report.awaitingHelp")}>
        {t("lap.verifications.report.awaiting")}
      </Chip>
    </span>
  );
}

function Values({ caseId, values }: { caseId: string; values: LapReportValue[] }) {
  const open = useDocumentOpener(caseId);
  return (
    <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-2 lg:grid-cols-3">
      {values.map((v) => (
        <div
          key={v.field}
          className="min-w-0"
          data-testid="report-value"
          data-field={v.field}
          data-awaiting={v.awaiting_review}
        >
          <dt className="field-label">{t(v.label)}</dt>
          <dd className="mt-0.5 break-words text-[12.5px] text-foreground">
            {v.value === null || v.value === undefined ? (
              <span className="text-muted-foreground">{t("lap.verifications.report.notRead")}</span>
            ) : (
              <button
                type="button"
                onClick={() => open(v.document_id, v.page ?? 1)}
                title={t("lap.verifications.report.open")}
                className="tabular whitespace-pre-line break-words text-left font-medium underline decoration-border decoration-dotted underline-offset-2 hover:text-primary hover:decoration-primary"
              >
                {shown(v.value, v.format)}
              </button>
            )}
            {v.value !== null && v.value !== undefined && (
              <PageLink caseId={caseId} documentId={v.document_id} page={v.page} />
            )}
            {v.awaiting_review && <AwaitingMark />}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** The columns of a report's table: the cells share the width, the page link takes what it needs. */
const gridOf = (columns: number) => ({
  gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr)) auto`,
});

function Table({ caseId, table }: { caseId: string; table: LapReportTable }) {
  return (
    <div data-testid="report-table" data-table={table.table} className="min-w-0">
      <p className="field-label">
        {t(table.label)}
        {table.awaiting_review && <AwaitingMark />}
      </p>
      {table.rows.length === 0 ? (
        <p className="mt-1 text-[12px] text-muted-foreground">
          {t("lap.verifications.report.noRows")}
        </p>
      ) : (
        <div className="mt-1 overflow-x-auto" role="table" aria-label={t(table.label)}>
          {/* Grid rows, not a table: this sits inside the step's stacked table, whose phone layout would relabel it. */}
          <div
            role="row"
            style={gridOf(table.columns.length)}
            className="grid gap-x-3 border-b border-border px-2 py-1 text-[10.5px] uppercase tracking-[0.06em] text-muted-foreground"
          >
            {table.columns.map((c) => (
              <span key={c} role="columnheader" className="font-medium">
                {t(c)}
              </span>
            ))}
            <span />
          </div>
          {table.rows.map((row, i) => (
            <div
              key={i}
              role="row"
              style={gridOf(table.columns.length)}
              className="grid gap-x-3 border-b border-border/70 px-2 py-1 text-[12px]"
            >
              {row.map((cell, j) => (
                <span key={j} role="cell" className="min-w-0 break-words">
                  {cell === null || cell === undefined ? "—" : String(cell)}
                </span>
              ))}
              <span className="text-right">
                <PageLink caseId={caseId} documentId={table.document_id} page={table.pages[i]} />
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function Document({ caseId, doc }: { caseId: string; doc: LapReportDocument }) {
  return (
    <div className="space-y-3">
      <Values caseId={caseId} values={doc.values} />
      {doc.tables.map((table) => (
        <Table key={table.table} caseId={caseId} table={table} />
      ))}
    </div>
  );
}

/** What the linked report says, with the outcome read from it; or why there is nothing to show yet. */
export function ReportPanel({
  caseId,
  view,
  task,
}: {
  caseId: string;
  view: LapVerifications;
  task: LapVerificationTask;
}) {
  const report = task.report;
  const open = useDocumentOpener(caseId);
  if (!report) {
    return (
      <p className="text-[12.5px] text-muted-foreground" data-testid="verification-report-none">
        {t("lap.verifications.report.none")}
      </p>
    );
  }
  const evidence = task.outcome_read_evidence;
  const related = report.related ?? [];
  const missing = report.related_missing ?? [];
  return (
    <div className="space-y-4" data-testid="verification-report" data-id={task.id}>
      {task.outcome_read && (
        <p
          className="flex flex-wrap items-center gap-1.5 text-[12.5px]"
          data-testid="verification-read-outcome"
          data-outcome={task.outcome_read}
        >
          <span>{t("lap.verifications.report.readOutcome")}</span>
          <Chip tone={outcomeTone(task.outcome_read)}>
            {labelOf(view.outcomes, task.outcome_read)}
          </Chip>
          {evidence && (
            <button
              type="button"
              onClick={() => open(evidence.document_id, evidence.page ?? 1)}
              className="tabular text-[11.5px] text-muted-foreground underline decoration-dotted underline-offset-2 hover:text-primary"
            >
              “{evidence.value}”
              {evidence.page
                ? ` · ${t("lap.verifications.report.page", { n: evidence.page })}`
                : ""}
            </button>
          )}
          {evidence?.awaiting_review && <AwaitingMark />}
        </p>
      )}
      {task.linked_by && (
        <p className="text-[11.5px] text-muted-foreground">
          {task.linked_by === "system"
            ? t("lap.verifications.report.linkedBySystem")
            : t("lap.verifications.report.linkedByPerson", {
                name: task.changed_by_name ?? task.linked_by,
              })}
        </p>
      )}
      <Document caseId={caseId} doc={report.primary} />
      {(related.length > 0 || missing.length > 0) && (
        <div className="space-y-3 border-t border-border pt-3">
          <p className="field-label">{t("lap.verifications.report.related")}</p>
          {related.map((doc) => (
            <div
              key={doc.document_id}
              data-testid="report-related"
              data-type={doc.type}
              className="space-y-2"
            >
              <p className="text-[12.5px] font-medium text-foreground">
                {doc.label ? t(doc.label) : doc.type}
              </p>
              <Document caseId={caseId} doc={doc} />
            </div>
          ))}
          {missing.map((key) => (
            <p
              key={key}
              data-testid="report-related-missing"
              className="text-[12.5px] text-muted-foreground"
            >
              {t(key)}: {t("lap.verifications.report.relatedNone")}
            </p>
          ))}
        </div>
      )}
    </div>
  );
}
