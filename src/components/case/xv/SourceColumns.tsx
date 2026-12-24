import {
  CheckCircle2,
  ExternalLink,
  FileSearch,
  Info,
  MessageSquareText,
  User,
  type LucideIcon,
} from "lucide-react";
import type { Finding, FindingOutcome, Provenance, SourceColumn } from "@/api/types";
import { Chip } from "@/components/common/Panel";
import { evidenceRequest, useDocViewer } from "@/components/docviewer/DocViewer";
import { t } from "@/config/terminology";
import {
  columnValue,
  diffSegments,
  sideStanding,
  sourceColumns,
  type SideStanding,
} from "@/domain/crossVerification";
import { cn } from "@/lib/utils";
import { ReviewValue } from "./ReviewValue";
import { PROVENANCE_TONE } from "./styles";

const PROVENANCE_ICON: Record<Provenance, LucideIcon> = {
  independent: CheckCircle2,
  borrower_supplied: Info,
  declared: MessageSquareText,
};

// Two to four sources side by side, by the width the sources have (a table row's detail, a card),
// not the window's; a single column where it is narrow.
/** A label longer than this (characters) takes the full width of its column. */
const LONG_LABEL = 48;

/** A source that agrees, or one that differs: a pale tint over the box and a thin rule along its
 * top, the word in its chip (the tint ladder: the wider the element, the paler its colour). */
const STANDING_CELL: Record<SideStanding, string> = {
  agrees: "bg-positive-soft/50 shadow-[inset_0_2px_0_var(--color-positive)]",
  differs: "bg-critical-soft/60 shadow-[inset_0_2px_0_var(--color-destructive)]",
  none: "bg-surface",
};

const GRID: Record<number, string> = {
  2: "@min-[30rem]/sources:grid-cols-2",
  3: "@min-[30rem]/sources:grid-cols-2 @min-[46rem]/sources:grid-cols-3",
  4: "@min-[30rem]/sources:grid-cols-2 @min-[60rem]/sources:grid-cols-4",
  5: "@min-[30rem]/sources:grid-cols-2 @min-[46rem]/sources:grid-cols-3 @min-[72rem]/sources:grid-cols-5",
};

/** Each source the rule compared, as a column: what it says, where it comes from, what it
 * covers, and the way to its rows and its page. */
export function SourceColumns({
  caseId,
  finding,
  active,
  onToggle,
}: {
  caseId: string;
  finding: Finding;
  active: string | null;
  onToggle: (key: string) => void;
}) {
  const columns = sourceColumns(finding);
  if (columns.length === 0) return null;
  return (
    <div className="@container/sources">
      <div className={cn("grid gap-px border-b border-border bg-border", GRID[columns.length])}>
        {columns.map((column, i) => (
          <ColumnCell
            key={column.key}
            caseId={caseId}
            column={column}
            reference={finding.reference ?? null}
            outcome={finding.outcome}
            active={active === column.key}
            onToggle={() => onToggle(column.key)}
            className={
              columns.length === 3 && i === 2
                ? "@min-[30rem]/sources:col-span-2 @min-[46rem]/sources:col-span-1"
                : undefined
            }
          />
        ))}
      </div>
    </div>
  );
}

function ColumnCell({
  caseId,
  column,
  reference,
  outcome,
  active,
  onToggle,
  className,
}: {
  caseId: string;
  column: SourceColumn;
  reference: string | null;
  outcome: FindingOutcome;
  active: boolean;
  onToggle: () => void;
  className?: string | undefined;
}) {
  const viewer = useDocViewer();
  const rows = column.rows ?? [];
  const trace = evidenceRequest(caseId, column.evidence ?? []);
  // The lines behind the value, not counting its total.
  const lines = rows.filter((r) => r.kind === "row").length;
  const first = column.evidence?.[0];
  // An identifier that differs is marked character by character against the value most
  // sources give; any other differing value is shown in red as a whole.
  const segments =
    column.differs && reference !== null && typeof column.value === "string"
      ? diffSegments(columnValue(column), reference)
      : [];
  const marked = segments.some((s) => s.differs);
  // Each column sizes itself to its own width (a container), so four narrow columns keep a
  // 21-character CIN on one line and put the provenance under the label, alike in every column;
  // wider columns show the provenance at the top right and the value at full size. A long label
  // (the documents of a group that agrees) keeps the full width, the provenance under it.
  const longLabel = column.label.length > LONG_LABEL;
  const standing = sideStanding(outcome, column.differs, column.role);
  // A required source that states nothing for the period: its block says why, in place of a value.
  const unstated = column.role === "unstated";
  const coverage =
    !unstated &&
    column.coverage &&
    !(first && column.coverage === t("crossVerification.column.page", { page: first.page }))
      ? column.coverage
      : null;
  return (
    <div
      className={cn(
        "@container min-w-0 p-3 transition-colors",
        active ? "bg-accent ring-1 ring-inset ring-primary/40" : STANDING_CELL[standing],
        className,
      )}
      data-testid={`xv-column-${column.key}`}
      data-active={active ? "true" : "false"}
      data-differs={column.differs ? "true" : "false"}
      data-standing={standing}
    >
      {/* The source and, right after it, where it comes from: read together, not across the
          block. A long label (the documents of a group that agrees) puts the tag under it. */}
      <div
        className={cn(
          "flex items-center gap-x-2 gap-y-1",
          longLabel ? "flex-col items-start" : "flex-wrap",
        )}
      >
        <p className="field-label min-w-0 break-words">{column.label}</p>
        <ProvenanceTags provenance={column.provenance ?? []} />
      </div>
      {unstated ? (
        <p
          className="mt-1 break-words text-[13px] text-muted-foreground"
          data-testid="xv-column-unstated"
        >
          {column.coverage}
        </p>
      ) : (
        <p
          className={cn(
            "tabular mt-1 break-words text-[16px] font-semibold leading-tight @min-[16.5rem]:text-[19px]",
            column.differs && !marked ? "text-critical-text" : "text-foreground",
          )}
          data-testid="xv-column-value"
        >
          {marked
            ? segments.map((s, i) =>
                s.differs ? (
                  <mark
                    key={i}
                    className="rounded-sm bg-critical-soft px-px text-critical-text underline decoration-destructive/60 decoration-2 underline-offset-4"
                    data-testid="xv-diff"
                  >
                    {s.text}
                  </mark>
                ) : (
                  <span key={i}>{s.text}</span>
                ),
              )
            : columnValue(column)}
        </p>
      )}
      {(standing !== "none" ||
        column.role === "reference" ||
        column.differs ||
        column.relies_on_manual ||
        column.awaiting_review) && (
        <p className="mt-1.5 flex flex-wrap gap-1">
          {standing === "agrees" && (
            <Chip tone="positive">{t("crossVerification.column.agrees")}</Chip>
          )}
          {column.role === "reference" && (
            <Chip tone="muted">{t("crossVerification.column.reference")}</Chip>
          )}
          {column.differs && <Chip tone="critical">{t("crossVerification.column.differs")}</Chip>}
          {column.relies_on_manual && (
            <Chip tone="flag">
              <User className="h-3 w-3" aria-hidden /> {t("crossVerification.column.manual")}
            </Chip>
          )}
          {column.awaiting_review && (
            <ReviewValue caseId={caseId} fieldIds={column.field_ids ?? []} evidence={first} />
          )}
        </p>
      )}
      {/* What the source covers (not when it only names the page the link opens), then the way to
          its rows and its page, on one line. */}
      {(coverage || rows.length > 0 || first) && (
        <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px] leading-snug">
          {coverage && <span className="break-words text-muted-foreground">{coverage}</span>}
          {rows.length > 0 && (
            <button
              type="button"
              onClick={onToggle}
              aria-expanded={active}
              className="inline-flex items-center gap-1 font-medium text-primary hover:underline"
              data-testid="xv-open-evidence"
            >
              <FileSearch className="h-3 w-3" aria-hidden />
              {active
                ? t("crossVerification.column.hideRows")
                : t("crossVerification.column.rows", { n: lines || rows.length })}
            </button>
          )}
          {first && trace && (
            <button
              type="button"
              onClick={() => viewer.open(trace)}
              className="inline-flex items-center gap-1 text-muted-foreground hover:text-primary hover:underline"
              data-testid="xv-trace"
            >
              {/* One page, or every page a sum rests on, each with all its lines highlighted. */}
              {(trace.set?.length ?? 1) > 1
                ? t("crossVerification.column.pages", { n: trace.set!.length })
                : t("crossVerification.column.page", { page: first.page })}
              <ExternalLink className="h-2.5 w-2.5" aria-hidden />
            </button>
          )}
        </p>
      )}
    </div>
  );
}

/** The provenance of a column's sources, beside its label. */
function ProvenanceTags({ provenance }: { provenance: Provenance[] }) {
  if (provenance.length === 0) return null;
  return (
    <span className="flex shrink-0 flex-wrap gap-1">
      {provenance.map((p) => {
        const Icon = PROVENANCE_ICON[p];
        return (
          <Chip key={p} tone={PROVENANCE_TONE[p]}>
            <Icon className="h-2.5 w-2.5" aria-hidden /> {t(`crossVerification.provenance.${p}`)}
          </Chip>
        );
      })}
    </span>
  );
}
