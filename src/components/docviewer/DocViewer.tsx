import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
} from "react";
import { ChevronLeft, ChevronRight, FileText, Maximize2, RotateCw, X } from "lucide-react";
import { Link } from "@tanstack/react-router";
import type { FieldValue } from "@/api/types";
import { ErrorState } from "@/components/common/States";
import { Chip } from "@/components/common/Panel";
import { Skeleton } from "@/components/ui/skeleton";
import { t, tOr } from "@/config/terminology";
import {
  pageGrade,
  pageRange,
  useCaseDocuments,
  useCaseFiles,
  useDocumentTypes,
  useFileFigures,
  usePageImage,
  useRecheckIntegrity,
} from "@/domain/documents";
import { useFeature } from "@/domain/features";
import { marksOf, stateOf } from "@/domain/integrity";
import { IntegrityOverlay } from "@/components/documents/IntegrityOverlay";
import { StateChip } from "@/components/documents/IntegritySummary";
import { confidencePct, effectiveValue, fieldLabel, formatValue } from "@/domain/extraction";
import { GradeChip } from "@/components/documents/chips";
import { cn } from "@/lib/utils";
import { ViewerDecision } from "./ViewerDecision";

// The evidence viewer (F-16): any value, figure or flag opens its source
// page in one click, with the region highlighted where known. The layout is
// the prototype's document viewer; pages are the images the engine renders
// (F-05.6), so no PDF library is needed in the browser.

export type ViewerRequest = {
  caseId: string;
  documentId: string;
  /** Absolute page in the source file; defaults to the document's first page. */
  page?: number;
  /** Normalised [x0, y0, x1, y1], top-left origin. */
  bbox?: [number, number, number, number] | null;
  /** The value being traced, for its confidence and method. */
  field?: FieldValue;
  /** Open with the correction form showing (the row's Correct). */
  correct?: boolean;
  /** Two or more sources shown side by side (F-16.2), for a finding's sides. */
  compare?: CompareSource[];
  /** Every page a figure rests on, to step through: the viewer opens at `index` (the first by
   * default) and offers the rest, each named by its document type and page. */
  set?: EvidenceStop[] | undefined;
  index?: number;
};

type Box = [number, number, number, number];

export type EvidenceStop = {
  documentId: string;
  page: number;
  bbox?: Box | null;
  /** Every region highlighted on the page (`bbox` is the first). */
  boxes?: Box[];
};

const boxesOf = (stop: EvidenceStop): Box[] => stop.boxes ?? (stop.bbox ? [stop.bbox] : []);

export type CompareSource = {
  documentId: string;
  page?: number;
  bbox?: [number, number, number, number] | null;
  /** What this source says, e.g. "Company PAN: AAACK1234F". */
  label: string;
  /** Every page a summed figure rests on (twelve returns, a year of credits), to step through in
   * this pane, each with all its lines highlighted; the pane opens at the first. */
  set?: EvidenceStop[] | undefined;
};

type Ctx = { open: (request: ViewerRequest) => void; close: () => void };

const DocViewerContext = createContext<Ctx | null>(null);

/** The viewer opened at one of the pages a figure rests on, with the others to step to. The same
 * page of a document is offered once, with every region the figure rests on there highlighted. */
export function evidenceRequest(
  caseId: string,
  evidence: readonly {
    document_id: string;
    page: number;
    bbox?: Box | null;
  }[],
  at: { document_id: string; page: number } | undefined = evidence[0],
): ViewerRequest | null {
  const byPage = new Map<string, EvidenceStop>();
  for (const e of evidence) {
    const key = `${e.document_id}:${e.page}`;
    const stop = byPage.get(key) ?? {
      documentId: e.document_id,
      page: e.page,
      bbox: null,
      boxes: [],
    };
    if (e.bbox) {
      stop.bbox = stop.bbox ?? e.bbox;
      stop.boxes!.push(e.bbox);
    }
    byPage.set(key, stop);
  }
  const set = [...byPage.values()];
  const index = Math.max(
    0,
    set.findIndex((s) => s.documentId === at?.document_id && s.page === at?.page),
  );
  const stop = set[index];
  return stop ? { caseId, ...stop, set, index } : null;
}

export function useDocViewer(): Ctx {
  const ctx = useContext(DocViewerContext);
  if (!ctx) throw new Error("useDocViewer must be used inside DocViewerProvider");
  return ctx;
}

export function DocViewerProvider({ children }: { children: ReactNode }) {
  const [request, setRequest] = useState<ViewerRequest | null>(null);
  // Each opening is a new viewer; stepping through its evidence scrolls the same one.
  const [opened, setOpened] = useState(0);
  const close = useCallback(() => setRequest(null), []);
  const open = useCallback((r: ViewerRequest) => {
    setRequest(r);
    setOpened((n) => n + 1);
  }, []);
  const value = useMemo<Ctx>(() => ({ open, close }), [open, close]);

  useEffect(() => {
    if (!request) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [request, close]);

  return (
    <DocViewerContext.Provider value={value}>
      {children}
      {request && (request.compare?.length ?? 0) >= 2 && (
        <ComparePanel caseId={request.caseId} sources={request.compare ?? []} onClose={close} />
      )}
      {request && (request.compare?.length ?? 0) < 2 && (
        <ViewerPanel
          key={opened}
          request={request}
          onClose={close}
          onStep={(index) =>
            setRequest((now) => {
              const stop = now?.set?.[index];
              return now && stop ? { ...now, ...stop, index } : now;
            })
          }
        />
      )}
    </DocViewerContext.Provider>
  );
}

const pageKey = (documentId: string, page: number) => `${documentId}:${page}`;

/** After a step scrolls the column, scrolling is not read as choosing evidence for this long. */
const SETTLE_MS = 400;

/** The figure's evidence, a document type at a time: every page of every document of the type in
 * one column, the pages the figure rests on highlighted, the arrows and the list stepping from one
 * highlighted page to the next and the column scrolling freely between them. */
function ViewerPanel({
  request,
  onClose,
  onStep,
}: {
  request: ViewerRequest;
  onClose: () => void;
  onStep: (index: number) => void;
}) {
  const documents = useCaseDocuments(request.caseId);
  const files = useCaseFiles(request.caseId);
  const types = useDocumentTypes();
  const docOf = (id: string) => documents.data?.find((d) => d.id === id);
  const typeOf = (id: string) => {
    const d = docOf(id);
    return d?.classification?.types.length
      ? d.classification.types.map(types.name).join(" + ")
      : t("document.unclassified");
  };
  // Every page the figure rests on; a single value traced to its page is a set of one.
  const stops: EvidenceStop[] = request.set ?? [
    {
      documentId: request.documentId,
      page: request.page ?? docOf(request.documentId)?.page_from ?? 1,
      bbox: request.bbox ?? null,
    },
  ];
  const index = request.set ? (request.index ?? 0) : 0;
  const groups: { type: string; documents: string[]; stops: number[] }[] = [];
  stops.forEach((s, i) => {
    const type = typeOf(s.documentId);
    let g = groups.find((x) => x.type === type);
    if (!g) groups.push((g = { type, documents: [], stops: [] }));
    if (!g.documents.includes(s.documentId)) g.documents.push(s.documentId);
    g.stops.push(i);
  });
  const group = groups.find((g) => g.stops.includes(index)) ?? groups[0]!;
  const current = stops[index] ?? stops[0]!;
  const stopAt = new Map(
    group.stops.map((i) => [pageKey(stops[i]!.documentId, stops[i]!.page), i]),
  );

  const column = useRef<HTMLDivElement>(null);
  const slots = useRef(new Map<string, HTMLElement>());
  const register = useCallback((key: string, el: HTMLElement | null) => {
    if (el) slots.current.set(key, el);
    else slots.current.delete(key);
  }, []);
  const settledAt = useRef(0);
  const scrolled = useRef(false);
  const [inView, setInView] = useState({ documentId: current.documentId, page: current.page });
  const ready = Boolean(documents.data);

  // A step (the arrows, the list, the opening) brings its page to the top of the column; a step
  // that scrolling made is there already.
  useEffect(() => {
    if (scrolled.current) {
      scrolled.current = false;
      return;
    }
    const el = slots.current.get(pageKey(current.documentId, current.page));
    if (!el || !column.current) return;
    settledAt.current = Date.now();
    column.current.scrollTop = el.offsetTop - 16;
    setInView({ documentId: current.documentId, page: current.page });
  }, [current.documentId, current.page, ready, group.type]);

  // The page at the top of the column is the one in view; reaching a highlighted page by
  // scrolling makes it the evidence shown.
  const onScroll = () => {
    const root = column.current;
    if (!root || Date.now() - settledAt.current < SETTLE_MS) return;
    let top: [string, HTMLElement] | null = null;
    for (const entry of slots.current) {
      if (
        entry[1].offsetTop <= root.scrollTop + 24 &&
        (!top || entry[1].offsetTop > top[1].offsetTop)
      )
        top = entry;
    }
    if (!top) return;
    const [documentId, page] = [
      top[0].slice(0, top[0].lastIndexOf(":")),
      Number(top[0].slice(top[0].lastIndexOf(":") + 1)),
    ];
    if (documentId !== inView.documentId || page !== inView.page) setInView({ documentId, page });
    const i = stopAt.get(top[0]);
    if (i !== undefined && i !== index) {
      scrolled.current = true;
      onStep(i);
    }
  };

  /** Scroll the column to a page (the page buttons, back to the evidence). */
  const goToPage = (documentId: string, p: number) => {
    const el = slots.current.get(pageKey(documentId, p));
    if (!el || !column.current) return;
    settledAt.current = Date.now();
    column.current.scrollTop = el.offsetTop - 16;
    setInView({ documentId, page: p });
  };

  const doc = docOf(inView.documentId);
  const file = files.data?.find((f) => f.id === doc?.file_id);
  const page = inView.page;
  const first = doc?.page_from ?? page;
  const last = doc?.page_to ?? page;
  const grade = doc ? pageGrade(doc, page) : undefined;
  const field = request.field;
  // F-07A: what the file's integrity checks found, drawn on its pages (when the deployment has
  // them switched on, config/app.yaml).
  const integrityOn = useFeature("integrity_checks");
  const found = integrityOn ? file?.integrity : undefined;
  const { marks, pagesReplaced } = useMemo(() => marksOf(found ?? []), [found]);
  const [showMarks, setShowMarks] = useState(true);
  const [showFigures, setShowFigures] = useState(false);
  const [focus, setFocus] = useState<string | null>(null);
  const marksHere = marks.filter((m) => m.page === page);
  const onPage = showMarks ? marksHere : [];
  const figures = useFileFigures(request.caseId, file?.id, showFigures);
  // Kept apart on the page: suspicious marks, what is only in the file's records
  // (metadata observations), and checks that have not run.
  const status = file?.integrity_status;
  const onRecordsOnly = (codes: readonly string[]) =>
    codes.filter((c) => !(found ?? []).find((f) => f.code === c)?.evidence?.some((e) => e.rect));
  const recordsOnly = onRecordsOnly(status?.suspicious ?? []);
  const metadataOnly = onRecordsOnly(status?.informational ?? []);
  const pending = status?.pending ?? [];
  const recheck = useRecheckIntegrity(request.caseId);
  const canRecheck = file?.status === "registered" && pending.length > 0;
  const title = (c: string) => tOr(`fileIntegrity.check.${c}`, c);

  return (
    <div className="fixed inset-0 z-50 flex justify-end" data-testid="evidence-viewer">
      <button
        type="button"
        aria-label={t("viewer.close")}
        onClick={onClose}
        className="absolute inset-0 bg-foreground/25"
      />
      <aside
        className="relative flex h-full w-full max-w-[760px] flex-col border-l border-border bg-surface-muted shadow-2xl"
        role="dialog"
        aria-label={t("viewer.title")}
      >
        <header className="flex items-start gap-3 border-b border-border bg-surface px-4 py-3">
          <div className="mt-0.5 rounded border border-border bg-surface-muted p-1.5">
            <FileText className="h-3.5 w-3.5 text-primary" />
          </div>
          <div className="min-w-0 flex-1">
            <p className="field-label">{t("viewer.title")}</p>
            <p
              className="truncate text-[14px] font-semibold text-foreground"
              data-testid="viewer-type"
            >
              {group.type}
            </p>
            <p
              className="tabular truncate text-[11px] text-muted-foreground"
              data-testid="viewer-file"
            >
              {file?.original_name ?? inView.documentId}
              {doc && ` · ${pageRange(doc)}`}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded border border-border p-1 text-muted-foreground hover:bg-muted"
            aria-label={t("viewer.close")}
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </header>

        <div className="space-y-2 border-b border-border bg-surface px-4 py-2.5">
          {stops.length > 1 && (
            <EvidenceSteps set={stops} index={index} groups={groups} onStep={onStep} />
          )}
          {field && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px]">
              <span className="font-medium text-foreground">{fieldLabel(field.field)}</span>
              <span className="tabular text-foreground" data-testid="viewer-value">
                {formatValue(effectiveValue(field))}
              </span>
              <span className="text-muted-foreground">
                {t("viewer.confidence")}{" "}
                <span className="tabular text-foreground">{confidencePct(field.confidence)}</span>
              </span>
              <span className="text-muted-foreground">
                {t("viewer.method")}{" "}
                <span className="text-foreground">{t(`fieldMethod.${field.method}`)}</span>
              </span>
            </div>
          )}
          {field && <ViewerDecision field={field} correct={request.correct ?? false} />}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => goToPage(inView.documentId, page - 1)}
              disabled={page <= first}
              className="rounded border border-border p-1 text-muted-foreground hover:bg-muted disabled:opacity-40"
              aria-label={t("viewer.previousPage")}
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
            <span className="tabular text-[11.5px] text-muted-foreground" data-testid="viewer-page">
              {first === last
                ? t("viewer.pageOne", { page })
                : t("viewer.pageOf", { page, first, last })}
            </span>
            <button
              type="button"
              onClick={() => goToPage(inView.documentId, page + 1)}
              disabled={page >= last}
              className="rounded border border-border p-1 text-muted-foreground hover:bg-muted disabled:opacity-40"
              aria-label={t("viewer.nextPage")}
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
            {grade && <GradeChip grade={grade} />}
            {stopAt.has(pageKey(inView.documentId, page)) &&
              boxesOf(stops[stopAt.get(pageKey(inView.documentId, page))!]!).length > 0 && (
                <Chip tone="flag">{t("viewer.regionHighlighted")}</Chip>
              )}
            {(inView.documentId !== current.documentId || page !== current.page) && (
              <button
                type="button"
                onClick={() => goToPage(current.documentId, current.page)}
                className="ml-auto text-[11.5px] font-medium text-primary hover:underline"
              >
                {t("viewer.backToEvidence", { page: current.page })}
              </button>
            )}
          </div>
          {integrityOn &&
            file &&
            stateOf(file) !== "not_applicable" &&
            stateOf(file) !== "not_checked" && (
              <div
                className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-border pt-2 text-[11.5px]"
                data-testid="viewer-integrity"
              >
                {file && <StateChip file={file} />}
                <label className="inline-flex cursor-pointer items-center gap-1.5 text-muted-foreground">
                  <input
                    type="checkbox"
                    checked={showMarks}
                    onChange={(e) => setShowMarks(e.target.checked)}
                    className="h-3.5 w-3.5"
                    data-testid="viewer-show-marks"
                  />
                  {t("fileIntegrity.overlay.marks")} ({marksHere.length})
                </label>
                <label className="inline-flex cursor-pointer items-center gap-1.5 text-muted-foreground">
                  <input
                    type="checkbox"
                    checked={showFigures}
                    onChange={(e) => setShowFigures(e.target.checked)}
                    className="h-3.5 w-3.5"
                    data-testid="viewer-show-figures"
                  />
                  {t("fileIntegrity.overlay.figures")}
                </label>
                <Link
                  to="/appraisals/$caseId/files/$fileId/integrity"
                  params={{ caseId: request.caseId, fileId: file.id }}
                  onClick={onClose}
                  className="ml-auto inline-flex items-center gap-1 font-medium text-primary hover:underline"
                >
                  <Maximize2 className="h-3 w-3" />
                  {t("fileIntegrity.view.open")}
                </Link>
                {recordsOnly.length > 0 && (
                  <p
                    className="w-full text-[11px] text-destructive"
                    data-testid="viewer-records-only"
                  >
                    {t("fileIntegrity.overlay.recordsOnly", {
                      checks: recordsOnly.map(title).join(", "),
                    })}
                  </p>
                )}
                {metadataOnly.length > 0 && (
                  <p
                    className="w-full text-[11px] text-flag-foreground"
                    data-testid="viewer-metadata-only"
                  >
                    {t("fileIntegrity.overlay.metadataOnly", {
                      checks: metadataOnly.map(title).join(", "),
                    })}
                  </p>
                )}
                {pending.length > 0 && (
                  <p
                    className="flex w-full flex-wrap items-center gap-2 text-[11px] text-muted-foreground"
                    data-testid="viewer-pending"
                  >
                    {t("fileIntegrity.overlay.pending", { n: pending.length })}
                    {canRecheck && (
                      <button
                        type="button"
                        onClick={() => recheck.mutate(file.id)}
                        disabled={recheck.isPending || recheck.isSuccess}
                        className="inline-flex items-center gap-1 rounded border border-primary/40 px-1.5 py-0.5 font-medium text-primary hover:bg-primary/10 disabled:opacity-60"
                      >
                        <RotateCw
                          className={cn(
                            "h-3 w-3",
                            (recheck.isPending || recheck.isSuccess) && "animate-spin",
                          )}
                        />
                        {t(
                          recheck.isPending || recheck.isSuccess
                            ? "fileIntegrity.rechecking"
                            : "fileIntegrity.summary.runRemaining",
                        )}
                      </button>
                    )}
                  </p>
                )}
                {pagesReplaced.has(page) && (
                  <p className="w-full text-[11px] text-flag-foreground">
                    {t("fileIntegrity.view.pageReplaced")}
                  </p>
                )}
                {showFigures && figures.data && figures.data.length === 0 && (
                  <p className="w-full text-[11px] text-muted-foreground">
                    {t("fileIntegrity.overlay.noFigures")}
                  </p>
                )}
              </div>
            )}
        </div>

        <div
          ref={column}
          onScroll={onScroll}
          className="relative min-h-0 flex-1 space-y-4 overflow-auto bg-surface-muted px-4 py-4"
          data-testid="viewer-column"
        >
          {group.documents.map((documentId) => (
            <DocumentPages
              key={documentId}
              caseId={request.caseId}
              documentId={documentId}
              boxes={(p) =>
                stopAt.has(pageKey(documentId, p))
                  ? boxesOf(stops[stopAt.get(pageKey(documentId, p))!]!)
                  : []
              }
              evidencePages={group.stops
                .filter((i) => stops[i]!.documentId === documentId)
                .map((i) => stops[i]!.page)}
              root={column}
              register={register}
              overlay={(p, fileId) =>
                fileId === file?.id && integrityOn ? (
                  <IntegrityOverlay
                    marks={showMarks ? marks.filter((m) => m.page === p) : []}
                    figures={
                      showFigures ? (figures.data ?? []).filter((f) => f.page === p) : undefined
                    }
                    focus={focus}
                    onPick={(m) => setFocus((k) => (k === m.key ? null : m.key))}
                  />
                ) : null
              }
            />
          ))}
        </div>
        {onPage.length > 0 && (
          <footer
            className="flex flex-wrap items-center gap-x-2 gap-y-1 border-t border-border bg-surface px-4 py-2 text-[11px]"
            data-testid="viewer-mark-dock"
          >
            <span className="font-medium text-foreground">
              {t("fileIntegrity.view.marksOnPage", { n: onPage.length })}
            </span>
            {onPage.map((m) => (
              <button
                key={m.key}
                type="button"
                onClick={() => setFocus((k) => (k === m.key ? null : m.key))}
                className={cn(
                  "rounded px-1.5 py-0.5 text-[10.5px] font-medium",
                  focus === m.key
                    ? "bg-primary text-primary-foreground"
                    : "bg-muted hover:bg-muted/70",
                )}
              >
                {tOr(`fileIntegrity.mark.${m.finding.code}`, m.finding.code)}
              </button>
            ))}
            <span className="ml-auto text-muted-foreground">{t("fileIntegrity.overlay.hint")}</span>
          </footer>
        )}
      </aside>
    </div>
  );
}

/** One document's pages in the viewer's column, under a line naming its file. A document whose
 * page range is not known yet shows the pages the evidence names. */
function DocumentPages({
  caseId,
  documentId,
  boxes,
  evidencePages,
  root,
  register,
  overlay,
}: {
  caseId: string;
  documentId: string;
  boxes: (page: number) => Box[];
  evidencePages: number[];
  root: RefObject<HTMLDivElement | null>;
  register: (key: string, el: HTMLElement | null) => void;
  overlay: (page: number, fileId: string | undefined) => ReactNode;
}) {
  const documents = useCaseDocuments(caseId);
  const files = useCaseFiles(caseId);
  const doc = documents.data?.find((d) => d.id === documentId);
  const file = files.data?.find((f) => f.id === doc?.file_id);
  const pages = doc
    ? Array.from({ length: doc.page_to - doc.page_from + 1 }, (_, i) => doc.page_from + i)
    : [...new Set(evidencePages)].sort((a, b) => a - b);
  return (
    <section className="space-y-3" data-testid="viewer-document" data-document={documentId}>
      <p className="tabular sticky top-[-16px] z-10 -mx-1 truncate rounded bg-surface-muted/95 px-1 py-1 text-[11px] font-medium text-muted-foreground">
        {file?.original_name ?? documentId}
        {doc && ` · ${pageRange(doc)}`}
      </p>
      {pages.map((p) => (
        <ColumnPage
          key={p}
          caseId={caseId}
          documentId={documentId}
          page={p}
          boxes={boxes(p)}
          root={root}
          register={register}
          overlay={overlay(p, file?.id)}
        />
      ))}
    </section>
  );
}

/** A page of the column: drawn once it comes near the part of the column in view. */
function ColumnPage({
  caseId,
  documentId,
  page,
  boxes,
  root,
  register,
  overlay,
}: {
  caseId: string;
  documentId: string;
  page: number;
  boxes: Box[];
  root: RefObject<HTMLDivElement | null>;
  register: (key: string, el: HTMLElement | null) => void;
  overlay: ReactNode;
}) {
  const slot = useRef<HTMLDivElement | null>(null);
  // A highlighted page is drawn at once, so stepping to it lands on the page itself.
  const [near, setNear] = useState(boxes.length > 0);
  const key = pageKey(documentId, page);
  useEffect(() => {
    const el = slot.current;
    if (!el || near) return;
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) setNear(true);
      },
      { root: root.current, rootMargin: "1200px 0px" },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [near, root]);
  return (
    <div
      ref={(el) => {
        slot.current = el;
        register(key, el);
      }}
      data-testid="viewer-page-slot"
      data-page={page}
      data-highlighted={boxes.length > 0 || undefined}
    >
      {near ? (
        <PageImage
          caseId={caseId}
          documentId={documentId}
          page={page}
          bbox={null}
          boxes={boxes}
          overlay={overlay}
        />
      ) : (
        <div className="mx-auto aspect-[1/1.41] w-full max-w-[640px] rounded border border-border bg-white/60" />
      )}
    </div>
  );
}

/** The pages a figure rests on: which is shown, a list with an entry per document type (however
 * many of its documents and pages), and the way to the highlighted page before and after, every
 * one of a type before the next type's. */
function EvidenceSteps({
  set,
  index,
  groups,
  onStep,
}: {
  set: EvidenceStop[];
  index: number;
  groups: { type: string; stops: number[] }[];
  onStep: (index: number) => void;
}) {
  const order = groups.flatMap((g) => g.stops);
  const at = Math.max(0, order.indexOf(index));
  const shown = Math.max(
    0,
    groups.findIndex((g) => g.stops.includes(index)),
  );
  return (
    <div
      className="flex flex-wrap items-center gap-2 rounded border border-primary/20 bg-info-soft/40 px-2.5 py-1.5"
      data-testid="viewer-evidence"
    >
      <span
        className="text-[11.5px] font-medium text-foreground"
        data-testid="viewer-evidence-count"
      >
        {t("viewer.evidenceOf", { n: at + 1, total: order.length })}
      </span>
      <button
        type="button"
        onClick={() => onStep(order[at - 1]!)}
        disabled={at === 0}
        className="rounded border border-border bg-surface p-1 text-muted-foreground hover:bg-muted disabled:opacity-40"
        aria-label={t("viewer.previousEvidence")}
        data-testid="viewer-evidence-previous"
      >
        <ChevronLeft className="h-3.5 w-3.5" />
      </button>
      <select
        value={shown}
        onChange={(e) => onStep(groups[Number(e.target.value)]!.stops[0]!)}
        className="min-w-0 flex-1 rounded border border-border bg-surface px-2 py-1 text-[12px] text-foreground"
        aria-label={t("viewer.chooseEvidence")}
        data-testid="viewer-evidence-select"
      >
        {groups.map((g, n) => (
          <option key={g.type} value={n}>
            {g.stops.length > 1
              ? t("viewer.evidenceTypeOption", { n: n + 1, type: g.type, count: g.stops.length })
              : t("viewer.evidenceOption", {
                  n: n + 1,
                  type: g.type,
                  page: set[g.stops[0]!]!.page,
                })}
          </option>
        ))}
      </select>
      <button
        type="button"
        onClick={() => onStep(order[at + 1]!)}
        disabled={at >= order.length - 1}
        className="rounded border border-border bg-surface p-1 text-muted-foreground hover:bg-muted disabled:opacity-40"
        aria-label={t("viewer.nextEvidence")}
        data-testid="viewer-evidence-next"
      >
        <ChevronRight className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}

/** F-16.2: the sources of a finding side by side, each at its own page. */
function ComparePanel({
  caseId,
  sources,
  onClose,
}: {
  caseId: string;
  sources: CompareSource[];
  onClose: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 flex justify-end" data-testid="evidence-compare">
      <button
        type="button"
        aria-label={t("viewer.close")}
        onClick={onClose}
        className="absolute inset-0 bg-foreground/25"
      />
      <aside
        className="relative flex h-full w-full max-w-[1500px] flex-col border-l border-border bg-surface-muted shadow-2xl"
        role="dialog"
        aria-label={t("viewer.compareTitle")}
      >
        <header className="flex items-center gap-3 border-b border-border bg-surface px-4 py-3">
          <FileText className="h-4 w-4 text-primary" />
          <p className="flex-1 text-[14px] font-semibold text-foreground">
            {t("viewer.compareTitle")}
          </p>
          <button
            type="button"
            onClick={onClose}
            className="rounded border border-border p-1 text-muted-foreground hover:bg-muted"
            aria-label={t("viewer.close")}
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </header>
        <div
          className={cn(
            "grid min-h-0 flex-1 gap-px bg-border",
            sources.length === 2 ? "grid-cols-2" : "grid-cols-2 xl:grid-cols-3",
          )}
        >
          {sources.slice(0, 3).map((source, i) => (
            <ComparePane key={`${source.documentId}-${i}`} caseId={caseId} source={source} />
          ))}
        </div>
      </aside>
    </div>
  );
}

function ComparePane({ caseId, source }: { caseId: string; source: CompareSource }) {
  if ((source.set?.length ?? 0) > 1)
    return <CompareSetPane caseId={caseId} label={source.label} set={source.set!} />;
  return <ComparePagePane caseId={caseId} source={source} />;
}

/** A source that rests on several pages (a sum): one stop at a time, every line on it
 * highlighted, stepping across documents as well as pages. */
function CompareSetPane({
  caseId,
  label,
  set,
}: {
  caseId: string;
  label: string;
  set: EvidenceStop[];
}) {
  const documents = useCaseDocuments(caseId);
  const files = useCaseFiles(caseId);
  const types = useDocumentTypes();
  const [at, setAt] = useState(0);
  const stop = set[Math.min(at, set.length - 1)]!;
  const doc = documents.data?.find((d) => d.id === stop.documentId);
  const file = files.data?.find((f) => f.id === doc?.file_id);
  const typeNames = doc?.classification?.types.length
    ? doc.classification.types.map(types.name).join(" + ")
    : "";
  return (
    <section className="flex min-h-0 flex-col bg-surface-muted" data-testid="compare-pane">
      <div className="space-y-1 border-b border-border bg-surface px-4 py-2.5">
        <p className="text-[12.5px] font-semibold text-foreground">{label}</p>
        <p className="tabular truncate text-[11px] text-muted-foreground">
          {[typeNames, file?.original_name].filter(Boolean).join(" · ")}
        </p>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setAt((n) => Math.max(0, n - 1))}
            disabled={at <= 0}
            className="rounded border border-border p-1 text-muted-foreground hover:bg-muted disabled:opacity-40"
            aria-label={t("viewer.previousEvidence")}
            data-testid="compare-previous"
          >
            <ChevronLeft className="h-3.5 w-3.5" />
          </button>
          <span className="tabular text-[11.5px] text-muted-foreground" data-testid="compare-page">
            {t("viewer.evidenceOf", { n: at + 1, total: set.length })} ·{" "}
            {t("viewer.pageOne", { page: stop.page })}
          </span>
          <button
            type="button"
            onClick={() => setAt((n) => Math.min(set.length - 1, n + 1))}
            disabled={at >= set.length - 1}
            className="rounded border border-border p-1 text-muted-foreground hover:bg-muted disabled:opacity-40"
            aria-label={t("viewer.nextEvidence")}
            data-testid="compare-next"
          >
            <ChevronRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-auto px-3 py-3">
        <PageImage
          caseId={caseId}
          documentId={stop.documentId}
          page={stop.page}
          bbox={stop.bbox ?? null}
          boxes={boxesOf(stop)}
        />
      </div>
    </section>
  );
}

/** A source on one page: the document's pages to turn, the line highlighted on its own. */
function ComparePagePane({ caseId, source }: { caseId: string; source: CompareSource }) {
  const documents = useCaseDocuments(caseId);
  const files = useCaseFiles(caseId);
  const types = useDocumentTypes();
  const doc = documents.data?.find((d) => d.id === source.documentId);
  const file = files.data?.find((f) => f.id === doc?.file_id);
  const first = doc?.page_from ?? source.page ?? 1;
  const last = doc?.page_to ?? source.page ?? 1;
  const evidencePage = source.page ?? first;
  const [page, setPage] = useState(evidencePage);
  const typeNames = doc?.classification?.types.length
    ? doc.classification.types.map(types.name).join(" + ")
    : "";
  return (
    <section className="flex min-h-0 flex-col bg-surface-muted" data-testid="compare-pane">
      <div className="space-y-1 border-b border-border bg-surface px-4 py-2.5">
        <p className="text-[12.5px] font-semibold text-foreground">{source.label}</p>
        <p className="tabular truncate text-[11px] text-muted-foreground">
          {[typeNames, file?.original_name].filter(Boolean).join(" · ")}
        </p>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setPage((n) => Math.max(first, n - 1))}
            disabled={page <= first}
            className="rounded border border-border p-1 text-muted-foreground hover:bg-muted disabled:opacity-40"
            aria-label={t("viewer.previousPage")}
          >
            <ChevronLeft className="h-3.5 w-3.5" />
          </button>
          <span className="tabular text-[11.5px] text-muted-foreground" data-testid="compare-page">
            {first === last
              ? t("viewer.pageOne", { page })
              : t("viewer.pageOf", { page, first, last })}
          </span>
          <button
            type="button"
            onClick={() => setPage((n) => Math.min(last, n + 1))}
            disabled={page >= last}
            className="rounded border border-border p-1 text-muted-foreground hover:bg-muted disabled:opacity-40"
            aria-label={t("viewer.nextPage")}
          >
            <ChevronRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-auto px-3 py-3">
        <PageImage
          caseId={caseId}
          documentId={source.documentId}
          page={page}
          bbox={page === evidencePage ? (source.bbox ?? null) : null}
        />
      </div>
    </section>
  );
}

export function PageImage({
  caseId,
  documentId,
  page,
  bbox,
  boxes,
  overlay,
}: {
  caseId: string;
  documentId: string;
  page: number;
  bbox: Box | null;
  /** Every region to highlight, in place of `bbox`. */
  boxes?: Box[];
  /** Drawn over the page once it has loaded, in the page's own box (F-07A marks). */
  overlay?: ReactNode;
}) {
  const regions = boxes ?? (bbox ? [bbox] : []);
  const image = usePageImage(caseId, documentId, page);
  if (image.isError) return <ErrorState error={image.error} compact />;
  if (!image.url) {
    return (
      <div
        className="mx-auto w-full max-w-[640px]"
        role="status"
        aria-label={t("viewer.rendering")}
      >
        <Skeleton className="aspect-[1/1.41] w-full" />
      </div>
    );
  }
  return (
    <div className="relative mx-auto w-full max-w-[640px]">
      <img
        src={image.url}
        alt={t("viewer.pageAlt", { page })}
        className="block w-full rounded border border-border bg-white shadow-sm"
        data-testid="viewer-image"
      />
      {overlay}
      {regions.map(([x0, y0, x1, y1], i) => (
        <span
          key={i}
          aria-hidden
          data-testid="viewer-bbox"
          className={cn("pointer-events-none absolute rounded-[2px] bg-flag/30 ring-2 ring-flag")}
          style={{
            left: `${x0 * 100}%`,
            top: `${y0 * 100}%`,
            width: `${(x1 - x0) * 100}%`,
            height: `${(y1 - y0) * 100}%`,
          }}
        />
      ))}
    </div>
  );
}
