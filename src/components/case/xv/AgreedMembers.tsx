import type { XvItem } from "@/api/types";
import { Chip } from "@/components/common/Panel";
import { t } from "@/config/terminology";
import { checkElementId, comparesText } from "@/domain/crossVerification";
import { LineByLine } from "./LineByLine";
import { subsectionTitle } from "./styles";

/** A set check that agrees (directors, accounts, lenders): its members and the lists naming each,
 * shown in the area as an agreeing identifier is, rather than folded into the passed list. */
export function AgreedMembers({ caseId, item }: { caseId: string; item: XvItem }) {
  const f = item.finding;
  if (!f.detail || f.detail.rows.length === 0) return null;
  return (
    <section
      id={checkElementId(f.id)}
      tabIndex={-1}
      className="min-w-0 scroll-mt-4 overflow-hidden rounded border border-border bg-surface"
      data-testid="xv-agreed-members"
      data-rule={f.rule_id}
    >
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-border px-4 py-2.5">
        <span className={subsectionTitle}>{comparesText(f)}</span>
        <Chip tone="positive">{t("crossVerification.table.agrees")}</Chip>
        {f.explanation && (
          <span className="min-w-0 break-words text-[12px] text-muted-foreground">
            {f.explanation}
          </span>
        )}
      </header>
      <LineByLine caseId={caseId} detail={f.detail} />
    </section>
  );
}
