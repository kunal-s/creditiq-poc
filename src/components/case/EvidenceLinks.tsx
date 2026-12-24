import { Eye } from "lucide-react";
import type { Evidence } from "@/api/types";
import { evidenceRequest, useDocViewer } from "@/components/docviewer/DocViewer";
import { t } from "@/config/terminology";

/** `types`: how many document types the evidence comes from, which the eye counts instead of its
 * pages; the viewer still steps through every page. */
export function EvidenceLinks({
  caseId,
  evidence,
  types,
}: {
  caseId: string;
  evidence: Evidence[];
  types?: number;
}) {
  const viewer = useDocViewer();
  const request = evidenceRequest(caseId, evidence);
  if (!request) return null;
  const pages = request.set?.length ?? 1;
  const count = types ?? pages;
  const label =
    types !== undefined && types > 1
      ? t("facts.openEvidenceTypes", { count: types, pages })
      : pages > 1
        ? t("viewer.openEvidenceSet", { count: pages })
        : t("crossVerification.evidence.openPage", { page: request.page ?? 1 });
  // One eye however many pages: the viewer opens at the first and lists the rest.
  return (
    <button
      type="button"
      onClick={() => viewer.open(request)}
      title={label}
      aria-label={label}
      className="inline-flex items-center gap-1 rounded border border-border p-1 text-primary hover:bg-muted"
      data-testid="finding-evidence"
      data-page={request.page}
      data-count={count}
      data-pages={pages}
    >
      <Eye className="h-3.5 w-3.5" aria-hidden />
      {count > 1 && <span className="tabular text-[10.5px] font-medium leading-none">{count}</span>}
    </button>
  );
}
