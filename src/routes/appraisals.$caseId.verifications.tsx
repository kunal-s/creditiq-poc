import { createFileRoute } from "@tanstack/react-router";
import { TabSection } from "@/components/case/TabSection";
import { LapVerificationsSection } from "@/components/lap/LapVerifications";
import { CaseScreen } from "@/components/shell/CaseScreen";
import { t } from "@/config/terminology";
import { LAP_PRODUCT } from "@/domain/lap";
import { stepKicker } from "@/domain/steps";

// A loan against property appraisal's verifications (FRD L-15): the legal and technical verification
// of each property and risk containment (RCU) for the appraisal, each tracked until its report is
// reviewed. A step of loan against property alone (config/app.yaml `products` `tabs`): the case
// layout shows another product's appraisal that the step is not used for it.

export const Route = createFileRoute("/appraisals/$caseId/verifications")({
  head: () => ({
    meta: [{ title: `${t("caseTab.verifications")} — ${t("tenant.product.name")}` }],
  }),
  component: VerificationsTab,
});

function VerificationsTab() {
  const { caseId } = Route.useParams();
  return (
    <CaseScreen caseId={caseId}>
      {(c) => (
        <div className="pb-10">
          <TabSection
            id="verifications"
            kicker={stepKicker(c.id, "verifications")}
            title={t("lap.verifications.title")}
            purpose={t("lap.verifications.purpose")}
          >
            <LapVerificationsSection caseId={c.id} enabled={c.product === LAP_PRODUCT} />
          </TabSection>
        </div>
      )}
    </CaseScreen>
  );
}
