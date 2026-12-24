import type { Finding } from "@/api/types";
import { t } from "@/config/terminology";
import { formatInr } from "@/domain/cases";
import { EvidenceLinks } from "../EvidenceLinks";

/** What a check found before it could not compare: each value a source did give, with its
 * evidence. Nothing when no source gave one. */
export function StatedValues({ caseId, finding }: { caseId: string; finding: Finding }) {
  const stated = finding.sides.filter(
    (s) => s.value !== null && s.value !== undefined && s.value !== "",
  );
  if (stated.length === 0) return null;
  return (
    <span
      className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[12px]"
      data-testid="xv-stated-values"
    >
      <span className="text-muted-foreground">{t("crossVerification.stated")}</span>
      {stated.map((s, i) => (
        <span key={i} className="inline-flex items-center gap-1.5">
          <span className="tabular font-medium text-foreground">
            {typeof s.value === "number" ? formatInr(s.value) : String(s.value)}
          </span>
          <span className="text-muted-foreground">{s.label}</span>
          <EvidenceLinks caseId={caseId} evidence={s.evidence ?? []} types={1} />
        </span>
      ))}
    </span>
  );
}
