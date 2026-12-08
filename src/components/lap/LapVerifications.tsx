// The Verifications step of a loan against property appraisal (FRD L-15): the legal and technical
// verification of each property, the field visits (FI) to each applicant and self-occupied property, and
// risk containment (RCU) for the appraisal, each tracked from
// proposed to reviewed. The engine proposes them from its configuration as the case stands and keeps
// every change with its reason; this screen shows where each stands and sends a change.
//
// Test ids: verification-report-on-file (data-count), verifications, verifications-summary, verifications-total, verifications-count
// (data-status), verifications-outcome (data-outcome), verification-group (data-scope,
// data-removed), verification (data-id, data-kind, data-scope, data-slot, data-needed),
// verification-name, verification-not-needed, verification-status (data-status), verification-vendor,
// verification-initiated, verification-received, verification-outcome (data-outcome),
// verification-remarks, verification-document, verification-changed, verification-update,
// verification-flagged, verification-report-toggle, verification-panel (see LapVerificationReport.tsx).
import { Fragment, useState } from "react";
import type { LapVerifications, LapVerificationTask } from "@/api/types";
import { Chip, Panel } from "@/components/common/Panel";
import { StackTable } from "@/components/common/StackTable";
import { LoadingBlock, QueryView } from "@/components/common/States";
import { t } from "@/config/terminology";
import { formatDate } from "@/domain/cases";
import {
  CASE_SCOPE,
  documentName,
  groupTasks,
  labelOf,
  outcomeTone,
  statusCounts,
  statusTone,
  taskName,
  useLapVerifications,
  type VerificationGroup,
} from "@/domain/lapVerifications";
import { formatDay } from "@/domain/outputs";
import { useCan } from "@/domain/session";
import { cn } from "@/lib/utils";
import { LapVerificationDialog } from "./LapVerificationDialog";
import { ReportPanel } from "./LapVerificationReport";

const headClass = "px-3 py-2 font-medium";
/** Verification, status, vendor, initiated, report received, outcome, remarks (the rest), last
 * updated, the Update button. */
const COLUMN_WIDTHS = [
  "w-[15%]",
  "w-[10%]",
  "w-[11%]",
  "w-[9%]",
  "w-[9%]",
  "w-[7%]",
  "",
  "w-[12%]",
  "w-[7%]",
];
const cellClass = "px-3 py-2 align-top";

/** Every verification of the case: a summary of where they stand, then one panel per property and
 * one for the appraisal. Only a loan against property case asks the engine for them. */
export function LapVerificationsSection({ caseId, enabled }: { caseId: string; enabled: boolean }) {
  const query = useLapVerifications(caseId, enabled);
  const canChange = useCan("case.create");
  const [updating, setUpdating] = useState<LapVerificationTask | null>(null);
  if (!enabled) return null;
  return (
    <div className="space-y-4 px-4 py-5 sm:px-6" data-testid="verifications">
      <QueryView
        query={query}
        loading={<LoadingBlock rows={5} />}
        isEmpty={(view) => view.tasks.length === 0}
        empty={{
          title: t("lap.verifications.empty.title"),
          description: t("lap.verifications.empty.description"),
        }}
      >
        {(view) => (
          <>
            <Summary view={view} />
            {groupTasks(view.tasks).map((group) => (
              <GroupPanel
                key={group.scope}
                caseId={caseId}
                view={view}
                group={group}
                canChange={canChange}
                onUpdate={setUpdating}
              />
            ))}
            {updating && (
              <LapVerificationDialog
                caseId={caseId}
                view={view}
                task={updating}
                onClose={() => setUpdating(null)}
              />
            )}
          </>
        )}
      </QueryView>
    </div>
  );
}

/** Where the needed verifications stand: how many at each status (they add up to the total), and
 * the outcomes recorded so far. */
function Summary({ view }: { view: LapVerifications }) {
  const counts = statusCounts(view);
  return (
    <Panel
      title={t("lap.verifications.summary.title")}
      testId="verifications-summary"
      action={
        <span
          className="tabular text-[12.5px] text-muted-foreground"
          data-testid="verifications-total"
        >
          {counts.total === 1
            ? t("lap.verifications.summary.totalOne")
            : t("lap.verifications.summary.total", { n: counts.total })}
        </span>
      }
    >
      <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-3 px-4 py-3">
        <ul className="flex flex-wrap gap-x-6 gap-y-2">
          {counts.byStatus.map((s) => (
            <li key={s.id} className="min-w-0" data-testid="verifications-count" data-status={s.id}>
              <span className="field-label block">{labelOf(view.statuses, s.id)}</span>
              <span
                className={cn(
                  "tabular block text-[17px] font-semibold leading-tight",
                  s.count === 0 ? "text-muted-foreground" : "text-foreground",
                )}
              >
                {s.count}
              </span>
            </li>
          ))}
        </ul>
        <div className="min-w-0">
          <span className="field-label block">{t("lap.verifications.summary.outcomes")}</span>
          {counts.byOutcome.length === 0 ? (
            <p className="mt-1 text-[12.5px] text-muted-foreground">
              {t("lap.verifications.summary.noOutcome")}
            </p>
          ) : (
            <p className="mt-1 flex flex-wrap gap-1.5">
              {counts.byOutcome.map((o) => (
                <span key={o.id} data-testid="verifications-outcome" data-outcome={o.id}>
                  <Chip tone={outcomeTone(o.id)}>
                    {labelOf(view.outcomes, o.id)} · <span className="tabular">{o.count}</span>
                  </Chip>
                </span>
              ))}
            </p>
          )}
        </div>
      </div>
    </Panel>
  );
}

/** One property's verifications, or the appraisal's. A property no longer on the appraisal keeps
 * its verifications, each marked no longer needed. */
function GroupPanel({
  caseId,
  view,
  group,
  canChange,
  onUpdate,
}: {
  caseId: string;
  view: LapVerifications;
  group: VerificationGroup;
  canChange: boolean;
  onUpdate: (task: LapVerificationTask) => void;
}) {
  const onCase = group.scope === CASE_SCOPE;
  const ofApplicant = view.kinds.find((k) => k.id === group.tasks[0]?.kind)?.scope === "applicant";
  const title = onCase ? t("lap.verifications.caseScope") : (group.label ?? group.scope);
  const subtitle = group.removed
    ? t("lap.verifications.removedHelp")
    : onCase
      ? t("lap.verifications.caseScopeHelp")
      : ofApplicant
        ? t("lap.verifications.applicantHelp")
        : t("lap.verifications.propertyHelp");
  return (
    <div data-testid="verification-group" data-scope={group.scope} data-removed={group.removed}>
      <Panel title={title} subtitle={subtitle}>
        <div className="overflow-x-auto">
          <StackTable className="stack-skip-empty w-full min-w-[70rem] table-fixed text-[12.5px]">
            {/* The same widths in every panel, so the columns line up from one property to the next. */}
            <colgroup>
              {COLUMN_WIDTHS.map((width, i) => (
                <col key={i} className={width} />
              ))}
            </colgroup>
            <thead>
              <tr className="border-b border-border bg-surface-muted text-left text-[10.5px] uppercase tracking-[0.06em] text-muted-foreground">
                <th className={cn(headClass, "pl-4")}>{t("lap.verifications.col.check")}</th>
                <th className={headClass}>{t("lap.verifications.col.status")}</th>
                <th className={headClass}>{t("lap.verifications.col.vendor")}</th>
                <th className={headClass}>{t("lap.verifications.col.initiated")}</th>
                <th className={headClass}>{t("lap.verifications.col.received")}</th>
                <th className={headClass}>{t("lap.verifications.col.outcome")}</th>
                <th className={headClass}>{t("lap.verifications.col.remarks")}</th>
                <th className={headClass}>{t("lap.verifications.col.changed")}</th>
                <th className={cn(headClass, "pr-4")}>
                  <span className="sr-only">{t("lap.verifications.col.action")}</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/70">
              {group.tasks.map((task) => (
                <TaskRow
                  key={task.id}
                  caseId={caseId}
                  view={view}
                  task={task}
                  canChange={canChange}
                  onUpdate={onUpdate}
                />
              ))}
            </tbody>
          </StackTable>
        </div>
      </Panel>
    </div>
  );
}

/** One verification: its name, where it stands, who carries it out, its dates and what the report
 * found, and the way to update it. */
function TaskRow({
  caseId,
  view,
  task,
  canChange,
  onUpdate,
}: {
  caseId: string;
  view: LapVerifications;
  task: LapVerificationTask;
  canChange: boolean;
  onUpdate: (task: LapVerificationTask) => void;
}) {
  const name = taskName(view, task);
  const [reportOnFile] = task.reports;
  // What the report says is shown from the start for a check whose report is linked.
  const hasPanel = task.needed && task.report !== null;
  const [shown, setShown] = useState(hasPanel);
  return (
    <Fragment>
      <tr
        className={cn(!task.needed && "text-muted-foreground")}
        data-testid="verification"
        data-id={task.id}
        data-kind={task.kind}
        data-scope={task.scope}
        data-slot={task.slot}
        data-needed={task.needed}
      >
        <td className={cn(cellClass, "pl-4")}>
          <span
            className={cn("font-medium", task.needed && "text-foreground")}
            data-testid="verification-name"
          >
            {name}
          </span>
          {task.needed && task.flagged && (
            <span className="mt-1 block" data-testid="verification-flagged">
              <Chip tone="critical" title={t("lap.verifications.report.reviewHelp")}>
                {t("lap.verifications.report.needsReview")}
              </Chip>
            </span>
          )}
          {hasPanel && (
            <button
              type="button"
              onClick={() => setShown((v) => !v)}
              aria-expanded={shown}
              data-testid="verification-report-toggle"
              className="mt-1 block text-left text-[12px] font-medium text-primary hover:underline"
            >
              {shown ? t("lap.verifications.report.hide") : t("lap.verifications.report.show")}
            </button>
          )}
          {!task.needed && task.not_needed && (
            <span className="mt-1 block" data-testid="verification-not-needed">
              <Chip tone="muted" title={t(`lap.verifications.notNeededReason.${task.not_needed}`)}>
                {t("lap.verifications.notNeeded")}
              </Chip>
            </span>
          )}
        </td>
        <td className={cellClass} data-testid="verification-status" data-status={task.status}>
          <Chip
            tone={task.needed ? statusTone(task.status) : "muted"}
            className="whitespace-nowrap"
          >
            {labelOf(view.statuses, task.status)}
          </Chip>
        </td>
        <td className={cellClass} data-testid="verification-vendor">
          {task.vendor ?? "—"}
        </td>
        <td
          className={cn(cellClass, "tabular whitespace-nowrap")}
          data-testid="verification-initiated"
        >
          {task.date_initiated ? formatDay(task.date_initiated) : "—"}
        </td>
        <td
          className={cn(cellClass, "tabular whitespace-nowrap")}
          data-testid="verification-received"
        >
          {task.date_report_received ? formatDay(task.date_report_received) : "—"}
        </td>
        <td
          className={cellClass}
          data-testid="verification-outcome"
          data-outcome={task.outcome ?? ""}
        >
          {task.outcome ? (
            <Chip tone={task.needed ? outcomeTone(task.outcome) : "muted"}>
              {labelOf(view.outcomes, task.outcome)}
            </Chip>
          ) : (
            "—"
          )}
        </td>
        <td className={cn(cellClass, "break-words")} data-testid="verification-remarks">
          {task.remarks ? (
            <span className="whitespace-pre-line break-words">{task.remarks}</span>
          ) : (
            "—"
          )}
          {task.document_id ? (
            <span
              className="mt-0.5 block break-words text-[11.5px] text-muted-foreground"
              data-testid="verification-document"
            >
              {t("lap.verifications.col.document")}: {documentName(view, task.document_id)}
            </span>
          ) : (
            task.needed &&
            reportOnFile && (
              <span
                className="mt-0.5 block break-words text-[11.5px] text-muted-foreground"
                data-testid="verification-report-on-file"
                data-count={task.reports.length}
              >
                {t("lap.verifications.reportOnFile", { file: documentName(view, reportOnFile) })}
              </span>
            )
          )}
        </td>
        <td
          className={cn(cellClass, "text-[12px] text-muted-foreground")}
          data-testid="verification-changed"
        >
          {task.changed_at
            ? t("lap.verifications.changedBy", {
                when: formatDate(task.changed_at),
                name: task.changed_by_name ?? task.changed_by ?? "",
              })
            : t("lap.verifications.notChanged")}
        </td>
        <td className={cn(cellClass, "pr-4 text-right")}>
          <button
            type="button"
            onClick={() => onUpdate(task)}
            disabled={!canChange}
            title={canChange ? undefined : t("lap.verifications.noPermission")}
            aria-label={t("lap.verifications.updateLabel", { check: name })}
            data-testid="verification-update"
            className="inline-flex h-8 items-center rounded border border-border bg-surface px-2.5 text-[12px] font-medium text-foreground hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring disabled:cursor-not-allowed disabled:opacity-50"
          >
            {t("lap.verifications.update")}
          </button>
        </td>
      </tr>
      {hasPanel && shown && (
        <tr data-testid="verification-panel" data-id={task.id} className="bg-surface-muted/40">
          <td colSpan={COLUMN_WIDTHS.length} className="px-4 py-3">
            <ReportPanel caseId={caseId} view={view} task={task} />
          </td>
        </tr>
      )}
    </Fragment>
  );
}
