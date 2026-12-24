import { useMemo, useState, type ReactNode } from "react";
import type {
  CompareSpec,
  CompletedYearsWindow,
  FieldDraft,
  VerificationCatalogue,
  VerificationField,
  YearToDateWindow,
} from "@/api/types";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Details } from "@/components/common/Details";
import { t } from "@/config/terminology";
import {
  about,
  areaLabel,
  choices,
  docName,
  EACH_LINE,
  pathDoc,
  same,
  sourceKind,
  useFieldCheck,
  type RuleDrafts,
} from "@/domain/verificationFields";
import { AttributesEditor, MembersEditor } from "./ListsEditor";
import { CompareEditor, SourcesEditor, type RuleCompare } from "./SourcesEditor";
import { TryOnCase } from "./TryOnCase";
import { MultiCheck, Row, Select, TextInput, Toggle, WholeInput } from "./controls";

// One verification field, whole: what it is, the sources it reads, how it compares them and over
// which years (a single-value rule), or the lists it matches and the details it compares (a list
// rule). The engine checks the draft as it changes; kept changes join the screen's other edits and
// are published with them. Read-only, the same sheet explains the rule.
// Test ids: xv-field-sheet, xv-field-title, xv-field-problems, xv-field-clean, xv-field-keep,
// xv-field-cancel, xv-field-discard.

type DraftField = VerificationField;
type CompletedYears = CompletedYearsWindow;
type YearToDate = YearToDateWindow;

function Section({
  title,
  help,
  children,
  testId,
}: {
  title: string;
  help?: string;
  children: ReactNode;
  testId?: string;
}) {
  return (
    <section className="space-y-2 border-t border-border pt-3" data-testid={testId}>
      <h3 className="text-[12px] font-semibold uppercase tracking-wide text-muted-foreground">
        {title}
      </h3>
      {help && <p className="text-[12px] text-muted-foreground">{help}</p>}
      {children}
    </section>
  );
}

export function FieldSheet({
  cat,
  field,
  published,
  shared,
  readOnly,
  onKeep,
  onDiscard,
  onClose,
}: {
  cat: VerificationCatalogue;
  /** The rule as it stands: the draft kept earlier, the published one, or a new one. */
  field: VerificationField;
  /** Whether the rule is published (a new one can be discarded; a published one only switched off). */
  published: boolean;
  /** Row filters and keys edited but not yet published: checked with the rule. */
  shared: Pick<RuleDrafts, "filters" | "keys">;
  readOnly: boolean;
  onKeep: (field: VerificationField) => void;
  onDiscard: () => void;
  onClose: () => void;
}) {
  const [draft, setDraft] = useState<DraftField>(() => structuredClone(field));
  const changed = !same(draft, field);
  const request: FieldDraft = useMemo(
    () => ({
      field: draft as unknown as FieldDraft["field"],
      filters: shared.filters,
      keys: shared.keys,
    }),
    [draft, shared],
  );
  const check = useFieldCheck(readOnly ? null : request);
  const problems = check.data?.problems ?? [];
  const checking = check.isFetching || (!check.data && !readOnly);
  const update = (patch: Partial<DraftField>) => setDraft((d) => ({ ...d, ...patch }));
  const o = cat.options;
  const kindOptions = choices("kinds", o.kinds);
  const severityOptions = choices("severities", o.severities);
  const catWithShared = useMemo(
    () => ({
      ...cat,
      filters: { ...cat.filters, ...shared.filters },
      keys: { ...cat.keys, ...shared.keys },
    }),
    [cat, shared],
  );

  const sources = draft.sources ?? [];
  const kinds = sources
    .filter((s) => s.enabled && s.role === "judged")
    .map((s) => sourceKind(cat, s));
  const bases = [
    ...new Set(sources.filter((s) => s.role === "judged" && s.from).map((s) => pathDoc(s.from)!)),
  ].map((d) => ({ value: d, label: docName(cat, d) }));
  const windows = draft.windows ?? {};
  const years = windows.completed_years ?? null;
  const ytd = windows.year_to_date ?? null;
  // The comparisons a source's gap is held in: each window's, or the rule's own without years.
  const ruleCompares: RuleCompare[] =
    years || ytd
      ? [
          ...(years
            ? [
                {
                  scope: t("admin.settings.fields.windows.completed"),
                  compare: years.compare ?? { method: "exact" },
                },
              ]
            : []),
          ...(ytd
            ? [
                {
                  scope: t("admin.settings.fields.windows.yearToDate"),
                  compare: ytd.compare ?? { method: "exact" },
                },
              ]
            : []),
        ]
      : [{ scope: null, compare: draft.compare ?? { method: "exact" } }];
  // The rule's own comparison, carried into its years when years are turned on: amounts by default.
  const fieldCompare: CompareSpec =
    draft.compare && draft.compare.method !== "exact" ? draft.compare : { method: "amount" };
  const setWindows = (next: {
    completed_years?: CompletedYears | null;
    year_to_date?: YearToDate | null;
  }) => update({ windows: { ...windows, ...next } });
  const lineOptions = cat.lines
    .filter((l) => l.family !== "itr")
    .map((l) => ({ value: l.id, label: l.label }));
  const usesLines =
    (draft.lines?.length ?? 0) > 0 || sources.some((s) => s.from?.endsWith(`:${EACH_LINE}`));

  const lineCheck = (
    <MultiCheck
      label={t("admin.settings.fields.lines.title")}
      values={draft.lines ?? []}
      options={lineOptions}
      readOnly={readOnly}
      empty={t("admin.settings.fields.lines.none")}
      onChange={(lines) => update({ lines })}
    />
  );

  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent
        className="flex w-full flex-col gap-0 p-0 sm:max-w-3xl"
        data-testid="xv-field-sheet"
        aria-describedby={undefined}
      >
        <SheetHeader className="border-b border-border px-5 py-3 text-left">
          <SheetTitle className="text-[15px]" data-testid="xv-field-title">
            <span className="mr-2 font-mono text-[12px] text-muted-foreground">{draft.id}</span>
            {draft.title || t("admin.settings.fields.sheet.titleNew")}
          </SheetTitle>
          <SheetDescription className="text-[12px]">
            {readOnly
              ? t("admin.settings.fields.sheet.readOnly")
              : t("admin.settings.fields.sheet.description")}
          </SheetDescription>
        </SheetHeader>

        <div className="@container/sheet flex-1 space-y-4 overflow-y-auto px-5 py-4">
          <Section title={t("admin.settings.fields.basics.title")}>
            <Row label={t("admin.settings.fields.basics.name")}>
              <TextInput
                label={t("admin.settings.fields.basics.name")}
                value={draft.title}
                readOnly={readOnly}
                onChange={(title) => update({ title })}
                testId="xv-field-name"
              />
            </Row>
            <Row label={t("admin.settings.fields.basics.area")} about={about("area")}>
              <Select
                label={t("admin.settings.fields.basics.area")}
                value={draft.area}
                options={o.areas.map((a) => ({ value: a, label: areaLabel(a) }))}
                readOnly={readOnly}
                onChange={(v) => update({ area: v as DraftField["area"] })}
                testId="xv-field-area"
              />
            </Row>
            <Row
              label={t("admin.settings.fields.basics.kind")}
              about={about("kind")}
              choices={kindOptions}
              current={draft.kind}
            >
              <Select
                label={t("admin.settings.fields.basics.kind")}
                value={draft.kind}
                options={kindOptions}
                readOnly={readOnly || published}
                onChange={(v) =>
                  update(
                    v === "set"
                      ? {
                          kind: "set",
                          sources: [],
                          members: {
                            match_on: [],
                            lists: [],
                            report: "missing_from_a_list",
                            per_member: false,
                          },
                          attributes: {},
                        }
                      : {
                          kind: "scalar",
                          members: null,
                          attributes: {},
                          sources: [],
                          compare: { method: "exact" },
                        },
                  )
                }
              />
            </Row>
            <Row
              label={t("admin.settings.fields.basics.severity")}
              about={about("severity")}
              choices={severityOptions}
              current={draft.severity}
            >
              <Select
                label={t("admin.settings.fields.basics.severity")}
                value={draft.severity}
                options={severityOptions}
                readOnly={readOnly}
                onChange={(v) => update({ severity: v as DraftField["severity"] })}
              />
            </Row>
            <div className="grid gap-2 @min-[40rem]/sheet:grid-cols-2">
              <Row label={t("admin.settings.fields.basics.blocks")} about={about("blocks")}>
                <Toggle
                  label={t("admin.settings.fields.basics.blocks")}
                  checked={draft.blocking}
                  on={t("admin.settings.value.flagYes")}
                  off={t("admin.settings.value.flagNo")}
                  readOnly={readOnly}
                  onChange={(blocking) => update({ blocking })}
                />
              </Row>
              <Row label={t("admin.settings.fields.basics.runs")} about={about("runs")}>
                <Toggle
                  label={t("admin.settings.fields.basics.runs")}
                  checked={draft.enabled}
                  on={t("admin.settings.rules.enabled")}
                  off={t("admin.settings.rules.disabled")}
                  readOnly={readOnly}
                  onChange={(enabled) => update({ enabled })}
                  testId="xv-field-runs"
                />
              </Row>
            </div>
            {draft.area === "identity" && draft.kind === "scalar" && (
              <Row label={t("admin.settings.fields.basics.caseField")} about={about("caseField")}>
                <Select
                  label={t("admin.settings.fields.basics.caseField")}
                  value={draft.case_field ?? ""}
                  options={[
                    { value: "", label: t("admin.settings.fields.basics.none") },
                    ...choices("case_fields", o.case_fields),
                  ]}
                  readOnly={readOnly}
                  onChange={(v) =>
                    update({
                      case_field: (v || null) as NonNullable<DraftField["case_field"]> | null,
                    })
                  }
                />
              </Row>
            )}
          </Section>

          {draft.kind === "scalar" ? (
            <>
              <Section
                title={t("admin.settings.fields.sources.title")}
                help={t("admin.settings.fields.sources.help")}
                testId="xv-field-sources"
              >
                <SourcesEditor
                  cat={catWithShared}
                  sources={sources}
                  onChange={(next) => update({ sources: next })}
                  readOnly={readOnly}
                  withEachLine={usesLines}
                  ruleCompares={ruleCompares}
                />
              </Section>
              <Section
                title={t("admin.settings.fields.windows.title")}
                help={t("admin.settings.fields.windows.help")}
                testId="xv-field-windows"
              >
                <Row
                  label={t("admin.settings.fields.windows.completed")}
                  about={about("completed")}
                >
                  <Toggle
                    label={t("admin.settings.fields.windows.completed")}
                    checked={years !== null}
                    on={t("admin.settings.value.flagYes")}
                    off={t("admin.settings.value.flagNo")}
                    readOnly={readOnly}
                    onChange={(on) =>
                      // With years, the comparison is the years'; the rule keeps none of its own.
                      update({
                        windows: {
                          ...windows,
                          completed_years: on ? { count: 1, compare: fieldCompare } : null,
                        },
                        compare: { method: "exact" },
                      })
                    }
                  />
                </Row>
                {years && (
                  <div className="space-y-2 border-l-2 border-border pl-3">
                    <Row label={t("admin.settings.fields.windows.count")} about={about("count")}>
                      <WholeInput
                        label={t("admin.settings.fields.windows.count")}
                        value={years.count}
                        min={1}
                        readOnly={readOnly}
                        onChange={(n) =>
                          setWindows({ completed_years: { ...years, count: n ?? 1 } })
                        }
                      />
                    </Row>
                    <CompareEditor
                      cat={cat}
                      compare={years.compare ?? { method: "amount" }}
                      kinds={kinds}
                      bases={bases}
                      readOnly={readOnly}
                      testId="years"
                      onChange={(compare: CompareSpec) =>
                        setWindows({ completed_years: { ...years, compare } })
                      }
                    />
                  </div>
                )}
                <Row
                  label={t("admin.settings.fields.windows.yearToDate")}
                  about={about("yearToDate")}
                >
                  <Toggle
                    label={t("admin.settings.fields.windows.yearToDate")}
                    checked={ytd !== null}
                    on={t("admin.settings.value.flagYes")}
                    off={t("admin.settings.value.flagNo")}
                    readOnly={readOnly}
                    onChange={(on) =>
                      update({
                        windows: {
                          ...windows,
                          year_to_date: on
                            ? {
                                to: o.window_to[0] as YearToDate["to"],
                                compare: years?.compare ?? fieldCompare,
                              }
                            : null,
                        },
                        compare: { method: "exact" },
                      })
                    }
                  />
                </Row>
                {ytd && (
                  <div className="space-y-2 border-l-2 border-border pl-3">
                    <Row label={t("admin.settings.fields.windows.snap")} about={about("snap")}>
                      <Toggle
                        label={t("admin.settings.fields.windows.snap")}
                        checked={!!ytd.snap}
                        on={t("admin.settings.value.flagYes")}
                        off={t("admin.settings.value.flagNo")}
                        readOnly={readOnly}
                        onChange={(on) =>
                          setWindows({
                            year_to_date: {
                              ...ytd,
                              snap: on ? (o.snap[0] as NonNullable<YearToDate["snap"]>) : null,
                            },
                          })
                        }
                      />
                    </Row>
                    <CompareEditor
                      cat={cat}
                      compare={ytd.compare ?? { method: "amount" }}
                      kinds={kinds}
                      bases={bases}
                      readOnly={readOnly}
                      testId="ytd"
                      onChange={(compare: CompareSpec) =>
                        setWindows({ year_to_date: { ...ytd, compare } })
                      }
                    />
                  </div>
                )}
              </Section>
              {!years && !ytd && (
                <Section
                  title={t("admin.settings.fields.compare.title")}
                  help={t("admin.settings.fields.compare.help")}
                  testId="xv-field-compare"
                >
                  <CompareEditor
                    cat={cat}
                    compare={draft.compare ?? { method: "exact" }}
                    kinds={kinds}
                    bases={bases}
                    readOnly={readOnly}
                    testId="field"
                    onChange={(compare) => update({ compare })}
                  />
                </Section>
              )}
              {(usesLines || !readOnly) && (
                <Section
                  title={t("admin.settings.fields.lines.title")}
                  help={t("admin.settings.fields.lines.help")}
                  testId="xv-field-lines"
                >
                  {usesLines ? (
                    lineCheck
                  ) : (
                    <Details title={t("admin.settings.fields.lines.choose")} variant="inline">
                      <div className="pt-1">{lineCheck}</div>
                    </Details>
                  )}
                </Section>
              )}
            </>
          ) : (
            <>
              <Section
                title={t("admin.settings.fields.members.title")}
                help={t("admin.settings.fields.members.help")}
                testId="xv-field-lists"
              >
                <MembersEditor
                  cat={catWithShared}
                  field={draft}
                  readOnly={readOnly}
                  onChange={(members) => update({ members })}
                />
              </Section>
              <Section
                title={t("admin.settings.fields.attributes.title")}
                testId="xv-field-attributes"
              >
                <AttributesEditor
                  cat={cat}
                  attributes={draft.attributes ?? {}}
                  readOnly={readOnly}
                  onChange={(attributes) => update({ attributes })}
                />
              </Section>
            </>
          )}

          {!readOnly && (
            <Section title={t("admin.settings.fields.check.title")} testId="xv-field-check">
              {checking ? (
                <p role="status" className="text-[12px] text-muted-foreground">
                  {t("admin.settings.fields.check.checking")}
                </p>
              ) : problems.length ? (
                <div
                  className="rounded border border-flag/40 bg-flag-soft px-3 py-2"
                  role="alert"
                  data-testid="xv-field-problems"
                >
                  <p className="text-[12px] font-semibold text-flag-foreground">
                    {t("admin.settings.fields.check.problems")}
                  </p>
                  <ul className="mt-1 list-disc space-y-0.5 pl-5 text-[12px] text-foreground">
                    {problems.map((p) => (
                      <li key={p}>{p}</li>
                    ))}
                  </ul>
                </div>
              ) : (
                <p className="text-[12px] text-positive" data-testid="xv-field-clean">
                  {t("admin.settings.fields.check.clean")}
                </p>
              )}
            </Section>
          )}

          {!readOnly && (
            <Section title={t("admin.settings.fields.try.title")}>
              <TryOnCase draft={request} blocked={checking || problems.length > 0} />
            </Section>
          )}
        </div>

        <SheetFooter className="flex-row flex-wrap items-center gap-2 border-t border-border px-5 py-3 sm:justify-between">
          {!readOnly && !published ? (
            <button
              type="button"
              onClick={onDiscard}
              className="h-8 rounded px-2 text-[12.5px] text-muted-foreground hover:bg-muted hover:text-foreground"
              data-testid="xv-field-discard"
            >
              {t("admin.settings.fields.sheet.discard")}
            </button>
          ) : (
            <span className="text-[11.5px] text-muted-foreground">
              {readOnly ? "" : t("admin.settings.fields.sheet.keepHelp")}
            </span>
          )}
          <div className="ml-auto flex gap-2">
            <button
              type="button"
              onClick={onClose}
              className="h-8 rounded border border-border bg-surface px-3 text-[12.5px] font-medium hover:bg-muted"
              data-testid="xv-field-cancel"
            >
              {readOnly
                ? t("admin.settings.fields.sheet.close")
                : t("admin.settings.fields.sheet.cancel")}
            </button>
            {!readOnly && (
              <button
                type="button"
                disabled={checking || problems.length > 0 || (!changed && published)}
                onClick={() => onKeep(draft)}
                className="h-8 rounded bg-primary px-3.5 text-[12.5px] font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40"
                data-testid="xv-field-keep"
              >
                {t("admin.settings.fields.sheet.keep")}
              </button>
            )}
          </div>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}
