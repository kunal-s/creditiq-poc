// Test ids: indicative-eligibility, eligibility-label, eligibility-requested, eligibility-eligible,
// eligibility-binding, eligibility-gap, eligibility-limit (data-id, data-binding),
// eligibility-missing, eligibility-incomplete, eligibility-below-minimum, eligibility-basis.
import type { EligibilityLimit, IndicativeEligibility as Eligibility } from "@/api/types";
import { Chip, Panel } from "@/components/common/Panel";
import { ErrorState, LoadingBlock } from "@/components/common/States";
import { t } from "@/config/terminology";
import { formatInr } from "@/domain/cases";
import { useIndicativeEligibility, workingOf } from "@/domain/lapEligibility";
import { cn } from "@/lib/utils";

/** What the values declared on the form allow (L-05): the amount asked for, the indicative
 * eligible amount, the limit that sets it and each limit with how it was worked out. It is
 * labelled as indicative everywhere it shows, it never reads as an approval or a decline, and it
 * is not part of the CAM. A limit that cannot be worked out says what to declare. */
export function IndicativeEligibility({ caseId }: { caseId: string }) {
  const query = useIndicativeEligibility(caseId);
  return (
    <Panel
      title={t("lap.eligibility.title")}
      action={
        <span data-testid="eligibility-label">
          <Chip tone="info">{t("lap.eligibility.label")}</Chip>
        </span>
      }
      testId="indicative-eligibility"
    >
      {query.isPending && <LoadingBlock rows={3} />}
      {query.isError && <ErrorState error={query.error} compact />}
      {query.data && <Body e={query.data} />}
    </Panel>
  );
}

function Body({ e }: { e: Eligibility }) {
  const requestedBinds = e.binding === "requested";
  const limit = e.limits.find((l) => l.id === e.binding);
  const missing = e.limits.filter((l) => (l.missing ?? []).length > 0);
  return (
    <div className="space-y-3 px-4 py-3">
      <dl className="grid gap-x-6 gap-y-2 @min-[30rem]/main:grid-cols-2">
        <Figure id="requested" label={t("lap.eligibility.requested")} value={e.requested_inr} />
        <Figure id="eligible" label={t("lap.eligibility.eligible")} value={e.eligible_inr} />
      </dl>
      <p className="text-[12.5px] text-foreground" data-testid="eligibility-binding">
        {requestedBinds || !limit
          ? t("lap.eligibility.bindingRequested")
          : t("lap.eligibility.binding", {
              limit: t(`lap.eligibility.limit.${limit.id}`),
              amount: formatInr(e.eligible_inr),
            })}
      </p>
      {(e.shortfall_inr > 0 || e.headroom_inr > 0) && (
        <p className="text-[12px] text-muted-foreground" data-testid="eligibility-gap">
          {e.shortfall_inr > 0
            ? t("lap.eligibility.shortfall", { amount: formatInr(e.shortfall_inr) })
            : t("lap.eligibility.headroom", { amount: formatInr(e.headroom_inr) })}
        </p>
      )}
      {e.below_product_minimum && (
        <p className="text-[12px] text-flag-foreground" data-testid="eligibility-below-minimum">
          {t("lap.eligibility.belowMinimum", { min: formatInr(minimumOf(e)) })}
        </p>
      )}
      <div>
        <p className="field-label">{t("lap.eligibility.limits")}</p>
        <ul className="mt-1 divide-y divide-border rounded border border-border">
          {e.limits.map((l) => (
            <Row key={l.id} limit={l} binding={l.id === e.binding && !requestedBinds} />
          ))}
        </ul>
      </div>
      {!e.complete && (
        <div className="space-y-1" data-testid="eligibility-incomplete">
          <p className="text-[12px] text-muted-foreground">{t("lap.eligibility.incomplete")}</p>
          <ul
            className="list-disc pl-4 text-[12px] text-muted-foreground"
            data-testid="eligibility-missing"
          >
            {[...new Set(missing.flatMap((l) => l.missing ?? []))].map((m) => (
              <li key={m}>{t(`lap.eligibility.missing.${m}`)}</li>
            ))}
          </ul>
        </div>
      )}
      <p className="text-[11.5px] text-muted-foreground" data-testid="eligibility-basis">
        {t("lap.eligibility.basis", {
          roi: e.roi_pct,
          months: e.tenor_months,
          emi: formatInr(e.emi_per_lakh_inr),
        })}
      </p>
    </div>
  );
}

/** The product's minimum, from the product limit's working. */
function minimumOf(e: Eligibility): number {
  return Number(e.limits.find((l) => l.id === "product")?.detail?.["min_inr"] ?? 0);
}

function Figure({ id, label, value }: { id: string; label: string; value: number }) {
  return (
    <div className="min-w-0">
      <dt className="field-label">{label}</dt>
      <dd
        className="tabular text-[15px] font-semibold text-foreground"
        data-testid={`eligibility-${id}`}
      >
        {formatInr(value)}
      </dd>
    </div>
  );
}

function Row({ limit, binding }: { limit: EligibilityLimit; binding: boolean }) {
  const worked = limit.limit_inr !== null && limit.limit_inr !== undefined;
  return (
    <li
      data-testid="eligibility-limit"
      data-id={limit.id}
      data-binding={binding || undefined}
      className={cn(
        "flex flex-wrap items-start justify-between gap-x-4 gap-y-0.5 px-3 py-2 text-[12.5px]",
        binding && "bg-primary/5",
      )}
    >
      <div className="min-w-0">
        <p className="flex flex-wrap items-center gap-1.5 font-medium text-foreground">
          {t(`lap.eligibility.limit.${limit.id}`)}
          {binding && <Chip tone="primary">{t("lap.eligibility.lowest")}</Chip>}
        </p>
        <p className="break-words text-[11.5px] text-muted-foreground">
          {worked ? workingOf(limit) : t("lap.eligibility.notWorked")}
        </p>
      </div>
      <p className="tabular shrink-0 text-foreground">
        {worked ? formatInr(limit.limit_inr as number) : "–"}
      </p>
    </li>
  );
}
