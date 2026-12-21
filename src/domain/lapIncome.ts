// Loan against property: each applicant's income by program (FRD L-20). The engine works out every
// program whose documents are on file, proposes the one with the highest documented income, and keeps
// the analyst's choice of program and of each other-income line, with who, when and why, in its
// decision log; the screen reads the assessment, sends a choice with its reason, and shows what came back.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type {
  LapApplicantIncome,
  LapIncomeAssessment,
  LapIncomeChoice,
  LapIncomeProgram,
} from "@/api/types";

/** The shortest and longest reason the engine accepts (engine/contracts/lap_income.py). */
export const REASON_MIN_CHARS = 3;
export const REASON_MAX_CHARS = 500;
/** The choice that sets an applicant's income aside. */
export const NOT_CONSIDERED = "not_considered";

const incomeKey = (caseId: string) => ["cases", caseId, "lap-income"];

/** The case's income assessment. Only a loan against property case has one (`enabled` is false on
 * any other, so nothing is asked of the engine). */
export function useLapIncome(caseId: string, enabled = true) {
  return useQuery({
    queryKey: incomeKey(caseId),
    queryFn: () => api.lapIncome(caseId),
    enabled,
    retry: false,
  });
}

/** Send a choice for one applicant. What comes back is the whole assessment as it now stands; the
 * appraisal's record (its trail) is read again. */
export function useChooseLapIncome(caseId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ applicant, choice }: { applicant: string; choice: LapIncomeChoice }) =>
      api.chooseLapIncome(caseId, applicant, choice),
    onSuccess: (view) => {
      client.setQueryData(incomeKey(caseId), view);
      void client.invalidateQueries({ queryKey: ["case", caseId, "trail"] });
    },
  });
}

/** The program applied to an applicant, when it is one of their programs. */
export function appliedProgram(applicant: LapApplicantIncome): LapIncomeProgram | undefined {
  return applicant.programs.find((p) => p.id === applicant.applied);
}

/** Whether a program can be applied: only one the engine could work out. */
export function canApply(program: LapIncomeProgram): boolean {
  return program.status === "computed";
}

/** Whether a reason is long enough to send. */
export function reasonGiven(reason: string): boolean {
  return reason.trim().length >= REASON_MIN_CHARS;
}

/** Whether the assessment has anything an applicant could choose between. */
export function hasApplicants(view: LapIncomeAssessment): boolean {
  return view.applicants.length > 0;
}
