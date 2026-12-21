import { createFileRoute, Link } from "@tanstack/react-router";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Eye, Loader2, Users } from "lucide-react";
import { api } from "@/api/client";
import type {
  CaseDetail,
  CrossVerificationView,
  FieldValue,
  LogicalDocument,
  Party,
} from "@/api/types";
import { CaseScreen } from "@/components/shell/CaseScreen";
import { PageHeader } from "@/components/shell/PageHeader";
import { Details } from "@/components/common/Details";
import { Panel } from "@/components/common/Panel";
import { ErrorState, LoadingBlock, QueryView } from "@/components/common/States";
import { SourceChip } from "@/components/common/SourceChip";
import { FieldValueButton } from "@/components/common/FieldValueButton";
import { AverageConfidence } from "@/components/common/ConfidenceChip";
import { FieldStatusChip } from "@/components/documents/chips";
import { FieldRowDecision } from "@/components/review/FieldDecision";
import { useDocViewer } from "@/components/docviewer/DocViewer";
import { t } from "@/config/terminology";
import { useLabels } from "@/domain/cases";
import { useCrossVerification } from "@/domain/crossVerification";
import { useCan } from "@/domain/session";
import { pageRange, useCaseDocuments, useDocumentTypes } from "@/domain/documents";
import { fieldLabel, useFields, useParties } from "@/domain/extraction";

/** Document-type groups whose fields describe the company itself (F-15.6, "Identity"). */
const COMPANY_GROUPS = new Set(["constitution", "registration"]);

/** Identifiers and parties, each with its source (F-10, F-15). */
export function IdentitySection({ c }: { c: CaseDetail }) {
  return (
    <div className="grid gap-4 px-4 py-5 sm:px-6 @min-[65rem]/main:grid-cols-[minmax(0,1fr)_320px]">
      <div className="min-w-0 space-y-4">
        <Identifiers c={c} />
        <Parties caseId={c.id} />
        <IdentityFields caseId={c.id} />
      </div>
      <div className="min-w-0 space-y-4">
        <PartySummary caseId={c.id} />
      </div>
    </div>
  );
}

/** The case identifiers a cross-check can give a value for: the check names the one it compares
 * (its `case_field`, from the configuration). */
const FROM_DOCUMENTS = ["pan", "gstin", "cin", "udyam"] as const;
type DocumentField = (typeof FROM_DOCUMENTS)[number];
const isDocumentField = (key: string): key is DocumentField =>
  (FROM_DOCUMENTS as readonly string[]).includes(key);

/** What the documents say about one identifier, from the latest cross-check: the value every
 * document agrees on and how many document types carry it, or that they disagree. */
function documentsSay(
  board: CrossVerificationView | undefined,
  field: DocumentField,
): { value: string; count: number } | "disagree" | null {
  const item = board?.items.find((i) => i.finding.case_field === field);
  if (!item) return null;
  if (item.finding.outcome === "fail") return "disagree";
  if (item.finding.outcome !== "pass") return null;
  const sides = item.finding.sides ?? [];
  const values = new Set(
    sides
      .map((s) =>
        String(s.value ?? "")
          .trim()
          .toUpperCase(),
      )
      .filter(Boolean),
  );
  if (values.size !== 1) return null;
  // A document type is one source however many of its documents and pages state the value.
  const count = new Set(sides.flatMap((s) => s.sources ?? [])).size;
  return { value: [...values][0]!, count };
}

/** The borrower's identifiers, each with where it came from. One not yet on the case shows the value
 * the documents agree on, which a person who decides can take onto the case (the engine checks it
 * against its own cross-check and logs who took it); where the documents disagree it says so. */
function Identifiers({ c }: { c: CaseDetail }) {
  const labels = useLabels();
  // Only a role that reads the cross-checks can be told what the documents agree on.
  const mayReadChecks = useCan("finding.read");
  const board = useCrossVerification(c.id).data;
  const mayRecord = useCan("review.decide");
  const client = useQueryClient();
  const record = useMutation({
    mutationFn: ({ field, value }: { field: DocumentField; value: string }) =>
      api.recordIdentifier(c.id, field, value),
    onSuccess: (updated) => {
      client.setQueryData(["cases", c.id], updated);
      void client.invalidateQueries({ queryKey: ["cases", c.id] });
    },
  });
  const rows: { key: string; value: string | null }[] = [
    { key: "borrower", value: c.borrower },
    { key: "constitution", value: labels.constitution(c.constitution) },
    { key: "pan", value: c.pan },
    { key: "gstin", value: c.gstin },
    { key: "cin", value: c.cin },
    { key: "udyam", value: c.udyam },
  ];
  return (
    <Panel
      title={t("identity.identifiers")}
      subtitle={t("identity.identifiersHelp")}
      testId="identifiers"
    >
      <dl className="divide-y divide-border">
        {rows.map((row) => {
          const h = c.header[row.key];
          const proposed = h?.proposed;
          const edited = proposed && h?.value && proposed !== h.value;
          const field = isDocumentField(row.key) ? row.key : null;
          const said = !row.value && field && mayReadChecks ? documentsSay(board, field) : null;
          const pending = record.isPending && record.variables?.field === field;
          return (
            <div
              key={row.key}
              className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5"
              data-testid="identifier"
              data-field={row.key}
            >
              <dt className="w-full shrink-0 text-[12px] text-muted-foreground sm:w-44">
                {t(`proposalField.${row.key}`)}
              </dt>
              <dd className="tabular min-w-0 flex-1 break-words text-[13px] text-foreground">
                {row.value ??
                  (said === "disagree" ? (
                    <span className="text-flag-foreground" data-testid="identifier-disagree">
                      {t("identity.documentsDisagree")}
                    </span>
                  ) : said ? (
                    <span data-testid="identifier-from-documents">
                      {said.value}
                      <span className="ml-2 text-[11.5px] text-muted-foreground">
                        {t("identity.documentsAgree", { n: said.count })}
                      </span>
                    </span>
                  ) : (
                    <span className="text-muted-foreground">
                      {field && mayReadChecks && board
                        ? t("identity.notOnDocuments")
                        : t("identity.notOnRecord")}
                    </span>
                  ))}
                {edited && (
                  <span className="ml-2 text-[11px] text-muted-foreground">
                    {t("identity.proposed", { value: proposed })}
                  </span>
                )}
              </dd>
              {said && said !== "disagree" && field && mayRecord ? (
                <button
                  type="button"
                  disabled={record.isPending}
                  onClick={() => record.mutate({ field, value: said.value })}
                  className="inline-flex h-7 items-center gap-1.5 rounded border border-primary/40 bg-surface px-2.5 text-[12px] font-medium text-primary hover:bg-primary/5 disabled:opacity-50"
                  data-testid="identifier-use"
                >
                  {pending && (
                    <Loader2
                      className="size-3.5 animate-spin motion-reduce:animate-none"
                      aria-hidden
                    />
                  )}
                  {t("identity.useValue")}
                </button>
              ) : said === "disagree" ? (
                <Link
                  to="/appraisals/$caseId/cross-verification"
                  params={{ caseId: c.id }}
                  className="text-[12px] font-medium text-primary hover:underline"
                >
                  {t("caseTab.crossVerification")} →
                </Link>
              ) : (
                <SourceChip caseId={c.id} source={h?.source} />
              )}
            </div>
          );
        })}
      </dl>
      {record.isError && (
        <p className="border-t border-border px-4 py-2 text-[12px] text-critical-text" role="alert">
          {t("identity.useFailed")}
        </p>
      )}
    </Panel>
  );
}

function Parties({ caseId }: { caseId: string }) {
  const parties = useParties(caseId);
  const documents = useCaseDocuments(caseId);
  return (
    <Panel
      title={t("identity.parties")}
      subtitle={t("identity.partiesHelp")}
      testId="parties"
      action={
        parties.data && (
          <span className="inline-flex items-center gap-1.5 text-[11.5px] text-muted-foreground">
            <Users className="h-3.5 w-3.5" /> {t("identity.partyCount", { n: parties.data.length })}
          </span>
        )
      }
    >
      <div className={parties.data && parties.data.length > 0 ? "" : "p-4"}>
        <QueryView
          query={parties}
          compact
          loading={<LoadingBlock rows={3} className="border-0 p-0" />}
          isEmpty={(d) => d.length === 0}
          empty={{ title: t("identity.noParties"), description: t("identity.noPartiesHelp") }}
        >
          {(list) => (
            <ul className="divide-y divide-border">
              {list.map((p) => (
                <PartyRow key={p.id} caseId={caseId} party={p} documents={documents.data ?? []} />
              ))}
            </ul>
          )}
        </QueryView>
      </div>
    </Panel>
  );
}

function PartyRow({
  caseId,
  party,
  documents,
}: {
  caseId: string;
  party: Party;
  documents: LogicalDocument[];
}) {
  const viewer = useDocViewer();
  const types = useDocumentTypes();
  const kyc = (party.kyc_document_ids ?? [])
    .map((id) => documents.find((d) => d.id === id))
    .filter((d): d is LogicalDocument => Boolean(d));
  const fields = useFields(caseId).data ?? [];
  const own = fields.filter((f) => kyc.some((d) => d.id === f.document_id));
  return (
    <li className="px-4 py-2.5" data-testid="party">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <span className="min-w-0 break-words text-[13px] font-medium text-foreground">
          {party.name}
        </span>
        <span className="text-[12px] text-muted-foreground">{t(`partyRole.${party.role}`)}</span>
        {party.pan && (
          <span className="tabular text-[12px] text-muted-foreground">
            {t("identifier.pan")} {party.pan}
          </span>
        )}
        {party.din && (
          <span className="tabular text-[12px] text-muted-foreground">
            {t("identifier.din")} {party.din}
          </span>
        )}
        <span className="ml-auto">
          <SourceChip caseId={caseId} source={party.source} />
        </span>
      </div>
      {party.role !== "borrower" && (
        <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11.5px]">
          <span className="text-muted-foreground">{t("identity.kyc")}</span>
          {kyc.length === 0 ? (
            <span className="text-flag-foreground">{t("identity.noKyc")}</span>
          ) : (
            kyc.map((doc) => (
              <button
                key={doc.id}
                type="button"
                onClick={() => viewer.open({ caseId, documentId: doc.id, page: doc.page_from })}
                className="inline-flex items-center gap-1 rounded border border-border bg-surface px-1.5 py-0.5 font-medium text-primary hover:bg-muted"
              >
                <Eye className="h-3 w-3" />
                {doc.classification?.types.map(types.name).join(" + ") ||
                  t("document.unclassified")}{" "}
                · {pageRange(doc)}
              </button>
            ))
          )}
        </div>
      )}
      {own.length > 0 && (
        <div className="mt-1.5">
          <Details title={t("identity.partyDetails", { n: own.length })} testId="party-details">
            <FieldList caseId={caseId} fields={own} />
          </Details>
        </div>
      )}
    </li>
  );
}

function IdentityFields({ caseId }: { caseId: string }) {
  const fields = useFields(caseId);
  const documents = useCaseDocuments(caseId);
  const types = useDocumentTypes();
  // The company's own fields (constitution and registration); each person's KYC fields sit under
  // that person in Parties.
  const identityDoc = (docId: string) => {
    const doc = documents.data?.find((d) => d.id === docId);
    return (doc?.classification?.types ?? []).some((id) => {
      const group = types.byId(id)?.group;
      return group ? COMPANY_GROUPS.has(group) : false;
    });
  };
  return (
    <Panel
      title={t("identity.fields")}
      subtitle={t("identity.fieldsHelp")}
      testId="identity-fields"
      action={
        fields.data && documents.data ? (
          <AverageConfidence fields={fields.data.filter((f) => identityDoc(f.document_id))} />
        ) : undefined
      }
    >
      <div className="px-4 py-3">
        {fields.isError ? (
          <div className="p-4">
            <ErrorState error={fields.error} compact />
          </div>
        ) : !fields.data || !documents.data ? (
          <div className="p-4">
            <LoadingBlock rows={3} className="border-0 p-0" />
          </div>
        ) : (
          <Details
            title={t("identity.companyFieldsShow", {
              n: fields.data.filter((f) => identityDoc(f.document_id)).length,
            })}
            testId="identity-fields-list"
          >
            <FieldList
              caseId={caseId}
              fields={fields.data.filter((f) => identityDoc(f.document_id))}
            />
          </Details>
        )}
      </div>
    </Panel>
  );
}

function FieldList({ caseId, fields }: { caseId: string; fields: FieldValue[] }) {
  if (fields.length === 0) {
    return (
      <p className="px-4 py-6 text-center text-[12.5px] text-muted-foreground">
        {t("identity.noFields")}
      </p>
    );
  }
  return (
    <ul className="divide-y divide-border">
      {fields.map((f) => (
        <li key={f.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5">
          <span className="w-full shrink-0 text-[12px] text-muted-foreground sm:w-44">
            {fieldLabel(f.field)}
          </span>
          <span className="min-w-0 flex-1">
            <FieldValueButton caseId={caseId} field={f} />
          </span>
          <FieldStatusChip status={f.status} />
          <FieldRowDecision field={f} />
        </li>
      ))}
    </ul>
  );
}

function PartySummary({ caseId }: { caseId: string }) {
  const parties = useParties(caseId);
  if (!parties.data) return null;
  const people = parties.data.filter((p) => p.role !== "borrower");
  const withKyc = people.filter((p) => (p.kyc_document_ids ?? []).length > 0).length;
  return (
    <Panel title={t("identity.summary")}>
      <dl className="divide-y divide-border text-[12.5px]">
        <div className="flex justify-between gap-3 px-4 py-2">
          <dt className="text-muted-foreground">{t("identity.parties")}</dt>
          <dd className="tabular">{parties.data.length}</dd>
        </div>
        <div className="flex justify-between gap-3 px-4 py-2">
          <dt className="text-muted-foreground">{t("identity.withKyc")}</dt>
          <dd className="tabular">{withKyc}</dd>
        </div>
        <div className="flex justify-between gap-3 px-4 py-2">
          <dt className="text-muted-foreground">{t("identity.withoutKyc")}</dt>
          <dd className="tabular">{people.length - withKyc}</dd>
        </div>
      </dl>
    </Panel>
  );
}
