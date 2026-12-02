import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { api } from "@/api/client";
import type {
  CaseCreate,
  ChecklistPreviewRequest,
  ProposalRequest,
  Stage,
  StageKey,
} from "@/api/types";
import { t } from "@/config/terminology";

export function useCases() {
  return useQuery({ queryKey: ["cases"], queryFn: api.listCases });
}

/** The Workbench's page of in-flight cases (F-01.4). Under the "cases" key, so whatever refreshes the case list
 * refreshes it too; the page on screen stays while the next one loads. */
export const WORKBENCH_PAGE = 10;

export type WorkbenchQuery = { offset: number; stage: Stage | ""; mine: boolean; review: boolean };

export function useDashboard(query: WorkbenchQuery) {
  return useQuery({
    queryKey: ["cases", "dashboard", query],
    queryFn: () => api.dashboard({ ...query, limit: WORKBENCH_PAGE }),
    placeholderData: keepPreviousData,
  });
}

/** Ready for credit and blocking items over the cases in progress: one request, shown when it arrives. */
export function useDashboardReadiness(enabled = true) {
  return useQuery({
    queryKey: ["cases", "dashboard-readiness"],
    queryFn: api.dashboardReadiness,
    enabled,
  });
}

export function useCase(id: string | undefined) {
  return useQuery({
    queryKey: ["cases", id],
    queryFn: () => api.getCase(id as string),
    enabled: Boolean(id),
    retry: false,
  });
}

export function useMeta() {
  return useQuery({ queryKey: ["meta"], queryFn: api.meta, staleTime: Infinity });
}

/** F-04: parse a pasted message into a proposed case. Stores nothing. */
/** What the proposed application will need (F-12), refreshed as its values change. */
export function useChecklistPreview(body: ChecklistPreviewRequest | null) {
  return useQuery({
    queryKey: ["checklist-preview", body],
    queryFn: () => api.checklistPreview(body!),
    enabled: body !== null,
    placeholderData: (previous) => previous,
    staleTime: 60_000,
  });
}

export function useProposeCase() {
  return useMutation({ mutationFn: (body: ProposalRequest) => api.proposeCase(body) });
}

/** F-13: create the case, opening cross-verification, the policy checks and the outputs.
 * Everything shown for the case is stale afterwards, so the whole case is refreshed. */
export function useOpenAssessment(caseId: string) {
  const client = useQueryClient();
  return useMutation({
    /** With a reason, the case is created with conditions not met and the reason is recorded (F-04.10). */
    mutationFn: (reason?: string) => api.openAssessment(caseId, reason),
    onSuccess: () =>
      client.invalidateQueries({
        predicate: (q) =>
          q.queryKey[0] === "cases" && (q.queryKey.length === 1 || q.queryKey[1] === caseId),
      }),
  });
}

/** F-04.7: create the case once the RM has confirmed it. */
export function useCreateCase() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: CaseCreate) => api.createCase(body),
    onSuccess: () => client.invalidateQueries({ queryKey: ["cases"] }),
  });
}

/** F-01.5: delete a case and everything it owns (a log record remains). */
export function useDeleteCase() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) => api.deleteCase(id, reason),
    onSuccess: (_data, { id }) => {
      client.removeQueries({ queryKey: ["cases", id] });
      void client.invalidateQueries({ queryKey: ["cases"] });
      void client.invalidateQueries({ queryKey: ["review"] });
    },
  });
}

type OptionList = { id: string; label: string }[] | undefined;

/** A case field's label (T2.1). A case created before the field was recorded has none
 * ("Not recorded"); "unknown" is "Not yet confirmed". */
function recorded(list: OptionList, id: string | null | undefined): string {
  if (!id) return t("term.notRecorded");
  if (id === "unknown") return t("term.notConfirmed");
  return list?.find((o) => o.id === id)?.label ?? id.replace(/_/g, " ");
}

/** Labels for configured ids (constitutions, facilities, channels, case fields) from /api/meta. */
export function useLabels() {
  const { data: meta } = useMeta();
  const find = (list: { id: string; label: string }[] | undefined, id: string) =>
    list?.find((o) => o.id === id)?.label ?? id.replace(/_/g, " ");
  const constitution = useCallback(
    (id: string) => (id === "unknown" ? t("term.notConfirmed") : find(meta?.constitutions, id)),
    [meta],
  );
  const facility = useCallback((id: string) => find(meta?.facilities, id), [meta]);
  const facilities = useCallback((ids: string[]) => ids.map(facility).join(", "), [facility]);
  const channel = useCallback((id: string) => find(meta?.channels, id), [meta]);
  const product = useCallback((id?: string | null) => recorded(meta?.products, id), [meta]);
  const caseType = useCallback((id?: string | null) => recorded(meta?.case_types, id), [meta]);
  const branch = useCallback((id?: string | null) => recorded(meta?.branches, id), [meta]);
  const bankStage = useCallback((id?: string | null) => recorded(meta?.bank_stages, id), [meta]);
  // Product and case type in one line; a case from before case types were recorded shows its
  // product only.
  const caseKind = useCallback(
    (c: { product?: string | null; case_type?: string | null }) =>
      c.case_type ? `${product(c.product)} · ${caseType(c.case_type)}` : product(c.product),
    [product, caseType],
  );
  return {
    constitution,
    facility,
    facilities,
    channel,
    product,
    caseType,
    caseKind,
    branch,
    bankStage,
  };
}

export function stageLabel(stage: Stage): string {
  return t(`stage.${stage.toLowerCase()}`);
}

/** The processing stage a case stage names; none for Intake and Completed. */
export function stageKey(stage: Stage): StageKey | undefined {
  const keys: Partial<Record<Stage, StageKey>> = {
    Documents: "documents",
    Extraction: "extraction",
    Completeness: "completeness",
    CrossVerification: "cross_verification",
    Policy: "policy",
    Outputs: "outputs",
  };
  return keys[stage];
}

/** INR amount in the Indian convention: crore above 1 crore, lakh above 1 lakh.
 * A negative amount (a net loss, negative net worth) keeps its sign. */
export function formatInr(amount: number): string {
  const size = Math.abs(amount);
  if (size >= 1e7) return `INR ${(amount / 1e7).toFixed(2)} cr`;
  if (size >= 1e5) return `INR ${(amount / 1e5).toFixed(2)} lakh`;
  return `INR ${amount.toLocaleString("en-IN")}`;
}

/** A date-time from the engine, shown as a date. */
export function formatDate(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
}
