import { Plus, X } from "lucide-react";
import type { CompareSpec, Limit, SourceSpec, VerificationCatalogue } from "@/api/types";
import { Details } from "@/components/common/Details";
import { t } from "@/config/terminology";
import {
  about,
  choices,
  compareLimit,
  deriveLabel,
  docName,
  emptySource,
  filterChoices,
  limitIsSimilarity,
  limitWords,
  optionLabel,
  parsePath,
  pathDoc,
  readOptions,
  rowChoices,
  samePath,
  sourceKind,
} from "@/domain/verificationFields";
import { LimitEditor } from "./LimitEditor";
import { Row, Select, SmallButton, TextInput, Toggle } from "./controls";

// The sources of a single-value rule: what each reads (a document's field, a table column, a
// statement line, or a value computed from the appraisal), how it counts and how its documents
// combine, with the rarer settings behind "More". Test ids: xv-source-row, xv-source-doc,
// xv-source-reads, xv-source-combine, xv-source-limit, xv-source-add, xv-source-remove.

const COMPUTED = "__computed__";

/** One comparison of the rule a source's gap is held in, with the years it covers (null: all). */
export type RuleCompare = { scope: string | null; compare: CompareSpec };
const NONE = "";

export function SourcesEditor({
  cat,
  sources,
  onChange,
  readOnly,
  withEachLine,
  ruleCompares,
}: {
  cat: VerificationCatalogue;
  sources: SourceSpec[];
  onChange: (sources: SourceSpec[]) => void;
  readOnly: boolean;
  /** Whether the rule is checked once per statement line, so a source may read each chosen line. */
  withEachLine: boolean;
  /** The rule's comparisons, for the limit a source keeps or overrides. */
  ruleCompares: RuleCompare[];
}) {
  const set = (i: number, next: SourceSpec) =>
    onChange(sources.map((s, j) => (j === i ? next : s)));
  return (
    <div className="space-y-2">
      {sources.map((s, i) => (
        <SourceRow
          key={i}
          n={i + 1}
          cat={cat}
          source={s}
          onChange={(next) => set(i, next)}
          onRemove={() => onChange(sources.filter((_, j) => j !== i))}
          readOnly={readOnly}
          withEachLine={withEachLine}
          ruleCompares={ruleCompares}
        />
      ))}
      {!readOnly && (
        <SmallButton
          tone="primary"
          onClick={() => onChange([...sources, emptySource()])}
          testId="xv-source-add"
        >
          <Plus className="h-3.5 w-3.5" />
          {t("admin.settings.fields.sources.add")}
        </SmallButton>
      )}
    </div>
  );
}

function SourceRow({
  n,
  cat,
  source: s,
  onChange,
  onRemove,
  readOnly,
  withEachLine,
  ruleCompares,
}: {
  n: number;
  cat: VerificationCatalogue;
  source: SourceSpec;
  onChange: (s: SourceSpec) => void;
  onRemove: () => void;
  readOnly: boolean;
  withEachLine: boolean;
  ruleCompares: RuleCompare[];
}) {
  const o = cat.options;
  const computed = !s.from && !!s.derive;
  const docId = computed ? COMPUTED : (pathDoc(s.from) ?? NONE);
  const doc = cat.document_types.find((d) => d.id === docId);
  const groups = readOptions(doc, cat, withEachLine);
  const current = s.from
    ? (groups.flatMap((g) => g.options).find((x) => samePath(x.value, s.from!))?.value ?? s.from)
    : NONE;
  const path = s.from ? parsePath(s.from) : null;
  const isColumn = path?.type === "column";
  const isLine = path?.type === "line";
  const derive = cat.derives.find((d) => d.name === s.derive);
  const kind = sourceKind(cat, s);
  const update = (patch: Partial<SourceSpec>) => onChange({ ...s, ...patch });
  const label = (key: string) => `${t("admin.settings.fields.sources.n", { n })} · ${key}`;
  const docOptions = [
    ...cat.document_types.map((d) => ({ value: d.id, label: d.name })),
    {
      value: COMPUTED,
      label: t("admin.settings.fields.sources.computed"),
      help: t("admin.settings.fields.optionHelp.computed"),
    },
  ];
  const computedOptions = cat.derives
    .filter((d) => d.kind === "case_facts" && !d.member_key && (d.available || d.name === s.derive))
    .map((d) => ({ value: d.name, label: deriveLabel(cat, d.name) }));
  const transforms = cat.derives
    .filter((d) => d.kind === "transform" && (d.available || d.name === s.derive))
    .map((d) => ({ value: d.name, label: deriveLabel(cat, d.name) }));
  const roles = choices("roles", o.roles);
  const grains = choices("grains", o.grains);
  const combines = choices("combines", o.combines);
  const differ = choices("documents_differ", o.documents_differ);
  const onlyOptions = [
    {
      value: NONE,
      label: t("admin.settings.fields.sources.allRows"),
      help: t("admin.settings.fields.optionHelp.allRows"),
    },
    ...filterChoices(cat),
  ];
  const rowOptions = [
    { value: NONE, label: t("admin.settings.fields.sources.noRows") },
    ...rowChoices(cat),
  ];
  const offsets = [
    {
      value: "0",
      label: t("admin.settings.fields.sources.thisYear"),
      help: t("admin.settings.fields.optionHelp.thisYear"),
    },
    {
      value: "-1",
      label: t("admin.settings.fields.sources.previousYear"),
      help: t("admin.settings.fields.optionHelp.previousYear"),
    },
  ];

  return (
    <div
      className="space-y-2 rounded border border-border bg-surface px-3 py-2.5"
      data-testid="xv-source-row"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-[12px] font-semibold text-foreground">
          {t("admin.settings.fields.sources.n", { n })}
          {kind && (
            <span className="ml-2 font-normal text-muted-foreground">
              {optionLabel("value_kinds", kind)}
            </span>
          )}
        </span>
        {!readOnly && (
          <SmallButton
            onClick={onRemove}
            label={t("admin.settings.fields.sources.remove", { n })}
            testId="xv-source-remove"
          >
            <X className="h-3.5 w-3.5" />
          </SmallButton>
        )}
      </div>
      <Row
        label={t("admin.settings.fields.sources.document")}
        about={about("document")}
        choices={docOptions.filter((d) => d.value === COMPUTED)}
        current={docId}
      >
        <Select
          label={label(t("admin.settings.fields.sources.document"))}
          value={docId}
          options={docOptions}
          placeholder={t("admin.settings.fields.sources.choose")}
          readOnly={readOnly}
          onChange={(v) => {
            if (v === COMPUTED) {
              update({ from: null, derive: computedOptions[0]?.value ?? null });
              return;
            }
            // A document chosen reads its first field until another is picked.
            const next = cat.document_types.find((d) => d.id === v);
            const first = readOptions(next, cat, withEachLine)[0]?.options[0]?.value ?? null;
            update({ from: first, derive: null, only: null, rows: null, column: null });
          }}
          testId="xv-source-doc"
        />
      </Row>
      <Row label={t("admin.settings.fields.sources.reads")} about={about("reads")}>
        {computed ? (
          <Select
            label={label(t("admin.settings.fields.sources.reads"))}
            value={s.derive ?? NONE}
            options={computedOptions}
            readOnly={readOnly}
            onChange={(v) => update({ derive: v || null })}
            testId="xv-source-reads"
          />
        ) : (
          <Select
            label={label(t("admin.settings.fields.sources.reads"))}
            value={current}
            groups={groups}
            placeholder={t("admin.settings.fields.sources.choose")}
            readOnly={readOnly}
            onChange={(v) => v && update({ from: v })}
            testId="xv-source-reads"
          />
        )}
      </Row>
      <Row
        label={t("admin.settings.fields.sources.role")}
        about={about("role")}
        choices={roles}
        current={s.role}
      >
        <Select
          label={label(t("admin.settings.fields.sources.role"))}
          value={s.role}
          options={roles}
          readOnly={readOnly}
          onChange={(v) => update({ role: v as SourceSpec["role"] })}
        />
      </Row>
      <Row
        label={t("admin.settings.fields.sources.grain")}
        about={about("grain")}
        choices={grains}
        current={s.grain}
      >
        <Select
          label={label(t("admin.settings.fields.sources.grain"))}
          value={s.grain}
          options={grains}
          readOnly={readOnly}
          onChange={(v) => update({ grain: v as SourceSpec["grain"] })}
        />
      </Row>
      <Row
        label={t("admin.settings.fields.sources.combine")}
        about={about("combine")}
        choices={combines}
        current={s.combine}
      >
        <Select
          label={label(t("admin.settings.fields.sources.combine"))}
          value={s.combine}
          options={combines}
          readOnly={readOnly}
          onChange={(v) => update({ combine: v as SourceSpec["combine"] })}
          testId="xv-source-combine"
        />
      </Row>
      <div className="grid gap-2 @min-[40rem]/sheet:grid-cols-2">
        <Row label={t("admin.settings.fields.sources.runs")} about={about("sourceRuns")}>
          <Toggle
            label={label(t("admin.settings.fields.sources.runs"))}
            checked={s.enabled}
            on={t("admin.settings.rules.enabled")}
            off={t("admin.settings.rules.disabled")}
            readOnly={readOnly}
            onChange={(v) => update({ enabled: v })}
          />
        </Row>
        <Row label={t("admin.settings.fields.sources.optional")} about={about("optional")}>
          <Toggle
            label={label(t("admin.settings.fields.sources.optional"))}
            checked={s.optional}
            on={t("admin.settings.value.flagYes")}
            off={t("admin.settings.value.flagNo")}
            readOnly={readOnly}
            onChange={(v) => update({ optional: v })}
          />
        </Row>
      </div>
      <Details title={t("admin.settings.fields.sources.more")} variant="inline">
        <div className="space-y-2 pt-1">
          <Row
            label={t("admin.settings.fields.sources.label")}
            about={about("label")}
            hint={readOnly ? undefined : t("admin.settings.fields.sources.labelHelp")}
          >
            <TextInput
              label={label(t("admin.settings.fields.sources.label"))}
              value={s.label ?? ""}
              readOnly={readOnly}
              placeholder={doc?.name ?? ""}
              onChange={(v) => update({ label: v || null })}
            />
          </Row>
          {!computed && transforms.length > 0 && (
            <Row label={t("admin.settings.fields.sources.transform")} about={about("transform")}>
              <Select
                label={label(t("admin.settings.fields.sources.transform"))}
                value={s.derive ?? NONE}
                options={[
                  { value: NONE, label: t("admin.settings.fields.basics.none") },
                  ...transforms,
                ]}
                readOnly={readOnly}
                onChange={(v) => update({ derive: v || null })}
              />
            </Row>
          )}
          <SourceLimit
            cat={cat}
            source={s}
            n={n}
            ruleCompares={ruleCompares}
            readOnly={readOnly}
            onChange={(held) => update(held)}
          />
          <Row
            label={t("admin.settings.fields.sources.differ")}
            about={about("differ")}
            choices={differ}
            current={s.documents_differ}
          >
            <Select
              label={label(t("admin.settings.fields.sources.differ"))}
              value={s.documents_differ}
              options={differ}
              readOnly={readOnly}
              onChange={(v) => update({ documents_differ: v as SourceSpec["documents_differ"] })}
            />
          </Row>
          {derive && derive.coverage.length > 0 && (
            <Row
              label={t("admin.settings.fields.sources.coverage")}
              about={about("coverage")}
              choices={choices("coverage", derive.coverage)}
              current={s.coverage ?? derive.coverage[0]!}
            >
              <Select
                label={label(t("admin.settings.fields.sources.coverage"))}
                value={s.coverage ?? derive.coverage[0]!}
                options={choices("coverage", derive.coverage)}
                readOnly={readOnly}
                onChange={(v) => update({ coverage: v as NonNullable<SourceSpec["coverage"]> })}
              />
            </Row>
          )}
          {isColumn && (
            <>
              <Row
                label={t("admin.settings.fields.sources.only")}
                about={about("only")}
                choices={onlyOptions}
                current={s.only ?? NONE}
              >
                <Select
                  label={label(t("admin.settings.fields.sources.only"))}
                  value={s.only ?? NONE}
                  options={onlyOptions}
                  readOnly={readOnly}
                  onChange={(v) => update({ only: v || null })}
                />
              </Row>
              <Row
                label={t("admin.settings.fields.sources.rows")}
                about={about("rows")}
                choices={rowOptions}
                current={s.rows ?? NONE}
              >
                <Select
                  label={label(t("admin.settings.fields.sources.rows"))}
                  value={s.rows ?? NONE}
                  options={rowOptions}
                  readOnly={readOnly}
                  onChange={(v) => update({ rows: v || null })}
                />
              </Row>
            </>
          )}
          {isLine && (
            <Row
              label={t("admin.settings.fields.sources.column")}
              about={about("column")}
              hint={readOnly ? undefined : t("admin.settings.fields.sources.columnHelp")}
            >
              <TextInput
                label={label(t("admin.settings.fields.sources.column"))}
                value={s.column ?? ""}
                readOnly={readOnly}
                placeholder={t("admin.settings.fields.sources.columnDefault")}
                onChange={(v) => update({ column: v || null })}
              />
            </Row>
          )}
          {s.grain === "year" && (
            <Row
              label={t("admin.settings.fields.sources.offset")}
              about={about("offset")}
              choices={offsets}
              current={String(s.period_offset)}
            >
              <Select
                label={label(t("admin.settings.fields.sources.offset"))}
                value={String(s.period_offset)}
                options={offsets}
                readOnly={readOnly}
                onChange={(v) => update({ period_offset: Number(v) })}
              />
            </Row>
          )}
        </div>
      </Details>
    </div>
  );
}

/** A source's own limit. It counts only on the source's gap against the source the rule measures
 * against, so it is offered only there; otherwise the screen says why it is not used. "The rule's
 * limit" names the limit it keeps, per window when the windows' limits differ. Test ids:
 * xv-source-limit (the choice), xv-source-limit-unused (why it does not apply). */
function SourceLimit({
  cat,
  source: s,
  n,
  ruleCompares,
  readOnly,
  onChange,
}: {
  cat: VerificationCatalogue;
  source: SourceSpec;
  n: number;
  ruleCompares: RuleCompare[];
  readOnly: boolean;
  onChange: (held: { tolerance: string | null; limit: Limit | null }) => void;
}) {
  const docType = s.from ? pathDoc(s.from) : cat.derives.find((d) => d.name === s.derive)?.doc_type;
  const measured = ruleCompares.filter((r) => r.compare.method === "amount" && r.compare.base);
  const legs = measured.filter((r) => r.compare.base !== s.label && r.compare.base !== docType);
  const question = t("admin.settings.fields.sources.tolerance");
  const base = measured[0]?.compare.base;
  const unused =
    legs.length === 0 ? (
      <p className="pt-1 text-[12px] text-muted-foreground" data-testid="xv-source-limit-unused">
        {base
          ? t("admin.settings.fields.sources.ownLimitUnused.base", { base: docName(cat, base) })
          : t("admin.settings.fields.sources.ownLimitUnused.eachOther")}
      </p>
    ) : null;
  // Not measured against the base: nothing to set, unless a limit of its own is left from before, to
  // be put back to the rule's.
  if (unused && (readOnly || (!s.tolerance && !s.limit))) {
    return (
      <Row label={question} about={about("tolerance")}>
        {unused}
      </Row>
    );
  }
  const notSet = t("admin.settings.fields.limit.notSet");
  const each = legs.map((r) => ({
    scope: r.scope,
    words: limitWords(compareLimit(cat, r.compare)) ?? notSet,
    base: docName(cat, r.compare.base),
  }));
  const distinct = [...new Set(each.map((e) => e.words))];
  const words =
    distinct.length <= 1
      ? (distinct[0] ?? notSet)
      : each
          .map((e) =>
            e.scope
              ? t("admin.settings.fields.limit.inScope", { limit: e.words, scope: e.scope })
              : e.words,
          )
          .join("; ");
  return (
    <div className="space-y-1">
      <LimitEditor
        cat={cat}
        method="amount"
        value={s}
        onChange={onChange}
        readOnly={readOnly}
        forSource
        inherited={{
          label: t("admin.settings.fields.limit.rules", { limit: words }),
          help: t("admin.settings.fields.optionHelp.rulesLimit", {
            limit: words,
            base: each[0]?.base ?? "",
          }),
        }}
        label={t("admin.settings.fields.sources.n", { n })}
        testId="xv-source-limit"
      />
      {unused}
    </div>
  );
}

/** Methods that hold values to a limit; exact, nil and none take none. */
const measured = (method: CompareSpec["method"]) =>
  method !== "exact" && method !== "nil" && method !== "none";

/** A comparison with another method: a limit that no longer suits it (a similarity for amounts, a
 * gap for names, any limit where nothing is measured) is dropped, as are a base outside amounts and
 * adverse patterns outside nil. */
function withMethod(compare: CompareSpec, method: CompareSpec["method"]): CompareSpec {
  const sameKind = limitIsSimilarity(method) === limitIsSimilarity(compare.method);
  const keep = measured(method) && sameKind && measured(compare.method);
  return {
    ...compare,
    method,
    tolerance: keep ? (compare.tolerance ?? null) : null,
    limit: keep ? (compare.limit ?? null) : null,
    base: method === "amount" ? (compare.base ?? null) : null,
    adverse: method === "nil" ? (compare.adverse ?? []) : [],
  };
}

/** How the rule's values are compared: the method (only those that suit the values read), the
 * limit, and the source a difference is measured against. Test id: xv-compare-<testId>. */
export function CompareEditor({
  cat,
  compare,
  onChange,
  kinds,
  bases,
  readOnly,
  testId,
}: {
  cat: VerificationCatalogue;
  compare: CompareSpec;
  onChange: (c: CompareSpec) => void;
  kinds: (string | null)[];
  /** The document types a difference may be measured against: the compared sources'. */
  bases: { value: string; label: string }[];
  readOnly: boolean;
  testId: string;
}) {
  const o = cat.options;
  const methods = o.methods.filter(
    (m) =>
      m === compare.method ||
      kinds
        .filter((k): k is string => k !== null)
        .every((k) => (o.method_kinds[m] ?? []).includes(k)),
  );
  const prefix = (key: string) => `${t("admin.settings.fields.compare.title")} · ${key}`;
  const methodOptions = choices("methods", methods);
  const baseOptions = [
    {
      value: NONE,
      label: t("admin.settings.fields.compare.eachOther"),
      help: t("admin.settings.fields.optionHelp.eachOther"),
    },
    ...bases.map((b) => ({
      ...b,
      help: t("admin.settings.fields.optionHelp.base", { source: b.label }),
    })),
  ];
  return (
    <div className="space-y-2" data-testid={`xv-compare-${testId}`}>
      <Row
        label={t("admin.settings.fields.compare.method")}
        about={about("method")}
        choices={methodOptions}
        current={compare.method}
      >
        <Select
          label={prefix(t("admin.settings.fields.compare.method"))}
          value={compare.method}
          options={methodOptions}
          readOnly={readOnly}
          onChange={(v) => onChange(withMethod(compare, v as CompareSpec["method"]))}
          testId={`xv-compare-${testId}-method`}
        />
      </Row>
      {measured(compare.method) && (
        <LimitEditor
          cat={cat}
          method={compare.method}
          value={compare}
          onChange={(held) => onChange({ ...compare, ...held })}
          readOnly={readOnly}
          label={t("admin.settings.fields.compare.title")}
          testId={`xv-compare-${testId}-limit`}
        />
      )}
      {compare.method === "amount" && (
        <Row
          label={t("admin.settings.fields.compare.base")}
          about={about("base")}
          choices={baseOptions}
          current={compare.base ?? NONE}
        >
          <Select
            label={prefix(t("admin.settings.fields.compare.base"))}
            testId={`xv-compare-${testId}-base`}
            value={compare.base ?? NONE}
            options={baseOptions}
            readOnly={readOnly}
            onChange={(v) => onChange({ ...compare, base: v || null })}
          />
        </Row>
      )}
    </div>
  );
}
