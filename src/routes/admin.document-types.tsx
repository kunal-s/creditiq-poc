import { useQuery } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { api } from "@/api/client";
import { Panel } from "@/components/common/Panel";
import { QueryView } from "@/components/common/States";
import { t, tOr } from "@/config/terminology";
import { formatDate, useLabels } from "@/domain/cases";
import { useAllUserDocumentTypes, useDocumentTypes } from "@/domain/documents";

export const Route = createFileRoute("/admin/document-types")({ component: DocumentTypes });

function DocumentTypes() {
  const types = useDocumentTypes();
  return (
    <div className="space-y-4 px-4 py-5 sm:px-6">
      <QueryView query={types}>
        {(d) => {
          const groups = [...new Set(d.types.map((x) => x.group))];
          return groups.map((group) => (
            <Panel
              key={group}
              title={tOr(`admin.documentGroup.${group}`, group)}
              subtitle={t("admin.documents.count", {
                n: d.types.filter((x) => x.group === group).length,
              })}
              testId="admin-document-group"
            >
              <ul className="divide-y divide-border">
                {d.types
                  .filter((x) => x.group === group)
                  .map((x) => (
                    <li key={x.id} className="px-4 py-2.5" data-testid="admin-document-type">
                      <p className="text-[13px] font-medium">{x.name}</p>
                      <p className="text-[12px] text-muted-foreground">{x.description}</p>
                    </li>
                  ))}
              </ul>
            </Panel>
          ));
        }}
      </QueryView>
      <UserTypes />
      <Proposals />
    </div>
  );
}

/** A type's fields as one line, or the note that they are proposed from each document. */
function fieldsLine(fields: { name: string }[] | undefined, none: string): string {
  return (fields ?? []).length > 0
    ? t("caseType.admin.fields", {
        list: (fields ?? []).map((f) => f.name.replace(/_/g, " ")).join(", "),
      })
    : none;
}

/** Document types saved from appraisals for every appraisal of one product (F-09.11), grouped by
 * product: offered on the Files page and assigned by a person, never used to classify. Read-only:
 * a type is saved when it is made on an appraisal, not here, and names no person. */
function UserTypes() {
  const saved = useAllUserDocumentTypes();
  const labels = useLabels();
  return (
    <Panel
      title={t("userTypes.title")}
      subtitle={t("userTypes.subtitle")}
      testId="admin-user-types"
    >
      <QueryView query={saved}>
        {(list) =>
          list.length === 0 ? (
            <p
              className="px-4 py-3 text-[12.5px] text-muted-foreground"
              data-testid="admin-user-types-empty"
            >
              {t("userTypes.empty")}
            </p>
          ) : (
            [...new Set(list.map((u) => u.product))].map((product) => {
              const types = list.filter((u) => u.product === product);
              return (
                <section
                  key={product}
                  className="border-b border-border last:border-b-0"
                  data-testid="admin-user-type-product"
                  data-product={product}
                >
                  <h3 className="field-label flex flex-wrap items-baseline justify-between gap-2 border-b border-border bg-surface-muted px-4 py-1.5">
                    <span>{labels.product(product)}</span>
                    <span className="tabular">
                      {t("admin.documents.count", { n: types.length })}
                    </span>
                  </h3>
                  <ul className="divide-y divide-border">
                    {types.map((u) => (
                      <li
                        key={u.id}
                        className="px-4 py-2.5"
                        data-testid="admin-user-type"
                        data-product={u.product}
                      >
                        <p className="text-[13px] font-medium">{u.name}</p>
                        {u.description && (
                          <p className="text-[12px] text-muted-foreground">{u.description}</p>
                        )}
                        <p className="text-[12px] text-muted-foreground">
                          {fieldsLine(u.fields, t("userTypes.fieldsNone"))}
                        </p>
                        {u.made_from_file && (
                          <p
                            className="break-words text-[12px] text-muted-foreground"
                            data-testid="admin-user-type-file"
                          >
                            {t("userTypes.madeFrom", { file: u.made_from_file })}
                          </p>
                        )}
                        <p className="tabular text-[11.5px] text-muted-foreground">
                          {t("userTypes.savedOn", { date: formatDate(u.saved_at) })}
                        </p>
                      </li>
                    ))}
                  </ul>
                </section>
              );
            })
          )
        }
      </QueryView>
    </Panel>
  );
}

/** Types people made on appraisals when no published type fitted (F-09.10), most used first:
 * candidates for the closed list. Counts only, as the Administrator does not open appraisals. */
function Proposals() {
  const proposals = useQuery({
    queryKey: ["admin", "case-document-types"],
    queryFn: api.caseDocumentTypeProposals,
  });
  return (
    <Panel
      title={t("caseType.admin.title")}
      subtitle={t("caseType.admin.subtitle")}
      testId="admin-case-type-proposals"
    >
      <QueryView query={proposals}>
        {(list) =>
          list.length === 0 ? (
            <p className="px-4 py-3 text-[12.5px] text-muted-foreground">
              {t("caseType.admin.empty")}
            </p>
          ) : (
            <ul className="divide-y divide-border">
              {list.map((p) => (
                <li key={p.name} className="px-4 py-2.5" data-testid="admin-case-type">
                  <p className="text-[13px] font-medium">{p.name}</p>
                  {p.description && (
                    <p className="text-[12px] text-muted-foreground">{p.description}</p>
                  )}
                  <p className="text-[12px] text-muted-foreground">
                    {fieldsLine(p.fields, t("caseType.admin.fieldsNone"))}
                  </p>
                  <p className="tabular text-[11.5px] text-muted-foreground">
                    {t("caseType.admin.usage", { cases: p.cases, documents: p.documents })} ·{" "}
                    {t("caseType.admin.lastMade", { date: formatDate(p.last_made) })}
                  </p>
                </li>
              ))}
            </ul>
          )
        }
      </QueryView>
    </Panel>
  );
}
