// A person can mark a file as one of the loan against property document types that are not
// published yet (TC-L14; GET /api/lap/document-types): sale deed, salary slip and the rest the
// checklist names. Offered on a loan against property case only; a business banking case offers
// what it always did.
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useCase } from "@/domain/cases";
import { LAP_PRODUCT } from "@/domain/lap";

/** The types a file of this case may be marked as beyond the published ones: the loan against
 * property types for a loan against property case, none for any other (and none while the case
 * loads, or when no case is given). */
export function useLapAssignableTypes(caseId: string | undefined) {
  const found = useCase(caseId);
  const lap = found.data?.product === LAP_PRODUCT;
  const query = useQuery({
    queryKey: ["lap", "document-types"],
    queryFn: api.lapDocumentTypes,
    enabled: lap,
    staleTime: Infinity,
  });
  return lap ? (query.data ?? []) : [];
}
