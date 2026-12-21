import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { ChevronDown, ChevronRight, Eye } from "lucide-react";
import type {
  ChecklistItemState,
  ChecklistTaxonomy,
  CoverageRule,
  LogicalDocument,
  NotApplicableItem,
  Readiness,
} from "@/api/types";
import { Chip, Panel } from "@/components/common/Panel";
import { Details } from "@/components/common/Details";
import { ChecklistStatusChip } from "@/components/documents/chips";
import { useDocViewer } from "@/components/docviewer/DocViewer";
import { t, tOr } from "@/config/terminology";
import { useCase, useLabels } from "@/domain/cases";
import { bySection, passes, sectionOrder, useTaxonomy, type Filter } from "@/domain/checklist";
import { LAP_PRODUCT } from "@/domain/lap";

import { StatusMark } from "./checklist/Readiness";
import { cn } from "@/lib/utils";
import { pageRange, useCaseDocuments, useDocumentTypes } from "@/domain/documents";

// The first bank stage: a loan against property row names its stage only when it is later than this.
const LOGIN_STAGE = "login";

/** The list's own filters, in the words the readiness counts use. */
const ITEM_FILTERS: Filter[] = ["all", "not_satisfied", "blocking", "satisfied"];

/** The checklist with each item's status (F-12, F-13), filterable. The readiness panel above it
 * says whether it is provisional and which blocking cross-checks wait (F-19.5). A loan against
 * property case's checklist comes grouped by applicant, property and case, each item with the bank
 * stage it is needed by, and folds the requirements that do not apply, with why, under the list
 * (L-06.3 to L-06.5). Test ids: checklist, checklist-section, checklist-item, item-stage, request,
 * not-applicable, not-applicable-group, not-applicable-item. */
export function ChecklistPanel({
  caseId,
  r,
  filter,
  onFilter,
}: {
  caseId: string;
  r: Readiness;
  filter: Filter;
  onFilter: (f: Filter) => void;
}) {
  const { data: c } = useCase(caseId);
  const labels = useLabels();
  const taxonomy = useTaxonomy();
  const documents = useCaseDocuments(caseId);
  const [open, setOpen] = useState<string | null>(null);
  const items = r.items;
  const shown = items.filter((i) => passes(i, filter));

  return (
    <Panel
      title={t("page.checklist.title")}
      subtitle={
        !c
          ? undefined
          : c.product === LAP_PRODUCT
            ? t("checklist.derivedFromLap", { n: items.length })
            : c.customer_type
              ? t("checklist.derivedFromCustomer", {
                  n: items.length,
                  customerType: labels.customerType(c.customer_type).toLowerCase(),
                  caseType: labels.caseType(c.case_type).toLowerCase(),
                })
              : t("checklist.derivedFrom", {
                  n: items.length,
                  constitution: labels.constitution(c.constitution).toLowerCase(),
                  facilities: labels.facilities(c.facilities).toLowerCase(),
                })
      }
      testId="checklist"
    >
      <div
        className="flex flex-wrap gap-1.5 border-b border-border px-4 py-2"
        data-testid="checklist-filters"
      >
        {(ITEM_FILTERS.includes(filter) ? ITEM_FILTERS : [...ITEM_FILTERS, filter]).map((f) => (
          <button
            key={f}
            type="button"
            aria-pressed={filter === f}
            onClick={() => onFilter(filter === f && f !== "all" ? "all" : f)}
            data-testid={`checklist-filter-${f}`}
            className={cn(
              "rounded border px-2 py-0.5 text-[11.5px] font-medium transition-colors",
              filter === f
                ? "border-primary bg-primary text-primary-foreground"
                : "border-border bg-surface text-muted-foreground hover:bg-muted",
            )}
          >
            {t(`checklist.filter.${f}`, { n: items.filter((i) => passes(i, f)).length })}
          </button>
        ))}
      </div>
      {shown.length === 0 ? (
        <p className="px-4 py-6 text-center text-[12.5px] text-muted-foreground">
          {t("checklist.filterEmpty")}
        </p>
      ) : (
        <div className="divide-y divide-border">
          {bySection(shown, sectionOrder(r, taxonomy.data?.sections)).map(
            ({ section, items: sectionItems }) => (
              <div key={section} data-testid="checklist-section">
                <p className="flex items-center justify-between gap-2 bg-surface-muted/70 px-4 py-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  <span>{section}</span>
                  {taxonomy.data?.section_weight[section] !== undefined && (
                    <span className="tabular font-medium normal-case tracking-normal">
                      {t("checklist.weight", { n: taxonomy.data.section_weight[section] ?? 0 })}
                    </span>
                  )}
                </p>
                <ul className="divide-y divide-border">
                  {sectionItems.map((item) => (
                    <Item
                      key={item.item_id}
                      caseId={caseId}
                      item={item}
                      documents={documents.data ?? []}
                      {...asConfigured(item, taxonomy.data)}
                      expanded={open === item.item_id}
                      onToggle={() => setOpen(open === item.item_id ? null : item.item_id)}
                      lap={c?.product === LAP_PRODUCT}
                    />
                  ))}
                </ul>
              </div>
            ),
          )}
        </div>
      )}
      {r.not_applicable && r.not_applicable.length > 0 && (
        <NotApplicable items={r.not_applicable} order={r.groups} />
      )}
    </Panel>
  );
}

/** What to ask for and what complete means for an item, as configured: a business-banking item's
 * own definition; a loan against property item's request as the engine names it for the applicant
 * or property, and the coverage of the item it repeats (`<item id>:<applicant or property key>`). */
function asConfigured(
  item: ChecklistItemState,
  taxonomy: ChecklistTaxonomy | undefined,
): { request: string | null; coverage: CoverageRule | null } {
  const def = taxonomy?.items.find((d) => d.id === item.item_id);
  if (def) return { request: def.request ?? null, coverage: def.coverage ?? null };
  const lap = taxonomy?.lap?.items.find((d) => d.id === item.item_id.split(":")[0]);
  return { request: item.request ?? null, coverage: lap?.coverage ?? null };
}

/** The requirements that do not apply, folded under the list: grouped like the items, each with
 * its reason (L-06.5). */
function NotApplicable({
  items,
  order,
}: {
  items: NotApplicableItem[];
  order: string[] | undefined;
}) {
  const groups = [...(order ?? []), ...items.map((i) => i.group)].filter(
    (g, n, all) => all.indexOf(g) === n && items.some((i) => i.group === g),
  );
  return (
    <div className="border-t border-border px-4 py-3">
      <Details
        title={t("checklist.notApplicable.title", { n: items.length })}
        testId="not-applicable"
      >
        <p className="text-[12px] text-muted-foreground">{t("checklist.notApplicable.intro")}</p>
        {groups.map((group) => (
          <div key={group} data-testid="not-applicable-group" data-group={group}>
            <p className="field-label">{group}</p>
            <ul className="mt-1 divide-y divide-border/70 rounded border border-border">
              {items
                .filter((i) => i.group === group)
                .map((i) => (
                  <li
                    key={i.item_id}
                    className="px-2.5 py-1.5"
                    data-testid="not-applicable-item"
                    data-item={i.item_id}
                  >
                    <span className="block text-[12.5px] text-foreground">{i.name}</span>
                    <span className="block text-[11.5px] text-muted-foreground">
                      {t("checklist.notApplicable.reason", { reason: i.reason })}
                    </span>
                  </li>
                ))}
            </ul>
          </div>
        ))}
      </Details>
    </div>
  );
}

/** What complete means for an item, in words (F-13.2), from configuration. */
function coverageText(c: CoverageRule): string {
  return t(`coverage.${c.kind}`, {
    count: c.count ?? 0,
    months: c.months ?? 0,
    statements: (c.statements ?? []).map((s) => s.replace(/_/g, " ")).join(", "),
  });
}

function Item({
  caseId,
  item,
  documents,
  request,
  coverage,
  expanded,
  onToggle,
  lap = false,
}: {
  caseId: string;
  item: ChecklistItemState;
  documents: LogicalDocument[];
  request: string | null;
  coverage: CoverageRule | null;
  expanded: boolean;
  onToggle: () => void;
  /** A loan against property row: the status chip alone carries the status, a stage is shown only
   * when it is later than login, and the basis is read in the details. */
  lap?: boolean;
}) {
  const viewer = useDocViewer();
  const types = useDocumentTypes();
  const linked = (item.document_ids ?? [])
    .map((id) => documents.find((d) => d.id === id))
    .filter((d): d is LogicalDocument => Boolean(d));

  return (
    <li data-testid="checklist-item" data-item={item.item_id} data-status={item.status}>
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={expanded}
        className="flex w-full items-start gap-2.5 px-4 py-2.5 text-left hover:bg-surface-muted/60"
      >
        {expanded ? (
          <ChevronDown className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        ) : (
          <ChevronRight className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        )}
        {!lap && <StatusMark status={item.status} className="mt-px" />}
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-2">
            <span className="text-[13px] font-medium text-foreground">{item.name}</span>
            {item.stage && !(lap && item.stage === LOGIN_STAGE) && <StageChip stage={item.stage} />}
          </span>
          {item.deficiency && (
            <span
              className="mt-0.5 block text-[12px] text-flag-foreground"
              data-testid="deficiency"
            >
              {item.deficiency}
            </span>
          )}
          {!lap && (
            <span className="mt-0.5 block text-[11.5px] text-muted-foreground">
              {item.basis}
              {linked.length > 0 && ` · ${t("checklist.documentsLinked", { n: linked.length })}`}
            </span>
          )}
        </span>
        <ChecklistStatusChip status={item.status} />
      </button>

      {expanded && (
        <div className="space-y-3 border-t border-border bg-surface-muted/40 px-4 py-3 sm:pl-11">
          <div>
            <p className="field-label">{t("checklist.why")}</p>
            <p className="mt-0.5 max-w-3xl text-[12.5px] leading-relaxed text-foreground">
              {item.why}
            </p>
            {lap && item.basis && (
              <p className="mt-1 text-[11.5px] text-muted-foreground" data-testid="item-basis">
                {item.basis}
              </p>
            )}
            {item.blocking && (
              <p className="mt-1 text-[11.5px] text-muted-foreground" data-testid="item-blocking">
                {t("checklist.blockingNote")}
              </p>
            )}
          </div>
          {request && item.status !== "satisfied" && item.status !== "waived" && (
            <div>
              <p className="field-label">{t("checklist.request")}</p>
              <p className="mt-0.5 text-[12.5px] text-foreground" data-testid="request">
                {request}
              </p>
            </div>
          )}
          {coverage && (
            <Details testId="coverage-details">
              <div>
                <p className="field-label">{t("checklist.coverage")}</p>
                <p className="mt-0.5 text-[12.5px] text-foreground" data-testid="coverage">
                  {coverageText(coverage)}
                </p>
              </div>
            </Details>
          )}
          {item.deficiency && (
            <p className="rounded border border-destructive/25 bg-critical-soft/60 px-3 py-2 text-[12px] leading-relaxed text-critical-text">
              {t(`docStatus.${item.status}`)} — {item.deficiency}
            </p>
          )}
          {linked.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {linked.map((doc) => (
                <button
                  key={doc.id}
                  type="button"
                  onClick={() => viewer.open({ caseId, documentId: doc.id, page: doc.page_from })}
                  className="inline-flex items-center gap-1.5 rounded border border-border bg-surface px-2.5 py-1 text-[12px] font-medium text-primary hover:bg-muted"
                  data-testid="linked-document"
                >
                  <Eye className="h-3.5 w-3.5" />
                  {doc.classification?.types.map(types.name).join(" + ") ||
                    t("document.unclassified")}{" "}
                  · {pageRange(doc)}
                </button>
              ))}
              <Link
                to="/appraisals/$caseId/documents"
                params={{ caseId }}
                className="rounded border border-border px-2.5 py-1 text-[12px] font-medium text-primary hover:bg-muted"
              >
                {t("checklist.seeChecks")}
              </Link>
            </div>
          )}
        </div>
      )}
    </li>
  );
}

/** The bank stage a loan against property requirement is needed by (L-06.4): neutral, beside its name. */
function StageChip({ stage }: { stage: string }) {
  const label = tOr(`checklist.stage.${stage}`, stage);
  return (
    <span data-testid="item-stage" data-stage={stage}>
      <Chip tone="muted" title={t("checklist.stageHelp", { stage: label.toLowerCase() })}>
        {label}
      </Chip>
    </span>
  );
}
