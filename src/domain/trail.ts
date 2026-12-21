import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { AuditEntry, MessageRequest } from "@/api/types";

// The case trail as a person reads it: the audit entries of one appraisal turned into milestones, grouped by day.
// An upload and the processing that read it in the same sitting are one milestone that names the files, not a
// pair of rows per batch. Everything else is one milestone per entry. Newest first, as the engine sends them.
// An email to the customer also says what followed it: files received since, a later email, or nothing yet.

/** Entries this far apart (or less) on the same day are one upload sitting. */
const SITTING_MS = 30 * 60 * 1000;

export type TrailFile = { id: string; name: string; read: boolean };

export type TrailUpload = {
  kind: "upload";
  key: string;
  /** The newest and the oldest time in the sitting. */
  at: string;
  from: string;
  /** Who uploaded; null when the sitting only read files again. */
  actor: string | null;
  actorName: string | null;
  /** The files uploaded, oldest batch last, each with whether the processing read it. */
  files: TrailFile[];
  /** Files read with no upload in the sitting (read again). */
  readOnly: number;
};

/** What followed an email to the customer, from the entries after it. */
export type FollowUp =
  | { state: "answered"; at: string; files: number }
  | { state: "followed"; at: string }
  | { state: "awaiting" };

export type TrailEvent = {
  kind: "event";
  key: string;
  at: string;
  entry: AuditEntry;
  followUp?: FollowUp;
};

export type TrailItem = TrailUpload | TrailEvent;

export type TrailDay = { day: string; items: TrailItem[] };

const strings = (v: unknown): string[] =>
  Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];

const dayOf = (iso: string) => new Date(iso).toDateString();

/** What followed the email at `index` (entries newest first): the earliest upload after it, else a later email. */
function followUpOf(entries: AuditEntry[], index: number): FollowUp {
  const after = entries.slice(0, index).reverse(); // oldest first, after the email
  const upload = after.find((e) => e.action === "files.uploaded");
  if (upload) {
    const files = after
      .filter((e) => e.action === "files.uploaded")
      .reduce((n, e) => n + strings(e.detail["files"]).length, 0);
    return { state: "answered", at: upload.at, files };
  }
  const email = after.find((e) => e.action === "message.send");
  return email ? { state: "followed", at: email.at } : { state: "awaiting" };
}

/** The entries (newest first) as milestones, grouped by local day (newest first). */
export function trailDays(entries: AuditEntry[]): TrailDay[] {
  const items: TrailItem[] = [];
  // Per sitting, the file ids read (the uploaded ones are in the milestone).
  const readIds = new Map<string, Set<string>>();
  entries.forEach((e, index) => {
    if (e.action !== "files.uploaded" && e.action !== "processing.run") {
      const event: TrailEvent = { kind: "event", key: `e${e.seq}`, at: e.at, entry: e };
      if (e.action === "message.send") event.followUp = followUpOf(entries, index);
      items.push(event);
      return;
    }
    const files = strings(e.detail["files"]);
    const names = strings(e.detail["file_names"]);
    // The sitting this entry belongs to: the newest upload milestone of the same day within the window, even
    // with another entry (a stage change) logged between the upload and its processing.
    const last = [...items]
      .reverse()
      .find((i): i is TrailUpload => i.kind === "upload" && dayOf(i.from) === dayOf(e.at));
    const joins =
      last !== undefined &&
      new Date(last.from).getTime() - new Date(e.at).getTime() <= SITTING_MS &&
      (e.action === "processing.run" || last.actor === null || last.actor === e.actor);
    let group: TrailUpload;
    if (joins && last) {
      group = last;
    } else {
      group = {
        kind: "upload",
        key: `u${e.seq}`,
        at: e.at,
        from: e.at,
        actor: null,
        actorName: null,
        files: [],
        readOnly: 0,
      };
      items.push(group);
      readIds.set(group.key, new Set());
    }
    group.from = e.at;
    const read = readIds.get(group.key)!;
    if (e.action === "files.uploaded") {
      group.actor ??= e.actor;
      group.actorName ??= e.actor_name;
      files.forEach((id, i) => {
        if (!group.files.some((f) => f.id === id))
          group.files.push({ id, name: names[i] ?? id, read: false });
      });
    } else {
      files.forEach((id) => read.add(id));
    }
    group.files.forEach((f) => (f.read = read.has(f.id)));
    group.readOnly = [...read].filter((id) => !group.files.some((f) => f.id === id)).length;
  });
  const days: TrailDay[] = [];
  for (const item of items) {
    const day = dayOf(item.at);
    if (days[days.length - 1]?.day !== day) days.push({ day, items: [] });
    days[days.length - 1]!.items.push(item);
  }
  return days;
}

export function useCaseTrail(caseId: string, limit: number) {
  return useQuery({
    queryKey: ["case", caseId, "trail", limit],
    queryFn: () => api.caseTrail(caseId, limit),
    refetchInterval: 15_000,
    placeholderData: (previous) => previous,
  });
}

/** The customer messages recorded on the appraisal (their full text, for the trail's details). */
export function useCaseMessages(caseId: string, enabled: boolean) {
  return useQuery({
    queryKey: ["case", caseId, "messages"],
    queryFn: () => api.caseMessages(caseId),
    enabled,
  });
}

/** Record a reminder to the customer; the trail and the messages are read again so it shows at once. */
export function useSendMessage(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: MessageRequest) => api.sendCaseMessage(caseId, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["case", caseId, "trail"] });
      void qc.invalidateQueries({ queryKey: ["case", caseId, "messages"] });
    },
  });
}
