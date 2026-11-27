import { useState } from "react";
import type { LogicalDocument } from "@/api/types";
import { useDocViewer } from "@/components/docviewer/DocViewer";
import { t, tOr } from "@/config/terminology";
import {
  MAX_DOCUMENT_TYPES,
  useDocumentTypes,
  useSetDocumentPeriod,
  useSetDocumentTypes,
} from "@/domain/documents";
import { useCan } from "@/domain/session";
import { cn } from "@/lib/utils";
import { GradeChip } from "./chips";

// Test ids: document-period, period-set-open, period-start, period-end, period-reason, period-save,
// document-pages, document-page, page-also-in, document-types, type-change-open, type-change-filter,
// type-change-option, type-change-reason, type-change-save, type-change-queued.

const FIELD =
  "w-full rounded border border-border bg-surface px-2 py-1.5 text-[12.5px] focus:outline-none focus:ring-2 focus:ring-primary/40";

function Action({
  children,
  disabled,
  testId,
}: {
  children: string;
  disabled: boolean;
  testId: string;
}) {
  return (
    <button
      type="submit"
      disabled={disabled}
      data-testid={testId}
      className={cn(
        "rounded px-3 py-1.5 text-[12.5px] font-medium",
        disabled
          ? "cursor-not-allowed border border-border text-muted-foreground"
          : "bg-primary text-primary-foreground hover:opacity-90",
      )}
    >
      {children}
    </button>
  );
}

function Cancel({ onClick, children }: { onClick: () => void; children: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="rounded border border-border px-3 py-1.5 text-[12.5px] text-muted-foreground hover:bg-surface-muted"
    >
      {children}
    </button>
  );
}

/** The period the document covers, as read from it or as a person set it; a person who may decide sets it where
 * none was found or where its title and its columns disagree, with a reason the engine records. */
export function DocumentPeriodRow({ caseId, doc }: { caseId: string; doc: LogicalDocument }) {
  const period = doc.period;
  const mayDecide = useCan("review.decide");
  const save = useSetDocumentPeriod(caseId, doc.id);
  const [open, setOpen] = useState(false);
  const [start, setStart] = useState(period?.start ?? "");
  const [end, setEnd] = useState(period?.end ?? "");
  const [reason, setReason] = useState("");
  if (!period || period.status === "none") return null;
  const shown =
    period.start && period.end
      ? t("validation.period.range", { start: period.start, end: period.end })
      : t("validation.period.none");
  const needsPerson = period.status === "not_found" || period.status === "conflict";
  const ready = Boolean(start && end && start <= end && reason.trim()) && !save.isPending;
  return (
    <div data-testid="document-period" data-status={period.status}>
      <p className="field-label">{t("validation.period.label")}</p>
      <p className="mt-0.5 text-[12.5px] text-foreground">
        <span className="tabular">{shown}</span>
        {period.start && period.end && (
          <span className="text-muted-foreground">
            {" · "}
            {t(`validation.period.status.${period.status}`)}
          </span>
        )}
      </p>
      {period.status === "set" && period.note && (
        <p className="text-[12px] text-muted-foreground">
          {t("validation.period.reason", { reason: period.note })}
        </p>
      )}
      {mayDecide && !open && (
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="mt-1 text-[12px] font-medium text-primary hover:underline"
          data-testid="period-set-open"
        >
          {needsPerson ? t("validation.period.set") : t("validation.period.change")}
        </button>
      )}
      {open && (
        <form
          className="mt-2 grid max-w-md gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready)
              save.mutate(
                { start, end, reason: reason.trim() },
                { onSuccess: () => setOpen(false) },
              );
          }}
        >
          <div className="grid grid-cols-2 gap-2">
            <label className="grid gap-1">
              <span className="field-label">{t("validation.period.start")}</span>
              <input
                type="date"
                value={start}
                onChange={(e) => setStart(e.target.value)}
                className={FIELD}
                data-testid="period-start"
              />
            </label>
            <label className="grid gap-1">
              <span className="field-label">{t("validation.period.end")}</span>
              <input
                type="date"
                value={end}
                onChange={(e) => setEnd(e.target.value)}
                className={FIELD}
                data-testid="period-end"
              />
            </label>
          </div>
          <label className="grid gap-1">
            <span className="field-label">{t("validation.period.reasonLabel")}</span>
            <input
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              maxLength={2000}
              placeholder={t("validation.period.reasonPlaceholder")}
              className={FIELD}
              data-testid="period-reason"
            />
          </label>
          <div className="flex flex-wrap gap-2">
            <Action disabled={!ready} testId="period-save">
              {t("validation.period.save")}
            </Action>
            <Cancel onClick={() => setOpen(false)}>{t("validation.period.cancel")}</Cancel>
          </div>
          {save.isError && (
            <p className="text-[12px] text-critical-text">{t("validation.period.failed")}</p>
          )}
        </form>
      )}
    </div>
  );
}

/** The types a document's pages are read as, for a person who may decide: one or more, chosen from the published
 * list and the types made for this appraisal, with a reason the engine records. Each type is a document of its own
 * over the same pages; the engine reads the pages again as each type added and sets aside a type taken off. */
export function DocumentTypes({ caseId, group }: { caseId: string; group: LogicalDocument[] }) {
  const lead = group[0]!;
  const types = useDocumentTypes();
  const mayDecide = useCan("review.decide");
  const save = useSetDocumentTypes(caseId, lead.id);
  const current = [...new Set(group.flatMap((d) => (d.classification?.types ?? []).slice(0, 1)))];
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState<string[]>(current);
  const [filter, setFilter] = useState("");
  const [reason, setReason] = useState("");
  const [queued, setQueued] = useState(false);
  if (!mayDecide) return null;
  const options = [
    ...(types.data?.types ?? []).map((x) => ({ id: x.id, name: x.name })),
    ...types.caseTypes.map((x) => ({ id: x.id, name: x.name })),
  ];
  const needle = filter.trim().toLowerCase();
  // The types already chosen stay in sight whatever the filter says.
  const shown = options.filter(
    (o) => chosen.includes(o.id) || !needle || o.name.toLowerCase().includes(needle),
  );
  const changed = chosen.length !== current.length || chosen.some((id) => !current.includes(id));
  const full = chosen.length >= MAX_DOCUMENT_TYPES;
  const ready = changed && chosen.length > 0 && Boolean(reason.trim()) && !save.isPending;
  const toggle = (id: string) =>
    setChosen((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]));

  return (
    <div data-testid="document-types">
      {!open && (
        <button
          type="button"
          onClick={() => {
            setOpen(true);
            setQueued(false);
            setChosen(current);
            setFilter("");
            setReason("");
          }}
          className="text-[12px] font-medium text-primary hover:underline"
          data-testid="type-change-open"
        >
          {t("validation.documentTypes.action")}
        </button>
      )}
      {queued && !open && (
        <p className="mt-1 text-[12px] text-muted-foreground" data-testid="type-change-queued">
          {t("validation.documentTypes.queued")}
        </p>
      )}
      {open && (
        <form
          className="mt-1 grid max-w-md gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready)
              save.mutate(
                { typeIds: chosen, reason: reason.trim() },
                {
                  onSuccess: () => {
                    setOpen(false);
                    setQueued(true);
                  },
                },
              );
          }}
        >
          <p className="text-[12.5px] font-semibold text-foreground">
            {t("validation.documentTypes.title")}
          </p>
          <p className="text-[12px] text-muted-foreground">{t("validation.documentTypes.help")}</p>
          <label className="grid gap-1">
            <span className="field-label">{t("validation.documentTypes.filter")}</span>
            <input
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder={t("validation.documentTypes.filterPlaceholder")}
              className={FIELD}
              data-testid="type-change-filter"
            />
          </label>
          <fieldset className="grid gap-1">
            <legend className="field-label">
              {t("validation.documentTypes.chosen", { n: chosen.length, max: MAX_DOCUMENT_TYPES })}
            </legend>
            <ul className="max-h-56 overflow-y-auto rounded border border-border bg-surface px-2 py-1 text-[12.5px]">
              {shown.map((o) => {
                const on = chosen.includes(o.id);
                return (
                  <li key={o.id}>
                    <label className="flex items-center gap-2 py-0.5">
                      <input
                        type="checkbox"
                        checked={on}
                        disabled={!on && full}
                        onChange={() => toggle(o.id)}
                        data-testid="type-change-option"
                        data-type-id={o.id}
                      />
                      <span className={on ? "text-foreground" : "text-muted-foreground"}>
                        {o.name}
                      </span>
                    </label>
                  </li>
                );
              })}
              {shown.length === 0 && (
                <li className="py-0.5 text-muted-foreground">
                  {t("validation.documentTypes.none")}
                </li>
              )}
            </ul>
          </fieldset>
          <label className="grid gap-1">
            <span className="field-label">{t("validation.documentTypes.reasonLabel")}</span>
            <input
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              maxLength={2000}
              placeholder={t("validation.documentTypes.reasonPlaceholder")}
              className={FIELD}
              data-testid="type-change-reason"
            />
          </label>
          <div className="flex flex-wrap gap-2">
            <Action disabled={!ready} testId="type-change-save">
              {t("validation.documentTypes.save")}
            </Action>
            <Cancel onClick={() => setOpen(false)}>{t("validation.documentTypes.cancel")}</Cancel>
          </div>
          {save.isError && (
            <p className="text-[12px] text-critical-text">{t("validation.documentTypes.failed")}</p>
          )}
        </form>
      )}
    </div>
  );
}

/** Every page of the document: its readability and the other documents of the file that hold the same page. The
 * documents read from the same pages as another type are named on the row already, so they are left out here. */
export function DocumentPages({
  caseId,
  doc,
  siblings,
  group = [doc],
}: {
  caseId: string;
  doc: LogicalDocument;
  /** The other documents read from the same file. */
  siblings: LogicalDocument[];
  /** The documents read from the same pages, one per type. */
  group?: LogicalDocument[];
}) {
  const viewer = useDocViewer();
  const types = useDocumentTypes();
  const holders = (n: number) =>
    siblings.filter(
      (s) =>
        !group.some((g) => g.id === s.id) &&
        s.id !== doc.id &&
        !["superseded", "duplicate"].includes(s.status) &&
        (s.pages.some((p) => p.n === n) ||
          (s.pages.length === 0 && s.page_from <= n && n <= s.page_to)),
    );
  const typeName = (d: LogicalDocument) =>
    (d.classification?.types ?? []).map((id) => types.name(id)).join(" + ") ||
    t("documents.table.none");

  return (
    <div className="min-w-0" data-testid="document-pages">
      <p className="field-label">{t("validation.pages")}</p>
      <ul className="mt-1 divide-y divide-border border-y border-border text-[12px]">
        {doc.pages.map((p) => {
          const also = holders(p.n);
          return (
            <li key={p.n} className="py-1.5" data-testid="document-page" data-page={p.n}>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <button
                  type="button"
                  className="tabular text-primary hover:underline"
                  onClick={() => viewer.open({ caseId, documentId: doc.id, page: p.n })}
                >
                  {t("validation.page")} {p.n}
                </button>
                <GradeChip grade={p.grade} />
                {(p.reasons ?? []).length > 0 && (
                  <span className="text-muted-foreground" data-testid="page-reasons">
                    {(p.reasons ?? []).map((r) => tOr(`gradeReason.${r}`, r)).join(", ")}
                  </span>
                )}
                {also.length > 0 && (
                  <span className="text-muted-foreground" data-testid="page-also-in">
                    {t("validation.alsoIn")}: {also.map(typeName).join(", ")}
                  </span>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
