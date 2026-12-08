import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { toast } from "sonner";
import type {
  FieldValue,
  ReviewDecision,
  ReviewDecisionRequest,
  ReviewItem,
  ReviewKind,
} from "@/api/types";
import { t } from "@/config/terminology";
import { useFeature } from "./features";
import { useCan, useSession } from "./session";

export function useReviewQueue(options: { caseId?: string; includeDecided?: boolean } = {}) {
  const session = useSession();
  const allowed = session?.user.permissions.includes("review.read") ?? false;
  // A deployment with the integrity checks switched off (config/app.yaml) lists none of their items.
  const integrityOn = useFeature("integrity_checks");
  return useQuery({
    queryKey: ["review", options.caseId ?? "all", options.includeDecided ? "all" : "open"],
    queryFn: () => api.reviewQueue(options),
    enabled: allowed,
    select: (items: ReviewItem[]) =>
      integrityOn ? items : items.filter((i) => i.kind !== "integrity"),
  });
}

/** The kinds of review item a deployment shows (the integrity checks only when switched on). */
export function useReviewKinds(): ReviewKind[] {
  const integrityOn = useFeature("integrity_checks");
  return integrityOn ? REVIEW_KINDS : REVIEW_KINDS.filter((k) => k !== "integrity");
}

export function useDecideReview() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: ReviewDecisionRequest }) =>
      api.decideReview(id, body),
    onSuccess: (item) => {
      void client.invalidateQueries({ queryKey: ["review"] });
      void client.invalidateQueries({ queryKey: ["cases", item.case_id] });
      void client.invalidateQueries({ queryKey: ["cases"], exact: true });
    },
  });
}

/** The decisions each kind of review item admits, as the engine accepts
 * them (F-17.5, F-09.5, F-07.5, F-10.5). A finding is confirmed as valid or
 * waived with a reason (F-17.4). For a quality exception, "correct" is
 * manual entry. */
export const DECISIONS_BY_KIND: Record<ReviewKind, ReviewDecision[]> = {
  type: ["assign", "waive"],
  // A case document type proposed for a mandatory checklist item: a checker confirms or refuses it.
  mapping: ["confirm", "waive"],
  field: ["confirm", "correct"],
  quality: ["confirm", "correct", "waive"],
  party: ["confirm", "correct"],
  split: ["confirm"],
  manual_entry: ["confirm"],
  finding: ["confirm", "waive"],
  integrity: ["confirm", "waive"],
  // A verification's outcome that needs review: closed when the verification is reviewed on its own step.
  verification: [],
  // Decided row by row on the Banking view of the Financials section, not from the queue.
  transactions: [],
};

/** The decisions this item admits from the review queue. A changed figure (a manual entry with its
 * change) is approved or sent back where it was made, on Extracted data, beside the figure. */
export function decisionsFor(item: ReviewItem): ReviewDecision[] {
  if (item.kind === "manual_entry" && item.edit) return [];
  return DECISIONS_BY_KIND[item.kind];
}

/** What a review item points at: "field:<id>", "document:<id>" or "file:<id>". */
export function reviewTarget(ref: string): { kind: string; id: string } {
  const at = ref.indexOf(":");
  return at < 0 ? { kind: "", id: ref } : { kind: ref.slice(0, at), id: ref.slice(at + 1) };
}

/** A comment of at least this many characters decides a discrepancy, as on the cross-verification
 * board. */
export const FINDING_COMMENT_MIN = 3;

/** The shortest reason the engine accepts for this decision (engine/review.py), spaces aside: 0
 * when none is needed. Correct and waive need a reason (F-17.5); a discrepancy (a cross-check
 * finding) is decided, confirmed as well as waived, escalated or not, with a comment of at least
 * 3 characters (F-19). */
export function reasonMin(item: ReviewItem, decision: ReviewDecision): number {
  if (item.kind === "finding") return FINDING_COMMENT_MIN;
  return decision === "correct" || decision === "waive" ? 1 : 0;
}

export const REVIEW_KINDS: ReviewKind[] = [
  "type",
  "mapping",
  "field",
  "quality",
  "party",
  "split",
  "manual_entry",
  "finding",
  "transactions",
  "integrity",
  "verification",
];

/** The open field review item for this value, if the user may see it. */
export function useFieldItem(field: FieldValue | undefined): ReviewItem | undefined {
  const canReview = useCan("review.read");
  const review = useReviewQueue({ caseId: field?.case_id ?? "" });
  if (!field || !canReview) return undefined;
  return review.data?.find(
    (i) => i.status === "open" && i.kind === "field" && i.ref === `field:${field.id}`,
  );
}

/** Confirm a field review item in one step (F-17.5; no reason needed). */
export function useConfirmField(item: ReviewItem | undefined) {
  const decide = useDecideReview();
  const confirm = () =>
    item &&
    decide.mutate(
      { id: item.id, body: { decision: "confirm", value: null, reason: null } },
      {
        onSuccess: () => toast.success(t("review.recorded")),
        onError: (error) => toast.error(error instanceof Error ? error.message : String(error)),
      },
    );
  return { confirm, pending: decide.isPending };
}
