import { useId, useState } from "react";
import { ChevronDown, Columns2, Lock } from "lucide-react";
import type { Finding, GapLeg, XvItem } from "@/api/types";
import { Chip } from "@/components/common/Panel";
import { Details } from "@/components/common/Details";
import { evidenceRequest, useDocViewer } from "@/components/docviewer/DocViewer";
import { t } from "@/config/terminology";
import { formatInr } from "@/domain/cases";
import {
  cardElementId,
  columnValue,
  comparedColumns,
  factValue,
  findingTitle,
  sourceColumns,
} from "@/domain/crossVerification";
import { cn } from "@/lib/utils";
import { Adjudication } from "./Adjudication";
import { EvidencePanel } from "./EvidencePanel";
import { LineByLine } from "./LineByLine";
import { SourceColumns } from "./SourceColumns";
import { DECISION_TONE, SEVERITY_TONE } from "./styles";

/** A discrepancy with no figures to set in a comparison table (a set of people), in the area's
 * order. Collapsed: what it is and how serious. Expanded: its evidence and the decision. */
export function DiscrepancyCard({
  caseId,
  item,
  expanded,
  onToggle,
}: {
  caseId: string;
  item: XvItem;
  expanded: boolean;
  onToggle: () => void;
}) {
  const f = item.finding;
  const bodyId = useId();
  const blockingOpen = f.blocking && !item.adjudicated;
  const escalatedOpen = Boolean(item.escalation) && !item.adjudicated;
  return (
    <section
      id={cardElementId(f.id)}
      className="scroll-mt-4 overflow-hidden rounded border border-border bg-surface"
      data-testid={`xv-card-${f.id}`}
      data-expanded={expanded ? "true" : "false"}
      data-rule={f.rule_id}
      data-severity={f.severity}
      data-rank={item.rank ?? undefined}
      data-adjudicated={item.adjudicated ? "true" : "false"}
    >
      <div className="flex items-stretch">
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={expanded}
          aria-controls={expanded ? bodyId : undefined}
          className="flex min-w-0 flex-1 items-start gap-3 px-4 py-3 text-left hover:bg-surface-muted"
          data-testid="xv-card-toggle"
        >
          <span className="min-w-0 flex-1">
            <span className="flex flex-wrap items-center gap-2">
              <Chip tone={SEVERITY_TONE[f.severity]}>{t(`severity.${f.severity}`)}</Chip>
              {blockingOpen && (
                <Chip tone="critical">
                  <Lock className="h-3 w-3" aria-hidden />{" "}
                  {t("crossVerification.card.blocksSubmission")}
                </Chip>
              )}
              {item.decision && (
                <Chip tone={DECISION_TONE[item.decision.decision]}>
                  {t(`crossVerification.decided.${item.decision.decision}`)}
                </Chip>
              )}
              {escalatedOpen && (
                <Chip tone={DECISION_TONE.escalate}>{t("crossVerification.decided.escalate")}</Chip>
              )}
              {f.scope && (
                <span className="min-w-0 break-words text-[12px] text-muted-foreground">
                  {f.scope}
                </span>
              )}
            </span>
            <span className="mt-1 block break-words text-[14px] font-semibold text-foreground">
              {findingTitle(f)}
            </span>
            {!expanded && <CardFigures finding={f} />}
            {f.explanation && (
              <span className="mt-1 block max-w-4xl break-words text-[12.5px] leading-relaxed text-muted-foreground">
                {f.explanation}
              </span>
            )}
          </span>
          <ChevronDown
            className={cn(
              "mt-1 h-4 w-4 shrink-0 text-muted-foreground transition-transform",
              expanded && "rotate-180",
            )}
            aria-hidden
          />
        </button>
      </div>

      {expanded && (
        <div id={bodyId} className="border-t border-border">
          <DiscrepancyBody caseId={caseId} item={item} />
        </div>
      )}
    </section>
  );
}

/** A discrepancy's evidence and decision: its reference (and the policy it rests on) with the way
 * to compare the pages, the sources side by side, the gap on each leg, the rows behind a source,
 * the line-by-line comparison and the decision. Open in its card, and under its row in a comparison table, where `lead` puts what it
 * is and why above it. */
export function DiscrepancyBody({
  caseId,
  item,
  lead = false,
}: {
  caseId: string;
  item: XvItem;
  lead?: boolean;
}) {
  const f = item.finding;
  const [active, setActive] = useState<string | null>(null);
  const column = sourceColumns(f).find((c) => c.key === active);
  const detail = f.detail && f.detail.rows.length > 0 ? f.detail : null;
  return (
    <>
      {lead && (
        <div className="border-b border-border px-4 pb-2 pt-3">
          <p className="break-words text-[14px] font-semibold text-foreground">{findingTitle(f)}</p>
          {f.explanation && (
            <p className="mt-1 max-w-4xl break-words text-[12.5px] leading-relaxed text-muted-foreground">
              {f.explanation}
            </p>
          )}
        </div>
      )}
      <ReferenceLine caseId={caseId} finding={f} />
      <SourceColumns
        caseId={caseId}
        finding={f}
        active={active}
        onToggle={(key) => setActive(active === key ? null : key)}
      />
      <GapRow finding={f} />
      {column && <EvidencePanel caseId={caseId} column={column} onClose={() => setActive(null)} />}
      {detail && (
        <div className="border-b border-border px-4 py-2.5">
          <Details
            variant="inline"
            title={t("crossVerification.lineByLine", { n: detail.rows.length })}
            testId="xv-line-by-line"
            // Open from the start: the lines a discrepancy rests on are its evidence.
            open
          >
            <LineByLine caseId={caseId} detail={detail} />
          </Details>
        </div>
      )}
      <Adjudication caseId={caseId} item={item} />
    </>
  );
}

/** A collapsed card's amounts, from the key-figure lines the engine wrote for it: the figures it
 * compared, large, the differing one red, each over its source, then how far apart they are. Only
 * lines with amounts (the turnover checks, a lender's sanctioned amounts); open, the card's source
 * columns show the same figures. */
function CardFigures({ finding }: { finding: Finding }) {
  const lines = (finding.highlights ?? [])
    .filter((line) => (line.facts ?? []).some((fact) => fact.unit === "inr"))
    .slice(0, 2);
  if (lines.length === 0) return null;
  // A turnover line's label repeats the card's title and year; a lender's names the lender.
  const labelled = finding.area !== "turnover";
  return (
    <span className="mt-2 block space-y-2" data-testid="xv-card-figures">
      {lines.map((line, i) => (
        <span key={`${line.label}-${i}`} className="block">
          {labelled && (
            <span className="block break-words text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground">
              {line.label}
            </span>
          )}
          <span className="flex flex-wrap items-end gap-x-5 gap-y-1.5">
            {(line.facts ?? []).map((fact, j) => (
              <span
                key={j}
                className="flex min-w-0 flex-col"
                data-testid="xv-card-figure"
                data-differs={fact.differs ? "true" : "false"}
              >
                <span
                  className={cn(
                    "tabular text-[18px] font-semibold leading-tight",
                    fact.differs ? "text-critical-text" : "text-foreground",
                  )}
                >
                  {factValue(fact)}
                </span>
                {fact.differs && (
                  <span className="sr-only">{t("crossVerification.column.differs")}</span>
                )}
                <span className="break-words text-[11px] text-muted-foreground">{fact.label}</span>
              </span>
            ))}
            {line.note && (
              <span
                className="break-words pb-[15px] text-[12px] font-medium text-foreground/80"
                data-testid="xv-card-figures-note"
              >
                {line.note}
              </span>
            )}
          </span>
        </span>
      ))}
    </span>
  );
}

/** One quiet line over a discrepancy's sources: the reference it keeps across re-runs (the one the
 * draft memo and the review queue quote) and the policy it rests on, with the way to compare the
 * sources' pages side by side. */
function ReferenceLine({ caseId, finding }: { caseId: string; finding: Finding }) {
  const said = [
    finding.ref ? t("crossVerification.reference", { ref: finding.ref }) : null,
    finding.policy_ref,
  ].filter(Boolean);
  const compare = <ComparePages caseId={caseId} finding={finding} />;
  if (said.length === 0 && comparedColumns(finding).length < 2) return null;
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-border px-4 py-1.5">
      <p
        className="min-w-0 break-words text-[11.5px] text-muted-foreground"
        data-testid="xv-reference"
      >
        {said.join(" · ")}
      </p>
      {compare}
    </div>
  );
}

/** The pages the sources were read from, side by side in the viewer (F-16.2). */
export function ComparePages({ caseId, finding }: { caseId: string; finding: Finding }) {
  const viewer = useDocViewer();
  const columns = comparedColumns(finding);
  const first = columns[0]?.evidence?.[0];
  if (columns.length < 2 || !first) return null;
  return (
    <button
      type="button"
      onClick={() =>
        viewer.open({
          caseId,
          documentId: first.document_id,
          // Each source with every page its figure rests on: a sum's pane steps through all
          // the lines it was added from.
          compare: columns.flatMap((c) => {
            const e = c.evidence?.[0];
            return e
              ? [
                  {
                    documentId: e.document_id,
                    page: e.page,
                    bbox: e.bbox ?? null,
                    label: `${c.label}: ${columnValue(c)}`,
                    set: evidenceRequest(caseId, c.evidence ?? [])?.set,
                  },
                ]
              : [];
          }),
        })
      }
      className="inline-flex shrink-0 items-center gap-1 text-[11.5px] font-medium text-primary hover:underline"
      data-testid="xv-compare"
    >
      <Columns2 className="h-3.5 w-3.5" aria-hidden />
      {t("crossVerification.card.compare")}
    </button>
  );
}

/** One leg: "INR 22.48 cr · 15.8% of audited", parts the engine did not give left out. */
function legText(g: GapLeg): string {
  const parts: string[] = [];
  if (g.amount !== null && g.amount !== undefined) parts.push(formatInr(g.amount));
  if (g.pct !== null && g.pct !== undefined) {
    parts.push(
      g.base
        ? t("crossVerification.gap.pctOf", { pct: g.pct, base: g.base })
        : t("crossVerification.gap.pct", { pct: g.pct }),
    );
  }
  return parts.join(" · ") || "—";
}

/** The gap on each leg, as the engine measured it, on one line, and the limit it was held to;
 * for a check without amounts, the difference in words. A breached leg reads in red. */
function GapRow({ finding }: { finding: Finding }) {
  const gaps = finding.gaps ?? [];
  if (gaps.length === 0) {
    return finding.mismatch ? (
      <p
        className="break-words border-b border-border bg-surface-muted px-4 py-2.5 text-[12.5px] text-foreground"
        data-testid="xv-mismatch"
      >
        {finding.mismatch}
      </p>
    ) : null;
  }
  const limit = finding.gap_tolerance || finding.tolerance;
  return (
    <p
      className="break-words border-b border-border bg-surface-muted px-4 py-2.5 text-[12.5px] leading-relaxed text-muted-foreground"
      data-testid="xv-gap-row"
    >
      {gaps.map((g, i) => (
        <span
          key={`${g.label}-${i}`}
          data-testid="xv-gap-leg"
          data-breached={g.breached ? "true" : "false"}
        >
          {i > 0 && "; "}
          {g.label}:{" "}
          <span
            className={cn(
              "tabular font-medium",
              g.breached ? "text-critical-text" : "text-foreground",
            )}
          >
            {legText(g)}
          </span>
          {/* A leg held to its own limit says so; the others share the one after the legs. */}
          {g.tolerance && g.tolerance !== limit && (
            <span data-testid="xv-leg-limit">
              {" "}
              ({t("crossVerification.gap.limit", { tolerance: g.tolerance })})
            </span>
          )}
        </span>
      ))}
      {limit && (
        <span data-testid="xv-tolerance-line">
          {"; "}
          {t("crossVerification.gap.limit", { tolerance: limit })}
        </span>
      )}
    </p>
  );
}

/** A check's sources side by side, with the rows behind each, and the gap: in its block, where
 * `lead` puts the engine's explanation above it (why it could not be compared, or did not apply).
 * No decision, since there is nothing to decide. */
export function CheckBody({
  caseId,
  item,
  lead = false,
}: {
  caseId: string;
  item: XvItem;
  lead?: boolean;
}) {
  const f = item.finding;
  const [active, setActive] = useState<string | null>(null);
  const column = sourceColumns(f).find((c) => c.key === active);
  return (
    <>
      {lead && f.explanation && (
        <div className="border-b border-border px-4 py-2.5">
          <p className="max-w-4xl break-words text-[12.5px] leading-relaxed text-muted-foreground">
            {f.explanation}
          </p>
        </div>
      )}
      <SourceColumns
        caseId={caseId}
        finding={f}
        active={active}
        onToggle={(key) => setActive(active === key ? null : key)}
      />
      <GapRow finding={f} />
      {column && <EvidencePanel caseId={caseId} column={column} onClose={() => setActive(null)} />}
    </>
  );
}
