import type { CrossVerificationView } from "@/api/types";
import { t } from "@/config/terminology";

/** One line on where the board stands, from the view's counts: how many discrepancies still need
 * a decision, else that every one is decided or none was found. */
function summaryLine(view: CrossVerificationView): string {
  if (view.items.length === 0) return t("crossVerification.summary.notRun");
  const { total, adjudicated } = view.counts;
  const open = total - adjudicated;
  const notRun = view.items.filter(
    (i) => i.finding.outcome === "incomplete" || i.finding.outcome === "error",
  ).length;
  if (total === 0)
    return notRun > 0
      ? t("crossVerification.summary.noneNotRun", { n: notRun })
      : t("crossVerification.summary.none");
  if (open <= 0) return t("crossVerification.summary.decided");
  return open === 1
    ? t("crossVerification.summary.one")
    : t("crossVerification.summary.many", { n: open });
}

/** The tab's header: what the board found, and the way on to the draft, closed while a
 * blocking discrepancy is open. */
export function BoardHeader({
  caseId,
  view,
}: {
  caseId: string;
  view: CrossVerificationView | undefined;
}) {
  return (
    <div className="border-b border-border bg-surface px-4 py-4 sm:px-6" data-testid="xv-header">
      {/* What the step is and where it stands. The case's discrepancies are decided on this
          board (Review, and each one's decision), not in the review queue; the way on is the
          bar at the foot of the step. */}
      <div className="min-w-0">
        <p className="field-label break-words">{t("crossVerification.kicker", { id: caseId })}</p>
        <h2 className="text-[19px] font-semibold tracking-tight text-foreground">
          {t("page.crossVerification.title")}
        </h2>
        {view && (
          <p
            className="mt-1 max-w-3xl text-[13px] text-muted-foreground"
            data-testid="xv-summary-line"
          >
            {summaryLine(view)}
          </p>
        )}
      </div>
    </div>
  );
}
