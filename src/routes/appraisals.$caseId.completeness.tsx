import { createFileRoute } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";
import { ChecklistPanel } from "@/components/case/ChecklistPanel";
import { ChecksNeed } from "@/components/case/gate/ChecksNeed";
import { ReadinessPanel } from "@/components/case/gate/CreateCasePanel";
import { QueriesPanel } from "@/components/case/QueriesPanel";
import { QueryView } from "@/components/common/States";
import { t } from "@/config/terminology";
import { StepHeader } from "@/components/case/TabSection";
import { stepKicker } from "@/domain/steps";
import { useAnchor } from "@/domain/anchor";
import { useCase } from "@/domain/cases";
import { useChecklist, type Filter } from "@/domain/checklist";
import { LAP_PRODUCT } from "@/domain/lap";
import { useFindings } from "@/domain/findings";
import { useCaseProgress } from "@/domain/progress";
import { useCan } from "@/domain/session";

// Stage 3, document readiness (FRD §5, §6): the required document set, each document with
// where it stands and the action that creates the case, beside the query list the RM sends.
// The counts and the verdict are on the Overview.

export const Route = createFileRoute("/appraisals/$caseId/completeness")({
  head: () => ({
    meta: [{ title: `${t("caseTab.completeness")} — ${t("tenant.product.name")}` }],
  }),
  component: CompletenessTab,
});

function Anchor({
  id,
  className,
  children,
}: {
  id: string;
  className?: string;
  children: ReactNode;
}) {
  const ref = useAnchor<HTMLElement>(id);
  return (
    <section
      ref={ref}
      id={id}
      className={`scroll-mt-4 ${className ?? ""}`}
      data-testid={`section-${id}`}
    >
      {children}
    </section>
  );
}

function CompletenessTab() {
  const [filter, setFilter] = useState<Filter>("all");
  const { caseId } = Route.useParams();
  const checklist = useChecklist(caseId);
  const lap = useCase(caseId).data?.product === LAP_PRODUCT;
  const canReadFindings = useCan("finding.read");
  const findings = useFindings(caseId, canReadFindings);
  const gate = useCaseProgress(caseId).data?.gate ?? null;
  const blockingFindings = canReadFindings
    ? (findings.data ?? []).filter((f) => f.outcome === "fail" && f.blocking).length
    : 0;
  return (
    <>
      <StepHeader
        kicker={stepKicker(caseId, "completeness")}
        title={t("page.completeness.title")}
        purpose={t(lap ? "page.completeness.purposeLap" : "page.completeness.purpose")}
      />
      <div className="space-y-4 px-4 py-5 pb-10 sm:px-6">
        <QueryView
          query={checklist}
          isEmpty={(r) => r.items.length === 0}
          empty={{ title: t("checklist.emptyTitle"), description: t("checklist.emptyDescription") }}
        >
          {(r) => (
            <>
              {/* Where the case stands, once: the verdict, the gate's conditions, the counts and
                  the action that creates the case. */}
              <Anchor id="readiness">
                <ReadinessPanel
                  caseId={caseId}
                  r={r}
                  gate={gate}
                  blockingFindings={blockingFindings}
                  lap={lap}
                />
              </Anchor>
              <ChecksNeed caseId={caseId} />
              <div className="grid items-start gap-4 @min-[65rem]/main:grid-cols-[minmax(0,1fr)_380px]">
                <Anchor id="checklist" className="min-w-0">
                  <ChecklistPanel caseId={caseId} r={r} filter={filter} onFilter={setFilter} />
                </Anchor>
                <Anchor
                  id="queries"
                  className="min-w-0 @min-[65rem]/main:sticky @min-[65rem]/main:top-4"
                >
                  <QueriesPanel caseId={caseId} />
                </Anchor>
              </div>
            </>
          )}
        </QueryView>
      </div>
    </>
  );
}
