// Where the verifications of a loan against property appraisal stand, on its Overview (FRD L-15.6): how many
// are reviewed, how many carry an outcome that needs review, and the way to the Verifications step. It says
// nothing when the engine cannot give them (the step itself shows why).
//
// Test ids: lap-verification-status (data-flagged), lap-verification-progress, lap-verification-flagged.
import { Link } from "@tanstack/react-router";
import { Chip, Panel } from "@/components/common/Panel";
import { t } from "@/config/terminology";
import { useLapVerifications } from "@/domain/lapVerifications";

export function LapVerificationStatus({ caseId }: { caseId: string }) {
  const query = useLapVerifications(caseId);
  const needed = (query.data?.tasks ?? []).filter((task) => task.needed);
  if (needed.length === 0) return null;
  const done = needed.filter((task) => task.status === "reviewed").length;
  const flagged = needed.filter((task) => task.flagged).length;
  return (
    <div data-testid="lap-verification-status" data-flagged={flagged}>
      <Panel title={t("lap.verifications.overview.title")}>
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-3">
          <p className="flex flex-wrap items-center gap-2 text-[13px]">
            <span className="tabular font-medium" data-testid="lap-verification-progress">
              {t("lap.verifications.overview.line", { done, total: needed.length })}
            </span>
            {flagged > 0 && (
              <span data-testid="lap-verification-flagged">
                <Chip tone="critical">
                  {flagged === 1
                    ? t("lap.verifications.overview.flaggedOne")
                    : t("lap.verifications.overview.flagged", { n: flagged })}
                </Chip>
              </span>
            )}
          </p>
          <Link
            to="/appraisals/$caseId/verifications"
            params={{ caseId }}
            className="text-[12.5px] font-medium text-primary hover:underline"
          >
            {t("lap.verifications.overview.open")}
          </Link>
        </div>
      </Panel>
    </div>
  );
}
