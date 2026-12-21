import { createFileRoute } from "@tanstack/react-router";
import { LapIntake } from "@/components/lap/LapIntake";
import { ProductSwitch } from "@/components/lap/ProductSwitch";
import { PageHeader } from "@/components/shell/PageHeader";
import { t } from "@/config/terminology";

// New appraisal for a loan against property: its own form, not nested under the business
// banking screen (the "new_" segment), which it switches back to.
export const Route = createFileRoute("/appraisals/new_/lap")({
  head: () => ({
    meta: [{ title: `${t("lap.page.title")} — ${t("tenant.product.name")}` }],
  }),
  component: NewLapAppraisal,
});

function NewLapAppraisal() {
  return (
    <div className="pb-10">
      <PageHeader
        eyebrow={t("lap.page.eyebrow")}
        title={t("lap.page.title")}
        purpose={t("lap.page.purpose")}
      />
      <div className="space-y-4 px-4 py-5 sm:px-6">
        <ProductSwitch form="lap" />
        <LapIntake />
      </div>
    </div>
  );
}
