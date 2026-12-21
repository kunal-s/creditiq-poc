import { t } from "@/config/terminology";

/** Accepted on the picker; the engine decides the true type from content (F-05.3). */
export const ACCEPT =
  ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv,.docx,.zip,application/pdf,image/*,application/zip";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { api } from "@/api/client";
import type {
  CaseDocumentType,
  DocumentStatus,
  DocumentTypeDef,
  NewCaseDocumentType,
  NewCaseTypeMapping,
  FileRecord,
  Grade,
  LogicalDocument,
  UserDocumentType,
} from "@/api/types";

/** Statuses a document may still leave without a person acting (FRD §7). */
const IN_PROGRESS: ReadonlySet<DocumentStatus> = new Set([
  "received",
  "graded",
  "split",
  "classified",
  "extracted",
]);

export function isDocumentInProgress(doc: LogicalDocument): boolean {
  return IN_PROGRESS.has(doc.status);
}

const POLL_MS = 3000;

/** A registered file whose documents have not appeared yet is still being read. */
function pending(files: FileRecord[] | undefined, docs: LogicalDocument[] | undefined): boolean {
  if (docs?.some((d) => isDocumentInProgress(d) || d.type_change?.state === "reading")) return true;
  if (!files || !docs) return false;
  const withDocs = new Set(docs.map((d) => d.file_id));
  return files.some((f) => f.status === "registered" && !withDocs.has(f.id));
}

/** Files and logical documents for a case, polled while any is non-final (F-02.2). */
export function useCaseRegister(caseId: string) {
  const client = useQueryClient();
  const files = useQuery({
    queryKey: ["cases", caseId, "files"],
    queryFn: () => api.caseFiles(caseId),
    refetchInterval: () =>
      pending(
        client.getQueryData<FileRecord[]>(["cases", caseId, "files"]),
        client.getQueryData<LogicalDocument[]>(["cases", caseId, "documents"]),
      )
        ? POLL_MS
        : false,
  });
  const documents = useQuery({
    queryKey: ["cases", caseId, "documents"],
    queryFn: () => api.caseDocuments(caseId),
    refetchInterval: () =>
      pending(
        client.getQueryData<FileRecord[]>(["cases", caseId, "files"]),
        client.getQueryData<LogicalDocument[]>(["cases", caseId, "documents"]),
      )
        ? POLL_MS
        : false,
  });
  return { files, documents, polling: pending(files.data, documents.data) };
}

export function useCaseDocuments(caseId: string) {
  return useQuery({
    queryKey: ["cases", caseId, "documents"],
    queryFn: () => api.caseDocuments(caseId),
  });
}

export function useCaseFiles(caseId: string) {
  return useQuery({ queryKey: ["cases", caseId, "files"], queryFn: () => api.caseFiles(caseId) });
}

/** F-05: upload single files, several files or ZIP archives. */
export function useUpload(caseId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (files: File[]) => api.uploadFiles(caseId, files),
    onSettled: () => {
      void client.invalidateQueries({ queryKey: ["cases", caseId] });
    },
  });
}

/** The published closed list of document types (F-09.1). */
/** The published closed list. Inside an appraisal, `name` also knows the types made for it
 * (F-09.8), so a document of such a type reads by the name the person gave it; `data` stays the
 * published list and `caseTypes` holds the appraisal's own. */
export function useDocumentTypes() {
  const query = useQuery({
    queryKey: ["config", "document-types"],
    queryFn: api.documentTypes,
    staleTime: Infinity,
  });
  // The loan against property types not published yet (a file marked as one by hand). Read from
  // the cache only: the case workspace loads them for a loan against property case, so another
  // product's screens never ask for them.
  const lapTypes = useQuery({
    queryKey: ["lap", "document-types"],
    queryFn: api.lapDocumentTypes,
    enabled: false,
    staleTime: Infinity,
  });
  const { caseId } = useParams({ strict: false }) as { caseId?: string };
  const own = useCaseDocumentTypes(caseId ?? "");
  const byId = useCallback(
    (id: string): DocumentTypeDef | undefined => query.data?.types.find((d) => d.id === id),
    [query.data],
  );
  const name = useCallback(
    (id: string) =>
      byId(id)?.name ??
      own.data?.find((c) => c.id === id)?.name ??
      lapTypes.data?.find((d) => d.id === id)?.name ??
      // The cross-checks' one source for every document of a type made on the appraisal (F-19.10).
      (id === "case_documents" ? t("caseType.source") : id.replace(/_/g, " ")),
    [byId, own.data, lapTypes.data],
  );
  return { ...query, byId, name, caseTypes: own.data ?? [] };
}

/** Whether a type id names a type made for an appraisal, not one of the published list. */
export function isCaseType(typeId: string | undefined): boolean {
  return Boolean(typeId?.startsWith("CDT-"));
}

/** The document types made for this appraisal (F-09.8), oldest first. */
export function useCaseDocumentTypes(caseId: string) {
  return useQuery({
    queryKey: ["cases", caseId, "document-types"],
    queryFn: () => api.caseDocumentTypes(caseId),
    enabled: Boolean(caseId),
  });
}

/** Set the types a document's pages are read as: the engine records it and reads the pages again as each type
 * added, in a document of its own; a type taken off is set aside. */
export function useSetDocumentTypes(caseId: string, documentId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ typeIds, reason }: { typeIds: string[]; reason: string }) =>
      api.setDocumentTypes(caseId, documentId, typeIds, reason),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["cases", caseId] }),
  });
}

/** The most types one set of pages is read as (the engine's limit). */
export const MAX_DOCUMENT_TYPES = 5;

/** The page numbers a document was read from. */
function pageKey(d: LogicalDocument): string {
  const nos = d.pages.length
    ? d.pages.map((p) => p.n)
    : Array.from({ length: d.page_to - d.page_from + 1 }, (_, i) => d.page_from + i);
  return [...new Set(nos)].sort((a, b) => a - b).join(",");
}

/** A file's documents, those read from the same pages together: one per type the pages were read as, shown as one.
 * A document set aside or held as a duplicate stays on its own. Order is kept, by each group's first document. */
export function groupBySamePages(documents: LogicalDocument[]): LogicalDocument[][] {
  const groups: LogicalDocument[][] = [];
  const byKey = new Map<string, LogicalDocument[]>();
  for (const d of documents) {
    if (d.status === "superseded" || d.status === "duplicate") {
      groups.push([d]);
      continue;
    }
    const key = pageKey(d);
    const group = byKey.get(key);
    if (group) group.push(d);
    else {
      const fresh = [d];
      byKey.set(key, fresh);
      groups.push(fresh);
    }
  }
  return groups;
}

/** Set the period a document covers: the engine records it, with what was there before, and runs the checks again. */
export function useSetDocumentPeriod(caseId: string, documentId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ start, end, reason }: { start: string; end: string; reason: string }) =>
      api.setDocumentPeriod(caseId, documentId, start, end, reason),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["cases", caseId] }),
  });
}

/** Whether a query key holds user-defined document types (one appraisal's or all of them). */
const isUserTypesKey = (key: readonly unknown[]) =>
  key[0] === "user-document-types" || (key[0] === "cases" && key[2] === "user-document-types");

/** Make a type for this appraisal; the engine records who made it and when, and saves it for every
 * appraisal of the product too (F-09.11), so the user-defined types are read again. */
export function useMakeCaseDocumentType(caseId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: NewCaseDocumentType) => api.makeCaseDocumentType(caseId, body),
    onSuccess: (made) => {
      client.setQueryData<CaseDocumentType[]>(["cases", caseId, "document-types"], (old) => [
        ...(old ?? []),
        made,
      ]);
      void client.invalidateQueries({ predicate: (query) => isUserTypesKey(query.queryKey) });
    },
  });
}

/** A type name as the engine compares names: spaces collapsed, case ignored (F-09.11). */
export function foldTypeName(name: string): string {
  return name.trim().replace(/\s+/g, " ").toLowerCase();
}

/** The user-defined types to offer on a row: those the appraisal has no type of the same name
 * for (that one is offered as the appraisal's own). */
export function offeredUserTypes(
  saved: UserDocumentType[],
  caseTypes: CaseDocumentType[],
): UserDocumentType[] {
  const own = new Set(caseTypes.map((c) => foldTypeName(c.name)));
  return saved.filter((s) => !own.has(foldTypeName(s.name)));
}

/** The user-defined document types of this appraisal's product (F-09.11). */
export function useUserDocumentTypes(caseId: string) {
  return useQuery({
    queryKey: ["cases", caseId, "user-document-types"],
    queryFn: () => api.caseUserDocumentTypes(caseId),
    enabled: Boolean(caseId),
  });
}

/** Every user-defined document type, of every product (Administration). */
export function useAllUserDocumentTypes() {
  return useQuery({
    queryKey: ["user-document-types"],
    queryFn: () => api.userDocumentTypes(),
  });
}

/** Take a user-defined type onto this appraisal: the engine makes the appraisal's own type from it
 * (or returns the one of that name it has), which is then assigned like any case type. */
export function useUseUserDocumentType(caseId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (typeId: string) => api.takeUserDocumentType(caseId, typeId),
    onSuccess: (made) =>
      client.setQueryData<CaseDocumentType[]>(["cases", caseId, "document-types"], (old) =>
        old?.some((c) => c.id === made.id) ? old : [...(old ?? []), made],
      ),
  });
}

/** Map a case document type to a checklist item (F-09.9). */
export function useMapCaseDocumentType(caseId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ typeId, ...body }: NewCaseTypeMapping & { typeId: string }) =>
      api.mapCaseDocumentType(caseId, typeId, body),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["cases", caseId] });
      void client.invalidateQueries({ queryKey: ["review"] });
    },
  });
}

/** Rendered page image as an object URL, fetched with the session token. */
export function usePageImage(caseId: string, documentId: string, page: number) {
  const query = useQuery({
    queryKey: ["cases", caseId, "documents", documentId, "pages", page],
    queryFn: () => api.pageImage(caseId, documentId, page),
    staleTime: Infinity,
  });
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!query.data) {
      setUrl(null);
      return;
    }
    const next = URL.createObjectURL(query.data);
    setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [query.data]);
  return { ...query, url };
}

/** A received file's page as an object URL, for its integrity view. */
export function useFilePageImage(caseId: string, fileId: string, page: number) {
  const query = useQuery({
    queryKey: ["cases", caseId, "files", fileId, "pages", page],
    queryFn: () => api.filePageImage(caseId, fileId, page),
    staleTime: Infinity,
  });
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!query.data) {
      setUrl(null);
      return;
    }
    const next = URL.createObjectURL(query.data);
    setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [query.data]);
  return { ...query, url };
}

/** Worst grade first. */
export const GRADE_ORDER: Record<Grade, number> = { U: 0, C: 1, B: 2, A: 3 };

export function pageGrade(doc: LogicalDocument, page: number): Grade | undefined {
  return doc.pages.find((p) => p.n === page)?.grade;
}

/** A document's pages as a person writes them: "p3", "p3–8", or for a part found inside a file whose
 * pages are not contiguous, "p2, 5–6". The page list is used when the document carries one. */
export function pageRange(
  doc: Pick<LogicalDocument, "page_from" | "page_to"> & { pages?: { n: number }[] },
): string {
  const nos = [...new Set((doc.pages ?? []).map((p) => p.n))].sort((a, b) => a - b);
  if (nos.length === 0 || nos.length === doc.page_to - doc.page_from + 1) {
    return doc.page_from === doc.page_to ? `p${doc.page_from}` : `p${doc.page_from}–${doc.page_to}`;
  }
  const runs: string[] = [];
  for (let i = 0; i < nos.length;) {
    let j = i;
    while (j + 1 < nos.length && nos[j + 1] === nos[j]! + 1) j++;
    runs.push(i === j ? `${nos[i]}` : `${nos[i]}–${nos[j]}`);
    i = j + 1;
  }
  return `p${runs.join(", ")}`;
}

export function formatBytes(n: number): string {
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  if (n >= 1024) return `${Math.round(n / 1024)} KB`;
  return `${n} B`;
}

export type TreeFolder = {
  kind: "folder";
  name: string;
  path: string;
  children: TreeNode[];
};
export type TreeFile = {
  kind: "file";
  file: FileRecord;
  documents: LogicalDocument[];
};
export type TreeNode = TreeFolder | TreeFile;

/**
 * The files of a case as a tree (F-05.5): archive members sit under their
 * archive and folders, from `archive_path`; loose files at the top level.
 */
export function buildFileTree(files: FileRecord[], documents: LogicalDocument[]): TreeNode[] {
  const root: TreeFolder = { kind: "folder", name: "", path: "", children: [] };
  const docsByFile = new Map<string, LogicalDocument[]>();
  for (const d of documents) {
    const list = docsByFile.get(d.file_id) ?? [];
    list.push(d);
    docsByFile.set(d.file_id, list);
  }
  for (const file of files) {
    const segments = (file.archive_path ?? "").split("/").filter(Boolean);
    // The path may end with the member's own name; the leaf shows it anyway.
    if (segments.length > 0 && segments[segments.length - 1] === file.original_name) {
      segments.pop();
    }
    let folder = root;
    let path = "";
    for (const segment of segments) {
      path = path ? `${path}/${segment}` : segment;
      let next = folder.children.find(
        (c): c is TreeFolder => c.kind === "folder" && c.name === segment,
      );
      if (!next) {
        next = { kind: "folder", name: segment, path, children: [] };
        folder.children.push(next);
      }
      folder = next;
    }
    const docs = (docsByFile.get(file.id) ?? []).sort((a, b) => a.page_from - b.page_from);
    folder.children.push({ kind: "file", file, documents: docs });
  }
  return root.children;
}

export function countFiles(nodes: TreeNode[]): number {
  return nodes.reduce((n, node) => n + (node.kind === "file" ? 1 : countFiles(node.children)), 0);
}

/** The steps a document passes through in stage 1 and 2 (FRD §5, §7). */
export const DOC_STEPS = ["received", "quality", "split", "classified", "extracted"] as const;
export type DocStep = (typeof DOC_STEPS)[number];
export type StepState = "running" | "attention" | "done" | "off";

/**
 * Where a document is on its track: how many steps are complete, and the
 * state of the step after them. A registered file with no documents yet is
 * still being received (`doc` undefined).
 */
export function docTrack(doc: LogicalDocument | undefined): { done: number; state: StepState } {
  if (!doc) return { done: 0, state: "running" };
  switch (doc.status) {
    case "received":
      return { done: 1, state: "running" };
    case "graded":
      return { done: 2, state: "running" };
    case "split":
      return { done: 3, state: "running" };
    case "classified":
    case "extracted":
      return { done: 4, state: "running" };
    case "accepted":
      return { done: 5, state: "done" };
    case "in_review":
      return { done: 4, state: "attention" };
    case "unclassified":
      return { done: 3, state: "attention" };
    case "in_exception":
      return { done: 1, state: "attention" };
    case "superseded":
    case "duplicate":
      return { done: 0, state: "off" };
  }
}

/** Filter a file tree to the documents that pass; files and folders left
 * empty are dropped. Files without documents pass through `keepFile`. */
/** The sections of the Files page: what needs a person, what is still being
 * read, and what is ready and needs nothing. */
export type FileGroup = "attention" | "reading" | "ready";
export const FILE_GROUPS: FileGroup[] = ["attention", "reading", "ready"];

/** Which section a file belongs in. A person is needed when the file could not
 * be read or was refused, its checks found something, or one of its documents
 * waits on someone (`docNeeds`). */
export function fileGroup(
  node: TreeFile,
  docNeeds: (doc: LogicalDocument) => boolean,
  integrityNeeds: (file: FileRecord) => boolean,
): FileGroup {
  const { file, documents } = node;
  if (
    file.status === "exception" ||
    file.status === "rejected" ||
    integrityNeeds(file) ||
    documents.some(docNeeds)
  )
    return "attention";
  if (
    file.status === "registered" &&
    (documents.length === 0 || documents.some(isDocumentInProgress))
  )
    return "reading";
  return "ready";
}

/** The tree split into its sections, each keeping the folders its files sit in. */
export function partitionTree(
  nodes: TreeNode[],
  groupOf: (file: TreeFile) => FileGroup,
): Record<FileGroup, TreeNode[]> {
  const out: Record<FileGroup, TreeNode[]> = { attention: [], reading: [], ready: [] };
  for (const node of nodes) {
    if (node.kind === "folder") {
      const inner = partitionTree(node.children, groupOf);
      for (const g of FILE_GROUPS)
        if (inner[g].length > 0) out[g].push({ ...node, children: inner[g] });
    } else {
      out[groupOf(node)].push(node);
    }
  }
  return out;
}

export function filterTree(
  nodes: TreeNode[],
  keep: (doc: LogicalDocument) => boolean,
  keepFile: (file: FileRecord) => boolean,
): TreeNode[] {
  const out: TreeNode[] = [];
  for (const node of nodes) {
    if (node.kind === "folder") {
      const children = filterTree(node.children, keep, keepFile);
      if (children.length > 0) out.push({ ...node, children });
    } else if (node.documents.length === 0) {
      if (keepFile(node.file)) out.push(node);
    } else {
      const documents = node.documents.filter(keep);
      if (documents.length > 0) out.push({ ...node, documents });
    }
  }
  return out;
}

const SIGNAL = /^(\S+) (required|supporting|contrary): /;

/**
 * Classification signals in words: the sidecar reports each matched pattern
 * as "<type> <required|supporting|contrary>: <pattern>". The patterns are
 * configuration, not something a reader needs, so they are counted per type.
 * Any other signal is shown as given.
 */
export function summariseSignals(
  signals: string[],
  typeName: (id: string) => string,
): { type: string; required: number; supporting: number; contrary: number }[] | string[] {
  const counts = new Map<string, { required: number; supporting: number; contrary: number }>();
  const other: string[] = [];
  for (const signal of signals) {
    const m = SIGNAL.exec(signal);
    if (!m) {
      other.push(signal);
      continue;
    }
    const entry = counts.get(m[1]!) ?? { required: 0, supporting: 0, contrary: 0 };
    entry[m[2] as "required" | "supporting" | "contrary"] += 1;
    counts.set(m[1]!, entry);
  }
  if (counts.size === 0) return other;
  return [...counts].map(([id, c]) => ({ type: typeName(id), ...c }));
}

/** The part of an instance key a person recognises (a year, a month, a
 * name). The generic kinds the service uses to group instances are not. */
const GENERIC_INSTANCE_KEYS = new Set(["none", "person", "year", "property", "period", "account"]);

export function instanceLabel(key: string | null | undefined): string | undefined {
  // A key made of several parts ("Jan-Mar | 2025-26") reads with a dot between them.
  return key && !GENERIC_INSTANCE_KEYS.has(key)
    ? key
        .split("|")
        .map((x) => x.trim())
        .join(" · ")
    : undefined;
}

/** Run a file's integrity checks again (F-07A). The checks run as a job, so the file is
 * fetched again a few times while they do. */
export function useRecheckIntegrity(caseId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (fileId: string) => api.recheckIntegrity(caseId, fileId),
    onSuccess: () => {
      for (const ms of [2000, 5000, 9000, 15000, 25000])
        setTimeout(() => void client.invalidateQueries({ queryKey: ["cases", caseId] }), ms);
    },
  });
}

/** Record a person's conclusion on a file's integrity (F-07A). */
export function useReviewIntegrity(caseId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (v: {
      fileId: string;
      decision: "genuine" | "altered" | "unclear" | "not_completed";
      reason: string;
    }) => api.reviewIntegrity(caseId, v.fileId, { decision: v.decision, reason: v.reason }),
    onSettled: () => {
      void client.invalidateQueries({ queryKey: ["cases", caseId] });
      void client.invalidateQueries({ queryKey: ["review"] });
    },
  });
}

/** Send a file in exception through processing again (its row's "Read again"). */
export function useReadAgain(caseId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (fileId: string) => api.readFileAgain(caseId, fileId),
    onSettled: () => {
      void client.invalidateQueries({ queryKey: ["cases", caseId] });
    },
  });
}

/** Take a file off the case (its row's "Remove"); the same content may then be uploaded again. */
export function useRemoveFile(caseId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (fileId: string) => api.removeFile(caseId, fileId),
    onSettled: () => {
      void client.invalidateQueries({ queryKey: ["cases", caseId] });
      void client.invalidateQueries({ queryKey: ["review"] });
    },
  });
}

/** Put a new upload in a file's place (its row's "Replace"). */
export function useReplaceFile(caseId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ fileId, files }: { fileId: string; files: File[] }) =>
      api.replaceFile(caseId, fileId, files),
    onSettled: () => {
      void client.invalidateQueries({ queryKey: ["cases", caseId] });
      void client.invalidateQueries({ queryKey: ["review"] });
    },
  });
}

/** Every figure the integrity page checks read in a file, fetched when first asked for. */
export function useFileFigures(caseId: string, fileId: string | undefined, enabled: boolean) {
  return useQuery({
    queryKey: ["cases", caseId, "files", fileId, "figures"],
    queryFn: () => api.fileFigures(caseId, fileId!),
    enabled: enabled && Boolean(fileId),
    staleTime: Infinity,
  });
}

/** Changes of type already announced as read: a row set aside by its own change says it once, not again. */
const announced = new Set<string>();

/** Says once, when a change of type to these documents' pages has been read to the end (the engine's `type_change`
 * goes away), what the pages are now read as. A change that could not be read stays on the row instead. */
export function useTypeChangeDone(group: LogicalDocument[]) {
  const types = useDocumentTypes();
  const reading = group.find((d) => d.type_change?.state === "reading")?.type_change ?? null;
  const failed = group.some((d) => d.type_change?.state === "failed");
  const last = useRef(reading);
  useEffect(() => {
    const before = last.current;
    last.current = reading;
    if (!before || reading || failed || announced.has(before.job_id)) return;
    announced.add(before.job_id);
    toast.success(
      t("validation.documentTypes.done", { types: before.types.map(types.name).join(" + ") }),
    );
  }, [reading, failed, types]);
}
