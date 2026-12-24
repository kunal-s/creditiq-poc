import { useState } from "react";
import type { FieldDraft, FieldTrial, TrialCombined } from "@/api/types";
import { Chip, type Tone } from "@/components/common/Panel";
import { ErrorState } from "@/components/common/States";
import { t, tOr } from "@/config/terminology";
import { useCases } from "@/domain/cases";
import { useCan } from "@/domain/session";
import { useTryField } from "@/domain/verificationFields";
import { Select } from "./controls";

// A draft rule tried on one appraisal as it stands: the values each source read, what was compared
// for each period, and the result it would give. The engine records nothing.
// Test ids: xv-try, xv-try-case, xv-try-run, xv-try-result, xv-try-value, xv-try-finding.

const TONE: Record<string, Tone> = {
  pass: "positive",
  fail: "critical",
  incomplete: "flag",
  cannot_evaluate: "flag",
  not_applicable: "muted",
};

function text(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "number") return value.toLocaleString("en-IN");
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

export function TryOnCase({ draft, blocked }: { draft: FieldDraft; blocked: boolean }) {
  const canRead = useCan("data.read");
  if (!canRead) {
    return (
      <p className="text-[12px] text-muted-foreground">{t("admin.settings.fields.try.noAccess")}</p>
    );
  }
  return <Trial draft={draft} blocked={blocked} />;
}

function Trial({ draft, blocked }: { draft: FieldDraft; blocked: boolean }) {
  const cases = useCases();
  const trial = useTryField();
  const [caseId, setCaseId] = useState("");
  const options = (cases.data ?? []).map((c) => ({
    value: c.id,
    label: `${c.borrower} · ${c.id}`,
  }));
  return (
    <div className="space-y-3" data-testid="xv-try">
      <p className="text-[12px] text-muted-foreground">{t("admin.settings.fields.try.help")}</p>
      <div className="flex flex-wrap items-center gap-2">
        <Select
          label={t("admin.settings.fields.try.case")}
          value={caseId}
          options={options}
          placeholder={t("admin.settings.fields.try.choose")}
          onChange={setCaseId}
          className="max-w-sm"
          testId="xv-try-case"
        />
        <button
          type="button"
          disabled={!caseId || blocked || trial.isPending}
          onClick={() => trial.mutate({ ...draft, case_id: caseId })}
          className="h-7 rounded bg-primary px-3 text-[12.5px] font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40"
          data-testid="xv-try-run"
        >
          {trial.isPending
            ? t("admin.settings.fields.try.running")
            : t("admin.settings.fields.try.run")}
        </button>
      </div>
      {blocked && (
        <p className="text-[12px] text-muted-foreground">
          {t("admin.settings.fields.try.fixFirst")}
        </p>
      )}
      {trial.isError && (
        <ErrorState
          error={trial.error}
          compact
          onRetry={() => trial.mutate({ ...draft, case_id: caseId })}
        />
      )}
      {trial.data && <TrialResult trial={trial.data} />}
    </div>
  );
}

/** Rows that say the same thing (one source, period and value, read per document) as one row,
 * their documents added up. */
function merged(rows: TrialCombined[]): TrialCombined[] {
  const out: TrialCombined[] = [];
  for (const r of rows) {
    const same = out.find(
      (o) =>
        o.source === r.source &&
        o.period === r.period &&
        JSON.stringify(o.value) === JSON.stringify(r.value) &&
        !o.documents_differ.length &&
        !r.documents_differ.length,
    );
    if (same) same.documents += r.documents;
    else out.push({ ...r });
  }
  return out;
}

const CELL = "px-2 py-1 align-top";
const HEAD =
  "px-2 py-1 text-left text-[10.5px] font-medium uppercase tracking-[0.06em] text-muted-foreground";

function TrialResult({ trial }: { trial: FieldTrial }) {
  if (trial.problems.length) {
    return (
      <ul className="list-disc pl-5 text-[12px] text-flag-foreground" data-testid="xv-try-result">
        {trial.problems.map((p) => (
          <li key={p}>{p}</li>
        ))}
      </ul>
    );
  }
  const read = (trial.steps ?? []).flatMap((s) => s.collected);
  return (
    <div className="space-y-3" data-testid="xv-try-result">
      <section className="space-y-1.5">
        <h4 className="field-label">{t("admin.settings.fields.try.result")}</h4>
        {(trial.findings ?? []).map((f, i) => (
          <div
            key={i}
            className="rounded border border-border px-3 py-2"
            data-testid="xv-try-finding"
          >
            <div className="flex flex-wrap items-center gap-2">
              <Chip tone={TONE[f.outcome] ?? "muted"}>
                {tOr(`admin.settings.fields.try.outcome.${f.outcome}`, f.outcome)}
              </Chip>
              <span className="text-[12.5px] font-medium">{f.title}</span>
              {f.scope && <span className="text-[12px] text-muted-foreground">{f.scope}</span>}
            </div>
            <p className="mt-1 text-[12.5px] text-foreground">{f.explanation}</p>
            {f.sides.length > 0 && (
              <ul className="mt-1 space-y-0.5 text-[12px]">
                {f.sides.map((s, j) => (
                  <li
                    key={j}
                    className={s.differs ? "text-critical-text" : "text-muted-foreground"}
                  >
                    {s.source}: <span className="tabular">{text(s.value)}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
      </section>
      {(trial.steps ?? []).map((step, i) => (
        <section key={i} className="space-y-1.5">
          <h4 className="field-label">
            {t("admin.settings.fields.try.compared")}
            {step.line ? ` · ${step.line}` : ""}
          </h4>
          <div className="overflow-x-auto rounded border border-border">
            <table className="w-full text-[12px]">
              <thead className="border-b border-border">
                <tr>
                  <th className={HEAD}>{t("admin.settings.fields.try.source")}</th>
                  <th className={HEAD}>{t("admin.settings.fields.try.period")}</th>
                  <th className={`${HEAD} text-right`}>{t("admin.settings.fields.try.value")}</th>
                  <th className={`${HEAD} text-right`}>
                    {t("admin.settings.fields.try.documents")}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {merged(step.combined).map((c, j) => (
                  <tr key={j}>
                    <td className={CELL}>
                      {c.source}
                      {c.documents_differ.length > 0 && (
                        <p className="text-[11.5px] text-flag-foreground">
                          {t("admin.settings.fields.try.differ", {
                            values: c.documents_differ
                              .map((d) => `${d.document_name ?? d.document}: ${text(d.value)}`)
                              .join("; "),
                          })}
                        </p>
                      )}
                    </td>
                    <td className={CELL}>{c.period ?? ""}</td>
                    <td className={`${CELL} text-right tabular`}>{text(c.value)}</td>
                    <td className={`${CELL} text-right tabular`}>{c.documents}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ))}
      <section className="space-y-1.5">
        <h4 className="field-label">{t("admin.settings.fields.try.read")}</h4>
        {read.length === 0 ? (
          <p className="text-[12px] text-muted-foreground">
            {t("admin.settings.fields.try.nothing")}
          </p>
        ) : (
          <div className="max-h-64 overflow-auto rounded border border-border">
            <table className="w-full text-[12px]">
              <thead className="border-b border-border">
                <tr>
                  <th className={HEAD}>{t("admin.settings.fields.try.source")}</th>
                  <th className={HEAD}>{t("admin.settings.fields.try.document")}</th>
                  <th className={HEAD}>{t("admin.settings.fields.try.period")}</th>
                  <th className={`${HEAD} text-right`}>{t("admin.settings.fields.try.value")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {read.map((v, j) => (
                  <tr key={j} data-testid="xv-try-value">
                    <td className={CELL}>{v.source}</td>
                    <td className={CELL}>
                      {v.document_name ?? ""}
                      {v.awaiting_review && (
                        <span className="ml-1 text-[11px] text-flag-foreground">
                          {t("admin.settings.fields.try.awaiting")}
                        </span>
                      )}
                      {v.corrected && (
                        <span className="ml-1 text-[11px] text-muted-foreground">
                          {t("admin.settings.fields.try.corrected")}
                        </span>
                      )}
                    </td>
                    <td className={CELL}>{v.period ?? ""}</td>
                    <td className={`${CELL} text-right tabular`}>{text(v.value)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
