import {
  ArrowRight,
  CircleCheck,
  Circle,
  FilePlus2,
  Info,
  Mail,
  RefreshCw,
  Upload,
  type LucideIcon,
} from "lucide-react";
import { useState } from "react";
import type { FileRecord, OutboxMessage } from "@/api/types";
import { Chip, Panel } from "@/components/common/Panel";
import { t, tOr } from "@/config/terminology";
import { actionLabel, formatWhen } from "@/domain/admin";
import { useCaseFiles } from "@/domain/documents";
import { useCan } from "@/domain/session";
import {
  trailDays,
  useCaseMessages,
  useCaseTrail,
  type TrailEvent,
  type TrailItem,
} from "@/domain/trail";
import { cn } from "@/lib/utils";
import { ReminderDialog, TrailDetails } from "./TrailDetails";

// The case trail on the Overview: what happened on this appraisal as milestones, newest first, grouped by day.
// Each is a sentence of who did what ("Ananya Krishnan emailed …"), with the subject, the files or the reason
// under it. An upload and the processing that read it are one milestone (domain/trail). It is the engine's audit
// log scoped to the case (GET /api/cases/{id}/trail), never kept in the browser, and it refreshes on its own so a
// message sent from the assistant appears without a reload.
// Each milestone has an info button that opens its details (TrailDetails); an email the customer has not
// answered offers a reminder.
// Test ids: case-trail, trail-day, trail-item (data-kind), trail-info, trail-follow-up (data-state),
// trail-remind, trail-more.

/** Milestones shown before "Show earlier activity". */
const SHORT = 6;
/** Audit entries read for the first view, and for the whole trail. */
const FIRST = 60;
const ALL = 500;
const NAMED_FILES = 3;

const SYSTEM = "system";

const text = (v: unknown): string | undefined =>
  typeof v === "string" && v.trim() ? v.trim() : undefined;

const sentence = (key: string, params?: Record<string, string | number>) =>
  t(`page.overview.trail.sentence.${key}`, params);

function formatDay(iso: string): string {
  return new Date(iso).toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
}

type Shown = { icon: LucideIcon; line: string; detail?: string | undefined };

function shown(item: TrailItem): Shown {
  if (item.kind === "upload") {
    const n = item.files.length;
    const readCount = item.files.filter((f) => f.read).length;
    if (!item.actorName || n === 0)
      return { icon: RefreshCw, line: sentence("readAgain", { n: item.readOnly }) };
    const read =
      readCount === n
        ? sentence("allRead")
        : readCount > 0
          ? sentence("someRead", { read: readCount, n })
          : undefined;
    const main =
      n === 1
        ? sentence("uploadedOne", { name: item.actorName, file: item.files[0]!.name })
        : sentence("uploaded", { name: item.actorName, n });
    const names = item.files
      .slice(0, NAMED_FILES)
      .map((f) => f.name)
      .join(", ");
    const detail =
      n === 1
        ? undefined
        : n > NAMED_FILES
          ? t("page.overview.trail.detail.moreFiles", { names, n: n - NAMED_FILES })
          : names;
    return { icon: Upload, line: read ? `${main}, ${read}` : main, detail };
  }
  const e = item.entry;
  const d = e.detail as Record<string, unknown>;
  const name = e.actor_name;
  const person = e.actor !== SYSTEM;
  const label = tOr(
    `page.overview.trail.action.${e.action.replace(/\./g, "_")}`,
    actionLabel(e.action),
  );
  const reason = text(d["reason"]);
  const why = reason ? t("page.overview.trail.detail.reason", { reason }) : undefined;
  switch (e.action) {
    case "message.send":
      if (text(d["to"]))
        return {
          icon: Mail,
          line: sentence("emailed", { name, to: text(d["to"])! }),
          detail: text(d["subject"])
            ? t("page.overview.trail.detail.subject", { subject: text(d["subject"])! })
            : undefined,
        };
      break;
    case "case.created":
      return { icon: FilePlus2, line: sentence("created", { name }) };
    case "case.stage":
      if (text(d["from"]) && text(d["to"])) {
        const moved = { from: text(d["from"])!, to: text(d["to"])! };
        return {
          icon: ArrowRight,
          line: person ? sentence("stageBy", { name, ...moved }) : sentence("stage", moved),
        };
      }
      break;
    case "review.decided":
      if (text(d["kind"]) && text(d["decision"]))
        return {
          icon: CircleCheck,
          line: sentence("decided", {
            name,
            kind: tOr(`reviewKind.${text(d["kind"])}`, text(d["kind"])!),
            decision: tOr(`reviewDecision.${text(d["decision"])}`, text(d["decision"])!),
          }),
          detail: why,
        };
      break;
    case "case.assessment_opened":
      if (typeof d["score_pct"] === "number" && typeof d["gate_pct"] === "number")
        return {
          icon: CircleCheck,
          line: person ? sentence("by", { label, name }) : label,
          detail: t("page.overview.trail.detail.assessment", {
            score: Math.round(d["score_pct"]),
            gate: Math.round(d["gate_pct"]),
          }),
        };
  }
  return { icon: Circle, line: person ? sentence("by", { label, name }) : label, detail: why };
}

function FollowUpLine({
  item,
  onRemind,
}: {
  item: TrailEvent;
  onRemind?: (() => void) | undefined;
}) {
  const f = item.followUp;
  if (!f) return null;
  const date = (iso: string) => formatWhen(iso);
  return (
    <div
      className="mt-1 flex flex-wrap items-center gap-2"
      data-testid="trail-follow-up"
      data-state={f.state}
    >
      {f.state === "answered" ? (
        <Chip tone="positive">
          {t("page.overview.trail.followUp.answered", { n: f.files, date: date(f.at) })}
        </Chip>
      ) : f.state === "followed" ? (
        <span className="text-[11.5px] text-muted-foreground">
          {t("page.overview.trail.followUp.followed", { date: date(f.at) })}
        </span>
      ) : (
        <>
          <Chip tone="flag">{t("page.overview.trail.followUp.awaiting")}</Chip>
          {onRemind && (
            <button
              type="button"
              onClick={onRemind}
              className="h-7 rounded border border-border bg-surface px-2.5 text-[12px] font-medium text-primary hover:bg-surface-muted"
              data-testid="trail-remind"
            >
              {t("page.overview.trail.followUp.remind")}
            </button>
          )}
        </>
      )}
    </div>
  );
}

function TrailRow({
  caseId,
  item,
  messages,
  files,
  canSend,
}: {
  caseId: string;
  item: TrailItem;
  messages: OutboxMessage[] | undefined;
  files: FileRecord[] | undefined;
  canSend: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [reminding, setReminding] = useState(false);
  const { icon: Icon, line, detail } = shown(item);
  const from = item.kind === "upload" ? item.from : item.at;
  const time =
    formatTime(from) === formatTime(item.at)
      ? formatTime(item.at)
      : `${formatTime(from)} – ${formatTime(item.at)}`;
  const detailsId = `trail-details-${item.key}`;
  return (
    <li
      className="grid grid-cols-[auto_1fr_auto] gap-x-2.5 @min-[36rem]/main:grid-cols-[9.5rem_auto_1fr_auto]"
      data-testid="trail-item"
      data-kind={item.kind === "upload" ? "upload" : item.entry.action}
    >
      <time
        dateTime={item.at}
        className="tabular col-span-3 text-[11.5px] text-muted-foreground @min-[36rem]/main:col-span-1 @min-[36rem]/main:pt-px"
      >
        {time}
      </time>
      <span
        aria-hidden
        className="mt-px flex size-5 items-center justify-center rounded-full bg-surface-muted text-muted-foreground"
      >
        <Icon className="size-3" />
      </span>
      <div className="min-w-0">
        <p className="break-words text-[12.5px] text-foreground">{line}</p>
        {detail && <p className="break-words text-[12px] text-muted-foreground">{detail}</p>}
        {item.kind === "event" && (
          <FollowUpLine item={item} onRemind={canSend ? () => setReminding(true) : undefined} />
        )}
        {open && (
          <div id={detailsId}>
            <TrailDetails caseId={caseId} item={item} messages={messages} files={files} />
          </div>
        )}
      </div>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-controls={open ? detailsId : undefined}
        aria-label={
          open ? t("page.overview.trail.hideDetails") : t("page.overview.trail.showDetails")
        }
        title={open ? t("page.overview.trail.hideDetails") : t("page.overview.trail.showDetails")}
        className={cn(
          "flex size-6 items-center justify-center self-start rounded text-muted-foreground hover:bg-surface-muted hover:text-foreground",
          open && "bg-surface-muted text-primary",
        )}
        data-testid="trail-info"
      >
        <Info className="size-3.5" />
      </button>
      {reminding && item.kind === "event" && (
        <ReminderDialog
          caseId={caseId}
          entry={item.entry}
          original={messages?.find((m) => m.id === item.entry.detail["outbox_id"])}
          onClose={() => setReminding(false)}
        />
      )}
    </li>
  );
}

export function CaseTrail({ caseId }: { caseId: string }) {
  const [all, setAll] = useState(false);
  const trail = useCaseTrail(caseId, all ? ALL : FIRST);
  const entries = trail.data?.entries ?? [];
  const days = trailDays(entries);
  const hasEmail = entries.some((e) => e.action === "message.send");
  const messages = useCaseMessages(caseId, hasEmail);
  const files = useCaseFiles(caseId);
  const canSend = useCan("message.send");
  // The first view shows the newest milestones only.
  let left = all ? Infinity : SHORT;
  const visible = days
    .map((day) => {
      const items = day.items.slice(0, Math.max(0, left));
      left -= items.length;
      return { ...day, items };
    })
    .filter((day) => day.items.length > 0);
  const total = days.reduce((n, d) => n + d.items.length, 0);
  const more = all || total > SHORT || Boolean(trail.data?.next_before);
  return (
    <Panel
      title={t("page.overview.trail.title")}
      subtitle={t("page.overview.trail.subtitle")}
      testId="case-trail"
    >
      {trail.isError ? (
        <p className="px-4 py-4 text-[12.5px] text-muted-foreground">
          {t("page.overview.trail.error")}
        </p>
      ) : !trail.data ? (
        <p className="px-4 py-4 text-[12.5px] text-muted-foreground">{t("state.loading")}</p>
      ) : total === 0 ? (
        <p className="px-4 py-4 text-[12.5px] text-muted-foreground">
          {t("page.overview.trail.empty")}
        </p>
      ) : (
        <div className="divide-y divide-border">
          {visible.map((day) => (
            <section key={day.day} className="px-4 py-3" data-testid="trail-day">
              <h3 className="field-label mb-2">{formatDay(day.items[0]!.at)}</h3>
              <ol className="space-y-2.5">
                {day.items.map((item) => (
                  <TrailRow
                    key={item.key}
                    caseId={caseId}
                    item={item}
                    messages={messages.data}
                    files={files.data}
                    canSend={canSend}
                  />
                ))}
              </ol>
            </section>
          ))}
        </div>
      )}
      {more && total > 0 && (
        <div className="border-t border-border px-4 py-2">
          <button
            type="button"
            className="text-[12px] font-medium text-primary hover:underline"
            onClick={() => setAll((v) => !v)}
            data-testid="trail-more"
          >
            {all ? t("page.overview.trail.showLess") : t("page.overview.trail.showAll")}
          </button>
        </div>
      )}
    </Panel>
  );
}
