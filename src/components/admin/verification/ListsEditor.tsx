import { Plus, X } from "lucide-react";
import { useState } from "react";
import type {
  AttributeSpec,
  MemberListSpec,
  MembersSpec,
  VerificationCatalogue,
  VerificationField,
} from "@/api/types";
import { t } from "@/config/terminology";
import { fieldLabel } from "@/domain/extraction";
import {
  about,
  choices,
  deriveLabel,
  emptyList,
  filterChoices,
  keyLabel,
  keyText,
  pathDoc,
  readOptions,
  sourceKind,
  sourceText,
} from "@/domain/verificationFields";
import { CompareEditor } from "./SourcesEditor";
import { MultiCheck, Row, Select, SmallButton, TextInput, Toggle } from "./controls";

// A list check (directors, accounts, loans): the lists that name members, how a member is matched
// across them and what is reported; then each detail compared for every member (DIN, PAN, name).
// Test ids: xv-list-row, xv-list-add, xv-attribute-row, xv-attribute-add.

const COMPUTED = "__computed__";
const NONE = "";

/** A list's or a detail's source picker: a document and what it is read for, or a computed list. */
function PathPicker({
  cat,
  from,
  derive,
  onChange,
  readOnly,
  label,
  members,
}: {
  cat: VerificationCatalogue;
  from: string | null | undefined;
  derive: string | null | undefined;
  onChange: (next: { from: string | null; derive: string | null }) => void;
  readOnly: boolean;
  label: string;
  /** For a list: the computed values that give members (recurring instalments). */
  members?: boolean;
}) {
  const computedOptions = cat.derives
    .filter((d) => d.kind === "case_facts" && (members ? !!d.member_key : !d.member_key))
    .filter((d) => d.available || d.name === derive)
    .map((d) => ({ value: d.name, label: deriveLabel(cat, d.name) }));
  const computed = !from && !!derive;
  const docId = computed ? COMPUTED : (pathDoc(from) ?? NONE);
  const doc = cat.document_types.find((d) => d.id === docId);
  const groups = readOptions(doc, cat, false);
  if (readOnly) {
    return <span className="text-[12.5px]">{sourceText(cat, { from, derive })}</span>;
  }
  return (
    <div className="flex flex-wrap gap-2">
      <Select
        label={`${label} · ${t("admin.settings.fields.sources.document")}`}
        value={docId}
        options={[
          ...cat.document_types.map((d) => ({ value: d.id, label: d.name })),
          ...(computedOptions.length
            ? [{ value: COMPUTED, label: t("admin.settings.fields.sources.computed") }]
            : []),
        ]}
        placeholder={t("admin.settings.fields.sources.choose")}
        onChange={(v) => {
          if (v === COMPUTED)
            return onChange({ from: null, derive: computedOptions[0]?.value ?? null });
          const next = cat.document_types.find((d) => d.id === v);
          onChange({
            from: readOptions(next, cat, false)[0]?.options[0]?.value ?? null,
            derive: null,
          });
        }}
        className="max-w-[16rem]"
      />
      {computed ? (
        <Select
          label={`${label} · ${t("admin.settings.fields.sources.reads")}`}
          value={derive ?? NONE}
          options={computedOptions}
          onChange={(v) => onChange({ from: null, derive: v || null })}
          className="max-w-[18rem]"
        />
      ) : (
        <Select
          label={`${label} · ${t("admin.settings.fields.sources.reads")}`}
          value={from ?? NONE}
          groups={groups}
          placeholder={t("admin.settings.fields.sources.choose")}
          onChange={(v) => v && onChange({ from: v, derive: null })}
          className="max-w-[18rem]"
        />
      )}
    </div>
  );
}

export function MembersEditor({
  cat,
  field,
  onChange,
  readOnly,
}: {
  cat: VerificationCatalogue;
  field: VerificationField;
  onChange: (members: MembersSpec) => void;
  readOnly: boolean;
}) {
  const m = field.members!;
  const o = cat.options;
  const lists = m.lists;
  const setList = (i: number, patch: Partial<MemberListSpec>) =>
    onChange({ ...m, lists: lists.map((l, j) => (j === i ? { ...l, ...patch } : l)) });
  const keyOptions = [
    ...Object.keys(field.attributes ?? {}).map((k) => ({
      value: k,
      label: fieldLabel(k),
      help: t("admin.settings.fields.optionHelp.matchDetail", { name: fieldLabel(k) }),
    })),
    ...Object.entries(cat.keys).map(([k, key]) => ({
      value: k,
      label: keyLabel(k),
      help: t("admin.settings.fields.optionHelp.matchKey", { parts: keyText(key) }),
    })),
  ];
  const reportOptions = choices("set_reports", o.set_reports);
  const reports = Array.isArray(m.report) ? m.report : [m.report];
  const filters = [
    {
      value: NONE,
      label: t("admin.settings.fields.sources.allRows"),
      help: t("admin.settings.fields.optionHelp.allRows"),
    },
    ...filterChoices(cat),
  ];
  const sides = [
    {
      value: NONE,
      label: t("admin.settings.fields.members.noSide"),
      help: t("admin.settings.fields.optionHelp.noSide"),
    },
    ...choices("list_sides", o.list_sides),
  ];
  return (
    <div className="space-y-3">
      <div className="space-y-2">
        {lists.map((l, i) => {
          const name = t("admin.settings.fields.members.list", { n: i + 1 });
          return (
            <div
              key={i}
              className="space-y-2 rounded border border-border bg-surface px-3 py-2.5"
              data-testid="xv-list-row"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-[12px] font-semibold">{name}</span>
                {!readOnly && (
                  <SmallButton
                    onClick={() => onChange({ ...m, lists: lists.filter((_, j) => j !== i) })}
                    label={t("admin.settings.fields.members.remove", { n: i + 1 })}
                  >
                    <X className="h-3.5 w-3.5" />
                  </SmallButton>
                )}
              </div>
              <Row label={t("admin.settings.fields.members.reads")} about={about("listReads")}>
                <PathPicker
                  cat={cat}
                  from={l.from}
                  derive={l.derive}
                  members
                  label={name}
                  readOnly={readOnly}
                  onChange={(next) => setList(i, next)}
                />
              </Row>
              <Row
                label={t("admin.settings.fields.sources.only")}
                about={about("only")}
                choices={filters}
                current={l.only ?? NONE}
              >
                <Select
                  label={`${name} · ${t("admin.settings.fields.sources.only")}`}
                  value={l.only ?? NONE}
                  options={filters}
                  readOnly={readOnly}
                  onChange={(v) => setList(i, { only: v || null })}
                />
              </Row>
              <Row
                label={t("admin.settings.fields.members.side")}
                about={about("side")}
                choices={sides}
                current={l.side ?? NONE}
              >
                <Select
                  label={`${name} · ${t("admin.settings.fields.members.side")}`}
                  value={l.side ?? NONE}
                  options={sides}
                  readOnly={readOnly}
                  onChange={(v) =>
                    setList(i, {
                      side: (v || null) as NonNullable<MemberListSpec["side"]> | null,
                    })
                  }
                />
              </Row>
              <div className="grid gap-2 @min-[40rem]/sheet:grid-cols-2">
                <Row label={t("admin.settings.fields.members.complete")} about={about("complete")}>
                  <Toggle
                    label={`${name} · ${t("admin.settings.fields.members.complete")}`}
                    checked={l.complete}
                    on={t("admin.settings.value.flagYes")}
                    off={t("admin.settings.value.flagNo")}
                    readOnly={readOnly}
                    onChange={(v) => setList(i, { complete: v })}
                  />
                </Row>
                <Row label={t("admin.settings.fields.sources.runs")} about={about("listRuns")}>
                  <Toggle
                    label={`${name} · ${t("admin.settings.fields.sources.runs")}`}
                    checked={l.enabled}
                    on={t("admin.settings.rules.enabled")}
                    off={t("admin.settings.rules.disabled")}
                    readOnly={readOnly}
                    onChange={(v) => setList(i, { enabled: v })}
                  />
                </Row>
              </div>
            </div>
          );
        })}
        {!readOnly && (
          <SmallButton
            tone="primary"
            onClick={() => onChange({ ...m, lists: [...lists, emptyList()] })}
            testId="xv-list-add"
          >
            <Plus className="h-3.5 w-3.5" />
            {t("admin.settings.fields.members.add")}
          </SmallButton>
        )}
      </div>
      <Row
        label={t("admin.settings.fields.members.matchOn")}
        about={about("matchOn")}
        choices={keyOptions}
        current={m.match_on}
      >
        <MultiCheck
          label={t("admin.settings.fields.members.matchOn")}
          values={m.match_on}
          options={keyOptions}
          readOnly={readOnly}
          empty={t("admin.settings.fields.basics.none")}
          onChange={(v) => onChange({ ...m, match_on: v })}
        />
      </Row>
      <Row
        label={t("admin.settings.fields.members.report")}
        about={about("report")}
        choices={reportOptions}
        current={reports}
      >
        <MultiCheck
          label={t("admin.settings.fields.members.report")}
          values={reports}
          options={reportOptions}
          readOnly={readOnly}
          empty={t("admin.settings.fields.basics.none")}
          onChange={(v) =>
            onChange({ ...m, report: (v.length === 1 ? v[0]! : v) as MembersSpec["report"] })
          }
        />
      </Row>
      <Row label={t("admin.settings.fields.members.perMember")} about={about("perMember")}>
        <Toggle
          label={t("admin.settings.fields.members.perMember")}
          checked={m.per_member}
          on={t("admin.settings.value.flagYes")}
          off={t("admin.settings.value.flagNo")}
          readOnly={readOnly}
          onChange={(v) => onChange({ ...m, per_member: v })}
        />
      </Row>
    </div>
  );
}

/** The paths an attribute reads, whichever way they are written. */
function attributePaths(a: AttributeSpec) {
  return (a.sources ?? []).map((s) =>
    typeof s === "string"
      ? { from: s, derive: null }
      : { from: s.from ?? null, derive: s.derive ?? null },
  );
}

export function AttributesEditor({
  cat,
  attributes,
  onChange,
  readOnly,
}: {
  cat: VerificationCatalogue;
  attributes: Record<string, AttributeSpec>;
  onChange: (attributes: Record<string, AttributeSpec>) => void;
  readOnly: boolean;
}) {
  const [newName, setNewName] = useState("");
  const entries = Object.entries(attributes);
  const set = (name: string, a: AttributeSpec) => onChange({ ...attributes, [name]: a });
  return (
    <div className="space-y-2">
      {entries.map(([name, a]) => {
        const paths = attributePaths(a);
        const setPaths = (next: { from: string | null; derive: string | null }[]) =>
          set(name, {
            ...a,
            sources: next.map((p) =>
              p.derive ? { from: p.from, derive: p.derive } : (p.from ?? ""),
            ),
          });
        return (
          <div
            key={name}
            className="space-y-2 rounded border border-border bg-surface px-3 py-2.5"
            data-testid="xv-attribute-row"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-[12px] font-semibold">{fieldLabel(name)}</span>
              {!readOnly && (
                <SmallButton
                  onClick={() => {
                    const { [name]: _, ...rest } = attributes;
                    onChange(rest);
                  }}
                  label={t("admin.settings.fields.attributes.remove", { name: fieldLabel(name) })}
                >
                  <X className="h-3.5 w-3.5" />
                </SmallButton>
              )}
            </div>
            <Row
              label={t("admin.settings.fields.attributes.sources")}
              about={about("attributeSources")}
            >
              <div className="space-y-1.5">
                {paths.map((p, i) => (
                  <div key={i} className="flex items-start gap-2">
                    <PathPicker
                      cat={cat}
                      from={p.from}
                      derive={p.derive}
                      label={`${fieldLabel(name)} · ${t("admin.settings.fields.sources.n", { n: i + 1 })}`}
                      readOnly={readOnly}
                      onChange={(next) => setPaths(paths.map((x, j) => (j === i ? next : x)))}
                    />
                    {!readOnly && (
                      <SmallButton
                        onClick={() => setPaths(paths.filter((_, j) => j !== i))}
                        label={t("admin.settings.fields.attributes.removeSource", { n: i + 1 })}
                      >
                        <X className="h-3.5 w-3.5" />
                      </SmallButton>
                    )}
                  </div>
                ))}
                {!readOnly && (
                  <SmallButton
                    onClick={() => setPaths([...paths, { from: null, derive: null }])}
                    label={t("admin.settings.fields.attributes.addSource")}
                  >
                    <Plus className="h-3.5 w-3.5" />
                    {t("admin.settings.fields.attributes.addSource")}
                  </SmallButton>
                )}
              </div>
            </Row>
            <CompareEditor
              cat={cat}
              compare={a.compare ?? { method: "exact" }}
              kinds={paths.map((p) => sourceKind(cat, p))}
              bases={[]}
              readOnly={readOnly}
              onChange={(compare) => set(name, { ...a, compare })}
              testId={`attribute-${name}`}
            />
          </div>
        );
      })}
      {!readOnly && (
        <div className="flex items-center gap-2">
          <TextInput
            label={t("admin.settings.fields.attributes.name")}
            value={newName}
            placeholder={t("admin.settings.fields.attributes.name")}
            onChange={(v) => setNewName(v.trim().toLowerCase().replace(/\s+/g, "_"))}
            className="max-w-[12rem]"
            testId="xv-attribute-name"
          />
          <SmallButton
            tone="primary"
            onClick={() => {
              if (!newName || newName in attributes) return;
              set(newName, { sources: [], combine: "each", compare: { method: "exact" } });
              setNewName("");
            }}
            testId="xv-attribute-add"
          >
            <Plus className="h-3.5 w-3.5" />
            {t("admin.settings.fields.attributes.add")}
          </SmallButton>
        </div>
      )}
    </div>
  );
}
