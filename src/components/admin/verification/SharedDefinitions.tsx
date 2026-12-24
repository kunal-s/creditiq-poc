import { Plus, X } from "lucide-react";
import { useState } from "react";
import type {
  CompositeKey,
  KeyPart,
  RowFilter,
  VerificationCatalogue,
  VerificationField,
} from "@/api/types";
import { Chip, Panel } from "@/components/common/Panel";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { t } from "@/config/terminology";
import { fieldLabel } from "@/domain/extraction";
import {
  about,
  choices,
  filterText,
  keyLabel,
  keyText,
  same,
  type RuleDrafts,
} from "@/domain/verificationFields";
import { Row, Select, SmallButton, TextInput, WholeInput } from "./controls";

// The definitions the rules share: row filters (which rows of a table a source or list keeps) and
// keys (how a member is matched across lists from several columns). Each says what it does and which
// rules use it; it is edited in a dialog and published with the screen's other changes.
// Test ids: settings-shared, xv-filter-<name>, xv-key-<name>, xv-filter-add, xv-key-add,
// xv-shared-dialog, xv-shared-keep.

const NAME = /^[A-Za-z0-9_]+$/;

function usedBy(fields: VerificationField[], name: string, kind: "filter" | "key"): string[] {
  return fields
    .filter((f) =>
      kind === "filter"
        ? (f.sources ?? []).some((s) => s.only === name) ||
          (f.members?.lists ?? []).some((l) => l.only === name)
        : (f.members?.match_on ?? []).includes(name),
    )
    .map((f) => f.id);
}

type Editing = { kind: "filter" | "key"; name: string; isNew: boolean } | null;

export function SharedDefinitions({
  cat,
  fields,
  drafts,
  readOnly,
  onKeep,
}: {
  cat: VerificationCatalogue;
  /** The rules as they would be published (drafts in), to say which use each definition. */
  fields: VerificationField[];
  drafts: Pick<RuleDrafts, "filters" | "keys">;
  readOnly: boolean;
  onKeep: (kind: "filter" | "key", name: string, value: RowFilter | CompositeKey | null) => void;
}) {
  const [editing, setEditing] = useState<Editing>(null);
  const filters = { ...cat.filters, ...drafts.filters };
  const keys = { ...cat.keys, ...drafts.keys };
  const rows = (kind: "filter" | "key", entries: [string, RowFilter | CompositeKey][]) =>
    entries.map(([name, value]) => {
      const users = usedBy(fields, name, kind);
      const edited = kind === "filter" ? name in drafts.filters : name in drafts.keys;
      const published = kind === "filter" ? name in cat.filters : name in cat.keys;
      return (
        <li
          key={name}
          className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-2 text-[12.5px]"
          data-testid={`xv-${kind}-${name}`}
        >
          <span className="font-medium">{keyLabel(name)}</span>
          <span className="text-muted-foreground">
            {kind === "filter" ? filterText(value as RowFilter) : keyText(value as CompositeKey)}
          </span>
          {edited && (
            <Chip tone="flag">
              {published ? t("admin.settings.rules.edited") : t("admin.settings.rules.new")}
            </Chip>
          )}
          <span className="text-[12px] text-muted-foreground">
            {users.length
              ? `${t("admin.settings.fields.shared.usedBy")} ${users.join(", ")}`
              : t("admin.settings.fields.shared.unused")}
          </span>
          <button
            type="button"
            onClick={() => setEditing({ kind, name, isNew: false })}
            className="ml-auto text-[12px] font-medium text-primary hover:underline"
          >
            {readOnly ? t("admin.settings.rules.view") : t("admin.settings.fields.shared.edit")}
          </button>
        </li>
      );
    });
  return (
    <Panel
      title={t("admin.settings.fields.shared.title")}
      subtitle={t("admin.settings.fields.shared.subtitle")}
      testId="settings-shared"
    >
      <h3 className="px-4 pt-3 text-[12.5px] font-semibold">
        {t("admin.settings.fields.shared.filters")}
      </h3>
      <ul className="divide-y divide-border">{rows("filter", Object.entries(filters))}</ul>
      {!readOnly && (
        <div className="px-4 pb-2 pt-1">
          <SmallButton
            tone="primary"
            onClick={() => setEditing({ kind: "filter", name: "", isNew: true })}
            testId="xv-filter-add"
          >
            <Plus className="h-3.5 w-3.5" />
            {t("admin.settings.fields.shared.addFilter")}
          </SmallButton>
        </div>
      )}
      <h3 className="border-t border-border px-4 pt-3 text-[12.5px] font-semibold">
        {t("admin.settings.fields.shared.keys")}
      </h3>
      <ul className="divide-y divide-border">{rows("key", Object.entries(keys))}</ul>
      {!readOnly && (
        <div className="px-4 pb-3 pt-1">
          <SmallButton
            tone="primary"
            onClick={() => setEditing({ kind: "key", name: "", isNew: true })}
            testId="xv-key-add"
          >
            <Plus className="h-3.5 w-3.5" />
            {t("admin.settings.fields.shared.addKey")}
          </SmallButton>
        </div>
      )}
      {editing && (
        <DefinitionDialog
          cat={cat}
          editing={editing}
          initial={
            editing.kind === "filter"
              ? (filters[editing.name] ?? { column: "", values: [], match: "contains", exclude: false })
              : (keys[editing.name] ?? { parts: [{ columns: [], normalise: "identifier" }] })
          }
          published={editing.kind === "filter" ? cat.filters[editing.name] : cat.keys[editing.name]}
          taken={editing.kind === "filter" ? Object.keys(filters) : Object.keys(keys)}
          readOnly={readOnly}
          onClose={() => setEditing(null)}
          onKeep={(name, value) => {
            onKeep(editing.kind, name, value);
            setEditing(null);
          }}
        />
      )}
    </Panel>
  );
}

function lines(text: string): string[] {
  return text
    .split("\n")
    .map((s) => s.trim())
    .filter(Boolean);
}

function DefinitionDialog({
  cat,
  editing,
  initial,
  published,
  taken,
  readOnly,
  onClose,
  onKeep,
}: {
  cat: VerificationCatalogue;
  editing: NonNullable<Editing>;
  initial: RowFilter | CompositeKey;
  published: RowFilter | CompositeKey | undefined;
  taken: string[];
  readOnly: boolean;
  onClose: () => void;
  /** The definition kept; null when it is back to what is published. */
  onKeep: (name: string, value: RowFilter | CompositeKey | null) => void;
}) {
  const [name, setName] = useState(editing.name);
  const [value, setValue] = useState(() => structuredClone(initial));
  const filter = editing.kind === "filter" ? (value as RowFilter) : null;
  const key = editing.kind === "key" ? (value as CompositeKey) : null;
  const nameOk = NAME.test(name) && (!editing.isNew || !taken.includes(name));
  const valid = filter
    ? !!filter.column && filter.values.length > 0
    : !!key && key.parts.length > 0 && key.parts.every((p) => p.columns.length > 0);
  const setPart = (i: number, patch: Partial<KeyPart>) =>
    setValue({ parts: key!.parts.map((p, j) => (j === i ? { ...p, ...patch } : p)) });
  const title =
    editing.kind === "filter"
      ? t("admin.settings.fields.shared.filterTitle")
      : t("admin.settings.fields.shared.keyTitle");
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="@container/sheet max-w-lg" data-testid="xv-shared-dialog">
        <DialogHeader>
          <DialogTitle>{editing.isNew ? title : `${title}: ${keyLabel(editing.name)}`}</DialogTitle>
          <DialogDescription>{t("admin.settings.fields.shared.subtitle")}</DialogDescription>
        </DialogHeader>
        <div className="space-y-2">
          {editing.isNew && (
            <Row
              label={t("admin.settings.fields.shared.name")}
              hint={t("admin.settings.fields.shared.nameHelp")}
            >
              <TextInput
                label={t("admin.settings.fields.shared.name")}
                value={name}
                onChange={(v) => setName(v.trim().toLowerCase().replace(/\s+/g, "_"))}
                testId="xv-shared-name"
              />
            </Row>
          )}
          {filter && (
            <>
              <Row label={t("admin.settings.fields.shared.column")} about={about("filterColumn")}>
                <TextInput
                  label={t("admin.settings.fields.shared.column")}
                  value={filter.column}
                  readOnly={readOnly}
                  onChange={(column) => setValue({ ...filter, column })}
                  testId="xv-shared-column"
                />
              </Row>
              <Row
                label={t("admin.settings.fields.shared.match")}
                about={about("filterMatch")}
                choices={choices("filter_match", cat.options.filter_match)}
                current={filter.match}
              >
                <Select
                  label={t("admin.settings.fields.shared.match")}
                  value={filter.match}
                  options={choices("filter_match", cat.options.filter_match)}
                  readOnly={readOnly}
                  onChange={(v) => setValue({ ...filter, match: v as RowFilter["match"] })}
                />
              </Row>
              <Row
                label={t("admin.settings.fields.shared.values")}
                about={about("filterValues")}
                hint={readOnly ? undefined : t("admin.settings.fields.shared.valuesHelp")}
              >
                {readOnly ? (
                  <span className="text-[12.5px]">{filter.values.join(", ")}</span>
                ) : (
                  <textarea
                    aria-label={t("admin.settings.fields.shared.values")}
                    value={filter.values.join("\n")}
                    onChange={(e) => setValue({ ...filter, values: lines(e.target.value) })}
                    rows={3}
                    className="w-full max-w-md rounded border border-border bg-surface px-2 py-1 text-[12.5px] outline-none focus:border-primary/60"
                    data-testid="xv-shared-values"
                  />
                )}
              </Row>
            </>
          )}
          {key &&
            key.parts.map((p, i) => (
              <div key={i} className="space-y-2 rounded border border-border px-3 py-2">
                <div className="flex items-center justify-between">
                  <span className="text-[12px] font-semibold">
                    {t("admin.settings.fields.shared.part", { n: i + 1 })}
                  </span>
                  {!readOnly && key.parts.length > 1 && (
                    <SmallButton
                      onClick={() => setValue({ parts: key.parts.filter((_, j) => j !== i) })}
                      label={t("admin.settings.fields.shared.removePart", { n: i + 1 })}
                    >
                      <X className="h-3.5 w-3.5" />
                    </SmallButton>
                  )}
                </div>
                <Row
                  label={t("admin.settings.fields.shared.columns")}
                  about={about("keyColumns")}
                  hint={readOnly ? undefined : t("admin.settings.fields.shared.columnsHelp")}
                >
                  {readOnly ? (
                    <span className="text-[12.5px]">{p.columns.join(", ")}</span>
                  ) : (
                    <textarea
                      aria-label={t("admin.settings.fields.shared.columns")}
                      value={p.columns.join("\n")}
                      onChange={(e) => setPart(i, { columns: lines(e.target.value) })}
                      rows={2}
                      className="w-full max-w-md rounded border border-border bg-surface px-2 py-1 text-[12.5px] outline-none focus:border-primary/60"
                    />
                  )}
                </Row>
                <Row label={t("admin.settings.fields.shared.last")} about={about("keyLast")}>
                  <WholeInput
                    label={t("admin.settings.fields.shared.last")}
                    value={p.last ?? null}
                    min={1}
                    readOnly={readOnly}
                    onChange={(n) => setPart(i, { last: n })}
                  />
                </Row>
                <Row
                  label={t("admin.settings.fields.shared.normalise")}
                  about={about("keyNormalise")}
                  choices={choices("normalise", cat.options.normalise)}
                  current={p.normalise}
                >
                  <Select
                    label={t("admin.settings.fields.shared.normalise")}
                    value={p.normalise}
                    options={choices("normalise", cat.options.normalise)}
                    readOnly={readOnly}
                    onChange={(v) => setPart(i, { normalise: v as KeyPart["normalise"] })}
                  />
                </Row>
              </div>
            ))}
          {key && !readOnly && (
            <SmallButton
              onClick={() =>
                setValue({ parts: [...key.parts, { columns: [], normalise: "identifier" }] })
              }
            >
              <Plus className="h-3.5 w-3.5" />
              {t("admin.settings.fields.shared.addPart")}
            </SmallButton>
          )}
        </div>
        <DialogFooter>
          <button
            type="button"
            onClick={onClose}
            className="h-8 rounded border border-border bg-surface px-3 text-[12.5px] font-medium hover:bg-muted"
          >
            {readOnly
              ? t("admin.settings.fields.sheet.close")
              : t("admin.settings.fields.sheet.cancel")}
          </button>
          {!readOnly && (
            <button
              type="button"
              disabled={!nameOk || !valid}
              onClick={() => onKeep(name, published && same(value, published) ? null : value)}
              className="h-8 rounded bg-primary px-3.5 text-[12.5px] font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40"
              data-testid="xv-shared-keep"
            >
              {t("admin.settings.fields.sheet.keep")}
            </button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
