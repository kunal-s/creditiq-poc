import { AlertTriangle } from "lucide-react";
import type { FindingDetail } from "@/api/types";
import { evidenceRequest, useDocViewer } from "@/components/docviewer/DocViewer";
import { t } from "@/config/terminology";
import { formatInr } from "@/domain/cases";
import { cn } from "@/lib/utils";

type Row = FindingDetail["rows"][number];
type Cell = Row["cells"][number];
type Pages = NonNullable<Row["evidence"]>;

/** An amount in INR; a whole number under 1,000 is a count (months, debits), shown as it is. */
function cellText(cell: Cell): string {
  if (cell === null || cell === "") return "—";
  if (typeof cell !== "number") return cell;
  return Number.isInteger(cell) && Math.abs(cell) < 1000
    ? cell.toLocaleString("en-IN")
    : formatInr(cell);
}

const LINK =
  "underline decoration-muted-foreground/60 decoration-dotted underline-offset-[3px] hover:text-primary hover:decoration-primary hover:decoration-solid";

/** The line-by-line comparison behind a finding: months, people, years; the lines that fail
 * the check flagged, and within a line the cells it fails on. Every line opens the pages it was
 * read from (its label), and every cell the page behind it: a tick where that document names the
 * member, a dash that document's list (so the reader sees the name is not on it), a value where it
 * is stated.
 *
 * Test ids: xv-detail-table, xv-detail-label (a line's pages), xv-detail-cell (a cell's pages). */
export function LineByLine({ caseId, detail }: { caseId: string; detail: FindingDetail }) {
  const viewer = useDocViewer();
  const open = (pages: Pages) => {
    const request = evidenceRequest(caseId, pages);
    if (request) viewer.open(request);
  };
  return (
    <div className="overflow-x-auto">
      <table
        className="table-pin-first w-full border-collapse text-[12px]"
        data-testid="xv-detail-table"
      >
        <thead>
          <tr className="text-left text-[11px] text-muted-foreground">
            <th className="px-2 py-1 font-medium" />
            {detail.columns.map((c) => (
              <th key={c} className="px-2 py-1 text-right font-medium">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {detail.rows.map((r, i) => {
            const pages = r.evidence ?? [];
            return (
              <tr
                key={`${r.label}-${i}`}
                className={cn("border-t border-border", r.flagged && "bg-destructive/5")}
                data-flagged={r.flagged ? "true" : "false"}
              >
                <td
                  className={cn(
                    "px-2 py-1",
                    r.label.length <= 32 ? "whitespace-nowrap" : "break-words",
                    r.flagged && "font-semibold text-critical-text",
                  )}
                >
                  {r.flagged && <AlertTriangle className="mr-1 inline h-3 w-3" aria-hidden />}
                  {pages.length > 0 ? (
                    <button
                      type="button"
                      onClick={() => open(pages)}
                      title={t("crossVerification.detail.openLine", { label: r.label })}
                      className={cn("text-left", LINK)}
                      data-testid="xv-detail-label"
                    >
                      {r.label}
                    </button>
                  ) : (
                    r.label
                  )}
                </td>
                {r.cells.map((c, j) => {
                  const cellPages = r.cell_evidence?.[j] ?? [];
                  const column = detail.columns[j] ?? "";
                  // A dash opens the list it is missing from, not a line naming it.
                  const absent = c === "—";
                  return (
                    <td
                      key={j}
                      className={cn(
                        "tabular px-2 py-1 text-right",
                        // Short values stay on one line; on a phone the table scrolls in its box.
                        typeof c !== "string" || c.length <= 32
                          ? "whitespace-nowrap"
                          : "break-words",
                        c === "—" && "text-critical-text",
                        c === "✓" && "text-positive",
                        // A cell the row is flagged for (a name's middle name missing).
                        r.flagged_cells.includes(j) && "font-semibold text-critical-text",
                      )}
                      data-flagged-cell={r.flagged_cells.includes(j) ? "true" : undefined}
                    >
                      {cellPages.length > 0 ? (
                        <button
                          type="button"
                          onClick={() => open(cellPages)}
                          title={t(
                            absent
                              ? "crossVerification.detail.openList"
                              : "crossVerification.detail.openCell",
                            { label: r.label, source: column },
                          )}
                          aria-label={t(
                            absent
                              ? "crossVerification.detail.openList"
                              : "crossVerification.detail.openCell",
                            { label: r.label, source: column },
                          )}
                          className={cn("min-w-6 text-right", LINK)}
                          data-testid="xv-detail-cell"
                        >
                          {cellText(c)}
                        </button>
                      ) : (
                        cellText(c)
                      )}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
