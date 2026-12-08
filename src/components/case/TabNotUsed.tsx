import { Link } from "@tanstack/react-router";
import { Panel } from "@/components/common/Panel";
import { t } from "@/config/terminology";

// What a step the case's product does not use shows when its address is opened: one line on why,
// and the way back to the Overview. No content of the other product is read or shown.
//
// Test ids: tab-not-used (data-step), tab-not-used-open.

export function TabNotUsed({
  caseId,
  step,
  lapOnly = false,
}: {
  caseId: string;
  step: string;
  /** A loan against property step opened on an appraisal of another product. */
  lapOnly?: boolean;
}) {
  return (
    <div className="px-4 py-5 sm:px-6" data-testid="tab-not-used" data-step={step}>
      <Panel title={t("lap.tabNotUsed.title")}>
        <div className="space-y-3 px-4 py-4">
          <p className="text-[13px] text-muted-foreground">
            {t(lapOnly ? "lap.tabNotUsed.bodyLapOnly" : "lap.tabNotUsed.body", {
              step: t(`caseTab.${step}`),
            })}
          </p>
          <Link
            to="/appraisals/$caseId"
            params={{ caseId }}
            className="inline-flex h-9 items-center rounded bg-primary px-3.5 text-[13px] font-medium text-primary-foreground hover:bg-primary/90"
            data-testid="tab-not-used-open"
          >
            {t("lap.tabNotUsed.open")}
          </Link>
        </div>
      </Panel>
    </div>
  );
}
