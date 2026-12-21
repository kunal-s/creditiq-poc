import { Link } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";
import type { AuditEntry, FileRecord, OutboxMessage } from "@/api/types";
import { Chip } from "@/components/common/Panel";
import { ErrorState } from "@/components/common/States";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { t, tOr } from "@/config/terminology";
import { formatWhen } from "@/domain/admin";
import { refusal } from "@/domain/errors";
import { useSession } from "@/domain/session";
import { useSendMessage, type TrailItem } from "@/domain/trail";

// What the info button under a case-trail milestone opens: everything the record holds about it. An email shows
// its recipient, subject, sender, time and full text; an upload every file with whether it was read and what
// became of it; a decision its kind, outcome and reason. Also the reminder that follows up an email the customer
// has not answered: drafted here, edited by the person, and recorded through the same send as the assistant's.
// Test ids: trail-details, trail-detail-file, trail-reminder, reminder-to, reminder-subject, reminder-body,
// reminder-send.

const field = (key: string) => t(`page.overview.trail.field.${key}`);

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="field-label pt-0.5">{label}</dt>
      <dd className="min-w-0 break-words text-[12.5px] text-foreground">{children}</dd>
    </>
  );
}

const text = (v: unknown): string | undefined =>
  typeof v === "string" && v.trim() ? v.trim() : undefined;

export function TrailDetails({
  caseId,
  item,
  messages,
  files,
}: {
  caseId: string;
  item: TrailItem;
  messages: OutboxMessage[] | undefined;
  files: FileRecord[] | undefined;
}) {
  const body = (
    <dl className="grid grid-cols-[7rem_1fr] gap-x-3 gap-y-1.5">
      {rows(caseId, item, messages, files)}
    </dl>
  );
  return (
    <div
      className="mt-2 rounded border border-border bg-surface-muted/60 px-3 py-2.5"
      data-testid="trail-details"
    >
      {body}
    </div>
  );
}

function rows(
  caseId: string,
  item: TrailItem,
  messages: OutboxMessage[] | undefined,
  files: FileRecord[] | undefined,
): ReactNode {
  if (item.kind === "upload") {
    const byId = new Map((files ?? []).map((f) => [f.id, f]));
    const when =
      item.from === item.at
        ? formatWhen(item.at)
        : `${formatWhen(item.from)} – ${formatWhen(item.at)}`;
    return (
      <>
        <Row label={field("when")}>{when}</Row>
        {item.actorName && <Row label={field("by")}>{item.actorName}</Row>}
        {item.files.length > 0 && (
          <>
            <Row label={field("filesRead")}>
              {item.files.filter((f) => f.read).length} / {item.files.length}
            </Row>
            <Row label={field("files")}>
              <ul className="space-y-1">
                {item.files.map((f) => {
                  const rec = byId.get(f.id);
                  return (
                    <li
                      key={f.id}
                      className="flex flex-wrap items-center gap-x-2 gap-y-0.5"
                      data-testid="trail-detail-file"
                    >
                      <span className="break-all">{f.name}</span>
                      {rec && rec.status !== "registered" && (
                        <Chip tone={rec.status === "rejected" ? "critical" : "flag"}>
                          {tOr(`fileStatus.${rec.status}`, rec.status)}
                        </Chip>
                      )}
                      {!f.read && (!rec || rec.status === "registered") && (
                        <span className="text-[11.5px] text-muted-foreground">
                          {t("page.overview.trail.notRead")}
                        </span>
                      )}
                      {rec?.reason && (
                        <span className="w-full text-[11.5px] text-muted-foreground">
                          {rec.reason}
                        </span>
                      )}
                    </li>
                  );
                })}
              </ul>
            </Row>
          </>
        )}
        <Row label="">
          <Link
            to="/appraisals/$caseId/documents"
            params={{ caseId }}
            className="text-[12px] font-medium text-primary hover:underline"
          >
            {t("page.overview.trail.openFiles")}
          </Link>
        </Row>
      </>
    );
  }
  const e: AuditEntry = item.entry;
  const d = e.detail as Record<string, unknown>;
  const by = e.actor === "system" ? null : e.actor_name;
  if (e.action === "message.send") {
    const sent = messages?.find((m) => m.id === d["outbox_id"]);
    return (
      <>
        <Row label={field("to")}>{text(d["to"])}</Row>
        <Row label={field("subject")}>{text(d["subject"])}</Row>
        <Row label={field("sent")}>{formatWhen(e.at)}</Row>
        {by && <Row label={field("sentBy")}>{by}</Row>}
        <Row label={field("message")}>
          {sent ? (
            <p className="whitespace-pre-wrap text-[12px] leading-relaxed">{sent.body}</p>
          ) : messages ? (
            <span className="text-muted-foreground">
              {t("page.overview.trail.messageUnavailable")}
            </span>
          ) : (
            <span className="text-muted-foreground">{t("state.loading")}</span>
          )}
        </Row>
      </>
    );
  }
  return (
    <>
      <Row label={field("when")}>{formatWhen(e.at)}</Row>
      {by && <Row label={field("by")}>{by}</Row>}
      {e.action === "case.stage" && text(d["from"]) && (
        <>
          <Row label={field("stageFrom")}>{text(d["from"])}</Row>
          <Row label={field("stageTo")}>{text(d["to"])}</Row>
        </>
      )}
      {text(d["decision"]) && (
        <Row label={field("decision")}>
          {[
            text(d["kind"]) && tOr(`reviewKind.${text(d["kind"])}`, text(d["kind"])!),
            tOr(`reviewDecision.${text(d["decision"])}`, text(d["decision"])!),
          ]
            .filter(Boolean)
            .join(" · ")}
        </Row>
      )}
      {text(d["reason"]) && <Row label={field("reason")}>{text(d["reason"])}</Row>}
    </>
  );
}

/** The reminder for an email the customer has not answered: drafted from it, edited, then recorded. */
export function ReminderDialog({
  caseId,
  entry,
  original,
  onClose,
}: {
  caseId: string;
  entry: AuditEntry;
  original: OutboxMessage | undefined;
  onClose: () => void;
}) {
  const me = useSession()?.user.name ?? "";
  const d = entry.detail as Record<string, unknown>;
  const date = formatWhen(entry.at);
  const subject0 = text(d["subject"]) ?? "";
  const [to, setTo] = useState(text(d["to"]) ?? "");
  const [subject, setSubject] = useState(
    t("page.overview.trail.reminder.subject", { subject: subject0 }),
  );
  const [body, setBody] = useState(() => {
    const draft = t("page.overview.trail.reminder.body", { date, subject: subject0, name: me });
    return original
      ? `${draft}\n\n${t("page.overview.trail.reminder.original", { date, original: original.body })}`
      : draft;
  });
  // One key per dialog: a second click, or a retry after a lost reply, never records it twice.
  const [key] = useState(() => crypto.randomUUID());
  const send = useSendMessage(caseId);
  const refused = send.isError ? refusal(send.error) : null;
  const ready = to.trim() !== "" && subject.trim() !== "" && body.trim() !== "";
  const input =
    "mt-1 h-9 w-full min-w-0 rounded border border-border bg-surface px-2.5 text-[13px] text-foreground outline-none focus:border-primary/60 focus:ring-1 focus:ring-ring";

  const submit = () =>
    send.mutate(
      { to: to.trim(), subject: subject.trim(), body, idempotency_key: key },
      {
        onSuccess: (m) => {
          toast.success(t("page.overview.trail.reminder.sent", { to: m.to }));
          onClose();
        },
      },
    );

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-lg overflow-y-auto" data-testid="trail-reminder">
        <DialogHeader>
          <DialogTitle>{t("page.overview.trail.reminder.title")}</DialogTitle>
          <DialogDescription>
            {t("page.overview.trail.reminder.description", { date })}
          </DialogDescription>
        </DialogHeader>
        <label className="block">
          <span className="field-label">{field("to")}</span>
          <input
            className={input}
            type="email"
            value={to}
            onChange={(e) => setTo(e.target.value)}
            data-testid="reminder-to"
          />
        </label>
        <label className="block">
          <span className="field-label">{field("subject")}</span>
          <input
            className={input}
            value={subject}
            onChange={(e) => setSubject(e.target.value)}
            data-testid="reminder-subject"
          />
        </label>
        <label className="block">
          <span className="field-label">{field("message")}</span>
          <textarea
            rows={10}
            className="mt-1 w-full rounded border border-border bg-surface p-2.5 text-[13px] leading-relaxed outline-none focus:ring-1 focus:ring-ring"
            value={body}
            onChange={(e) => setBody(e.target.value)}
            data-testid="reminder-body"
          />
        </label>
        {refused && (
          <p role="alert" className="text-[12px] text-critical-text">
            {refused}
          </p>
        )}
        {send.isError && !refused && <ErrorState error={send.error} compact />}
        <DialogFooter>
          <button
            type="button"
            onClick={onClose}
            className="h-9 rounded border border-border bg-surface px-3 text-[12.5px] font-medium hover:bg-muted"
          >
            {t("action.cancel")}
          </button>
          <button
            type="button"
            disabled={!ready || send.isPending}
            onClick={submit}
            data-testid="reminder-send"
            className="h-9 rounded bg-primary px-3.5 text-[12.5px] font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40"
          >
            {send.isPending
              ? t("page.overview.trail.reminder.sending")
              : t("page.overview.trail.reminder.send")}
          </button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
