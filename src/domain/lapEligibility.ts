// The indicative eligibility of a loan against property case, from the values declared on its form
// (L-05; GET /api/lap/cases/{id}/indicative-eligibility): what each limit allows, the lowest, and
// which one sets it. Worked out by the engine on each request; never stored, never part of the CAM.
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { EligibilityLimit } from "@/api/types";
import { t } from "@/config/terminology";
import { formatInr } from "@/domain/cases";

/** Under the case's own LAP key, so a change to the case's form reads the figures again. */
export function useIndicativeEligibility(caseId: string) {
  return useQuery({
    queryKey: ["cases", caseId, "lap", "eligibility"],
    queryFn: () => api.lapIndicativeEligibility(caseId),
    retry: false,
  });
}

const num = (limit: EligibilityLimit, key: string): number => Number(limit.detail?.[key] ?? 0);

/** How a limit was worked out, in words, from the numbers the engine gives. */
export function workingOf(limit: EligibilityLimit): string {
  switch (limit.id) {
    case "foir":
      return t("lap.eligibility.working.foir", {
        cap: num(limit, "cap_pct"),
        income: formatInr(num(limit, "income_monthly_inr")),
        owed: formatInr(num(limit, "obligations_monthly_inr")),
      });
    case "ltv":
      return limit.detail?.["cap_pct"] !== undefined
        ? t("lap.eligibility.working.ltv", {
            cap: num(limit, "cap_pct"),
            value: formatInr(num(limit, "value_inr")),
          })
        : t("lap.eligibility.working.ltvMixed", {
            value: formatInr(num(limit, "value_inr")),
            n: num(limit, "properties"),
          });
    case "loan_to_income":
      return t("lap.eligibility.working.loan_to_income", {
        multiple: num(limit, "multiple"),
        income: formatInr(num(limit, "annual_income_inr")),
      });
    case "product":
      return t("lap.eligibility.working.product", { max: formatInr(num(limit, "max_inr")) });
    default:
      return t("lap.eligibility.working.requested");
  }
}
