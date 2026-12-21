// Test ids: lap-case-block, lap-loan (data-case-type), lap-change-case-type, lap-applicant
// (data-key), lap-applicant-name, lap-applicant-role, lap-applicant-profile, lap-applicant-pan,
// lap-applicant-other-income, lap-change-applicant, lap-remove-applicant, lap-add-applicant,
// lap-property (data-key), lap-property-address, lap-property-type, lap-property-occupancy,
// lap-property-value, lap-property-owners, lap-property-other-owners, lap-change-property.
import { Pencil, Plus, X } from "lucide-react";
import { useState, type ReactNode } from "react";
import type { LapApplicant, LapCaseDetail, LapForm, LapProperty } from "@/api/types";
import { Panel } from "@/components/common/Panel";
import { QueryView } from "@/components/common/States";
import { t } from "@/config/terminology";
import { formatInr } from "@/domain/cases";
import { MAIN_ROLE, useLapCase, useLapForm, type FormValue } from "@/domain/lap";
import { maskPan, rowName, type ChangeTarget } from "@/domain/lapEdit";
import { useCan } from "@/domain/session";
import { LapChangeDialog } from "./LapChangeDialog";

const FIELD_GRID = "grid gap-x-4 gap-y-2 @min-[28rem]/row:grid-cols-2 @min-[44rem]/row:grid-cols-3";
const button =
  "inline-flex h-8 items-center gap-1.5 rounded border border-border bg-surface px-2.5 text-[12px] font-medium text-foreground hover:bg-muted";

/** The label of an option id in one of the form's lists; the id itself when the list has changed. */
function labelOf(form: LapForm, list: string, id: FormValue | undefined): string | null {
  if (typeof id !== "string" || id === "") return null;
  return form.options[list]?.find((o) => o.id === id)?.label ?? id;
}

function labelsOf(form: LapForm, list: string, ids: FormValue | undefined): string | null {
  if (!Array.isArray(ids) || ids.length === 0) return null;
  return ids.map((id) => labelOf(form, list, id) ?? id).join(", ");
}

function Fact({ label, testId, children }: { label: string; testId: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="field-label">{label}</dt>
      <dd className="mt-0.5 break-words text-[12.5px] text-foreground" data-testid={testId}>
        {children ?? t("lap.case.none")}
      </dd>
    </div>
  );
}

function RowHeader({ title, actions }: { title: string; actions?: ReactNode }) {
  return (
    <div className="flex min-h-9 items-center justify-between gap-2 border-b border-border/70 bg-surface-muted/60 px-3 py-1">
      <p className="min-w-0 text-[12.5px] font-semibold text-foreground">{title}</p>
      {actions && <div className="flex shrink-0 items-center gap-1.5">{actions}</div>}
    </div>
  );
}

function ApplicantCard({
  a,
  form,
  can,
  open,
}: {
  a: LapApplicant;
  form: LapForm;
  can: boolean;
  open: (target: ChangeTarget) => void;
}) {
  const main = a.role === MAIN_ROLE;
  const pan =
    typeof a.values["pan"] === "string" && a.values["pan"] ? maskPan(a.values["pan"]) : null;
  const row = a.name;
  return (
    <li
      className="@container/row rounded border border-border"
      data-testid="lap-applicant"
      data-key={a.key}
    >
      <RowHeader
        title={a.name}
        actions={
          can && (
            <>
              <button
                type="button"
                className={button}
                data-testid="lap-change-applicant"
                aria-label={t("lap.edit.changeRow", { row })}
                onClick={() => open({ kind: "applicant", row: a })}
              >
                <Pencil className="size-3.5" aria-hidden />
                {t("lap.edit.change")}
              </button>
              {!main && (
                <button
                  type="button"
                  className={button}
                  data-testid="lap-remove-applicant"
                  aria-label={t("lap.edit.removeRow", { row })}
                  onClick={() => open({ kind: "remove", row: a })}
                >
                  <X className="size-3.5" aria-hidden />
                  {t("lap.remove")}
                </button>
              )}
            </>
          )
        }
      />
      <dl className={`${FIELD_GRID} px-3 py-2.5`}>
        <Fact label={t("lap.field.role")} testId="lap-applicant-role">
          {a.role_label}
        </Fact>
        <Fact label={t("lap.case.profile")} testId="lap-applicant-profile">
          {a.profile_label}
        </Fact>
        <Fact label={t("lap.case.pan")} testId="lap-applicant-pan">
          {pan && <span className="tabular">{pan}</span>}
        </Fact>
        <Fact label={t("lap.case.otherIncome")} testId="lap-applicant-other-income">
          {labelsOf(form, "other_income", a.values["other_income"])}
        </Fact>
      </dl>
    </li>
  );
}

function PropertyCard({
  p,
  lap,
  form,
  can,
  open,
}: {
  p: LapProperty;
  lap: LapCaseDetail;
  form: LapForm;
  can: boolean;
  open: (target: ChangeTarget) => void;
}) {
  const v = p.values;
  const text = (x: FormValue | undefined) => (typeof x === "string" && x ? x : null);
  const place = [text(v["city"]), text(v["pin"])].filter(Boolean).join(" ");
  const owners = Array.isArray(v["owners"])
    ? v["owners"].map((k) => lap.applicants.find((a) => a.key === k)?.name ?? k).join(", ")
    : null;
  const others =
    Array.isArray(v["other_owners"]) && v["other_owners"].length > 0 ? v["other_owners"] : null;
  const title = rowName({ kind: "property", row: p });
  return (
    <li
      className="@container/row rounded border border-border"
      data-testid="lap-property"
      data-key={p.key}
    >
      <RowHeader
        title={title}
        actions={
          can && (
            <button
              type="button"
              className={button}
              data-testid="lap-change-property"
              aria-label={t("lap.edit.changeRow", { row: title })}
              onClick={() => open({ kind: "property", row: p })}
            >
              <Pencil className="size-3.5" aria-hidden />
              {t("lap.edit.change")}
            </button>
          )
        }
      />
      <dl className={`${FIELD_GRID} px-3 py-2.5`}>
        <Fact label={t("lap.case.address")} testId="lap-property-address">
          {place || null}
        </Fact>
        <Fact label={t("lap.case.type")} testId="lap-property-type">
          {labelOf(form, "property_types", v["property_type"])}
        </Fact>
        <Fact label={t("lap.case.occupancy")} testId="lap-property-occupancy">
          {labelOf(form, "occupancies", v["occupancy"])}
        </Fact>
        <Fact label={t("lap.case.value")} testId="lap-property-value">
          {typeof v["declared_value_inr"] === "number" ? formatInr(v["declared_value_inr"]) : null}
        </Fact>
        <Fact label={t("lap.case.owners")} testId="lap-property-owners">
          {owners}
        </Fact>
        {others && (
          <Fact label={t("lap.case.otherOwners")} testId="lap-property-other-owners">
            {others.join(", ")}
          </Fact>
        )}
      </dl>
    </li>
  );
}

/** A loan against property case on its Overview: the loan and its kind, each applicant (role,
 * profile, PAN with its middle hidden, other income) and each property (address, type, occupancy,
 * declared value, owners), from the case's own form. A person who may change the case changes a row
 * from here, adds a co-applicant or guarantor, takes one off, or changes the case type; each change
 * asks for a reason and is recorded. */
export function LapCaseBlock({ caseId }: { caseId: string }) {
  const lap = useLapCase(caseId);
  const form = useLapForm();
  const can = useCan("case.create");
  const [target, setTarget] = useState<ChangeTarget | null>(null);
  return (
    <div className="space-y-4" data-testid="lap-case-block">
      <QueryView query={lap}>
        {(detail) => (
          <QueryView query={form}>
            {(f) => (
              <>
                <Panel
                  title={t("lap.case.loanTitle")}
                  subtitle={t("lap.case.loanHelp")}
                  testId="lap-loan"
                  action={
                    can && (
                      <button
                        type="button"
                        className={button}
                        data-testid="lap-change-case-type"
                        onClick={() => setTarget({ kind: "loan" })}
                      >
                        <Pencil className="size-3.5" aria-hidden />
                        {t("lap.edit.changeCaseType")}
                      </button>
                    )
                  }
                >
                  <dl className="px-4 py-3">
                    <Fact label={t("lap.case.caseType")} testId="lap-case-type">
                      {labelOf(f, "case_types", detail.loan["case_type"])}
                    </Fact>
                  </dl>
                </Panel>
                <Panel
                  title={t("lap.case.applicantsTitle")}
                  subtitle={t("lap.case.applicantsHelp")}
                  testId="lap-applicants"
                  action={
                    can &&
                    detail.applicants.length <
                      (f.sections.find((s) => s.id === "applicants")?.max_rows ?? 0) && (
                      <button
                        type="button"
                        className={button}
                        data-testid="lap-add-applicant"
                        onClick={() => setTarget({ kind: "add" })}
                      >
                        <Plus className="size-3.5" aria-hidden />
                        {t("lap.edit.addApplicant")}
                      </button>
                    )
                  }
                >
                  <ol className="space-y-3 px-4 py-3">
                    {detail.applicants.map((a) => (
                      <ApplicantCard key={a.key} a={a} form={f} can={can} open={setTarget} />
                    ))}
                  </ol>
                </Panel>
                <Panel
                  title={t("lap.case.propertiesTitle")}
                  subtitle={t("lap.case.propertiesHelp")}
                  testId="lap-properties"
                >
                  <ol className="space-y-3 px-4 py-3">
                    {detail.properties.map((p) => (
                      <PropertyCard
                        key={p.key}
                        p={p}
                        lap={detail}
                        form={f}
                        can={can}
                        open={setTarget}
                      />
                    ))}
                  </ol>
                </Panel>
                {target && (
                  <LapChangeDialog
                    caseId={caseId}
                    lap={detail}
                    form={f}
                    target={target}
                    onClose={() => setTarget(null)}
                  />
                )}
              </>
            )}
          </QueryView>
        )}
      </QueryView>
    </div>
  );
}
