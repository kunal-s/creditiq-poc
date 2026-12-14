import { useCallback, useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { ChatPanel, type AttachOption, type ChatLabels, type Tone } from "@copilot-ui";
import { useDocViewer } from "@/components/docviewer/DocViewer";
import { useAssistantDock } from "@/components/shell/AssistantDock";
import { t } from "@/config/terminology";
import { useCaseDocuments, useCaseFiles, useDocumentTypes } from "@/domain/documents";
import { sessionToken, useCan } from "@/domain/session";
import { documentGroups, documentSuggestions } from "./assistantDocuments";

// The assistant for the open appraisal: a launcher, and a panel docked beside the page (shell/AssistantDock) so the
// appraisal stays visible and usable while it is open. The panel itself is the reusable one in
// services/copilot/ui; everything it shows is worded here, from the terminology file. It appears only when the
// assistant service's address is configured (VITE_COPILOT_URL).
//
// A user who may read the extracted data (data.read) can ask about one document: the "+" beside the question box
// lists the appraisal's documents by type, then those not identified; the choice is sent as `document_id` in the
// context, so it is a conversation of its own, and a page named in an answer opens the document at that page.
// Test ids (in the panel): copilot-attach, copilot-attach-menu, copilot-attach-option, copilot-attached,
// copilot-page-link, copilot-mark, copilot-answer-action.

const ASSISTANT_URL = import.meta.env["VITE_COPILOT_URL"] as string | undefined;

// How the status words the assistant returns are shown (these are the engine's own values, not text for the user).
const STATUS_TONES: Record<string, Tone> = {
  rejected: "danger",
  exception: "warning",
  in_exception: "warning",
  unclassified: "warning",
  // A figure from a document nobody identified, or one still waiting for review (the assistant's own words).
  "not confirmed": "warning",
};
const MARKS: Record<string, Tone> = { "not confirmed": "warning" };

// An empty conversation shows only the open tab's starting questions: no intro, no note.
function assistantLabels(): ChatLabels {
  return {
    title: t("assistant.title"),
    placeholder: t("assistant.placeholder"),
    send: t("assistant.send"),
    newConversation: t("assistant.newConversation"),
    close: t("assistant.close"),
    copy: t("assistant.copy"),
    copied: t("assistant.copied"),
    hint: t("assistant.hint"),
    startingActions: t("assistant.startingActions"),
    thinking: t("assistant.thinking"),
    sources: t("assistant.sources"),
    attach: {
      open: t("assistant.attach.open"),
      title: t("assistant.attach.title"),
      remove: t("assistant.attach.remove"),
      empty: t("assistant.attach.empty"),
      chosen: t("assistant.attach.chosen"),
    },
    openPage: t("assistant.openPage"),
    values: {
      "not confirmed": t("assistant.notConfirmed"),
      confirmed: t("assistant.confirmed"),
    },
    charts: {
      titles: {
        flows: t("assistant.chart.flows"),
        balance: t("assistant.chart.balance"),
        change: t("assistant.chart.change"),
        ratio: t("assistant.chart.ratio"),
      },
      description: t("assistant.chart.description"),
    },
    columns: {
      document: t("assistant.column.document"),
      status: t("assistant.column.status"),
      reason: t("assistant.column.reason"),
      rule: t("assistant.column.rule"),
      period: t("assistant.column.period"),
      inputs: t("assistant.column.inputs"),
      working: t("assistant.column.working"),
      value: t("assistant.column.value"),
      label: t("assistant.column.label"),
      amount: t("assistant.column.amount"),
      page: t("assistant.column.page"),
      month: t("assistant.column.month"),
      credits: t("assistant.column.credits"),
      debits: t("assistant.column.debits"),
      closing_balance: t("assistant.column.closing_balance"),
      returned_cheques: t("assistant.column.returned_cheques"),
      earlier: t("assistant.column.earlier"),
      later: t("assistant.column.later"),
      change: t("assistant.column.change"),
      change_percent: t("assistant.column.change_percent"),
    },
    action: {
      fields: {
        to: t("assistant.action.field.to"),
        subject: t("assistant.action.field.subject"),
        body: t("assistant.action.field.body"),
      },
      confirm: t("assistant.action.confirm"),
      cancel: t("assistant.action.cancel"),
      working: t("assistant.action.working"),
    },
    errors: {
      signedOut: t("assistant.error.signedOut"),
      unavailable: t("assistant.error.unavailable"),
      network: t("assistant.error.network"),
      tooLong: t("assistant.error.tooLong"),
      notDone: t("assistant.error.notDone"),
    },
  };
}

// The starting questions follow the open tab: the document questions on Files, the ratios on Financials and Policy.
// Other tabs offer none; any question can still be typed. The ratios need the financials (output.read).
const DOCUMENT_SUGGESTIONS = ["suggestionRejected", "suggestionProblems", "suggestionDraft"];
const RATIO_SUGGESTIONS = [
  "suggestionRatio",
  "suggestionDebtEbitda",
  "suggestionRoe",
  "suggestionReceivableDays",
];

// With one document chosen, whatever the tab, the questions for its kind of document
// (assistantDocuments.documentSuggestions).
function suggestionKeys(page: string | undefined, readsFinancials: boolean): string[] {
  if (page === "documents") return DOCUMENT_SUGGESTIONS;
  if (page === "policy" && readsFinancials) return RATIO_SUGGESTIONS;
  return [];
}

export function CaseAssistant({
  caseId,
  borrower,
  page,
}: {
  caseId: string;
  borrower: string;
  /** The open tab's key (nav.ts CASE_TABS), which decides the starting questions. */
  page?: string | undefined;
}) {
  const allowed = useCan("case.read");
  const readsFinancials = useCan("output.read"); // the ratios are worked out from the spread, which needs it
  const readsDocuments = useCan("data.read"); // a document's content is the extracted data's permission
  const dock = useAssistantDock();
  const viewer = useDocViewer();
  const labels = useMemo(() => assistantLabels(), []);

  // The one document asked about, if any: kept while the appraisal is open, from tab to tab.
  const [chosen, setChosen] = useState<AttachOption | null>(null);
  useEffect(() => setChosen(null), [caseId]);
  const documents = useCaseDocuments(caseId);
  const files = useCaseFiles(caseId);
  const types = useDocumentTypes();
  const groups = useMemo(
    () => documentGroups(documents.data ?? [], files.data ?? [], types.name),
    [documents.data, files.data, types.name],
  );
  const documentId = chosen?.id;
  const context = useMemo<Record<string, string>>(
    () => (documentId ? { case_id: caseId, document_id: documentId } : { case_id: caseId }),
    [caseId, documentId],
  );
  const openPage = useCallback(
    (at: number) => {
      if (documentId) viewer.open({ caseId, documentId, page: at });
    },
    [viewer, caseId, documentId],
  );
  const attach = useMemo(
    () => (readsDocuments ? { groups, selected: chosen, onSelect: setChosen } : undefined),
    [readsDocuments, groups, chosen],
  );

  const chosenTypes = useMemo(
    () => documents.data?.find((d) => d.id === documentId)?.classification?.types ?? [],
    [documents.data, documentId],
  );
  const suggestions = useMemo(
    () =>
      documentId
        ? documentSuggestions(chosenTypes)
        : suggestionKeys(page, readsFinancials).map((key) => t(`assistant.${key}`)),
    [page, readsFinancials, documentId, chosenTypes],
  );
  const enabled = Boolean(ASSISTANT_URL) && allowed && dock !== null;
  const setAvailable = dock?.setAvailable;
  useEffect(() => {
    if (!enabled || !setAvailable) return;
    setAvailable(true);
    return () => setAvailable(false);
  }, [enabled, setAvailable]);

  // The panel stays mounted once opened, so closing it keeps the conversation and what was typed.
  const [opened, setOpened] = useState(false);
  const open = dock?.open ?? false;
  useEffect(() => {
    if (open) setOpened(true);
  }, [open]);

  if (!enabled || !ASSISTANT_URL || !dock) return null;
  return (
    <>
      {dock.node &&
        opened &&
        createPortal(
          <ChatPanel
            endpoint={ASSISTANT_URL}
            getToken={sessionToken}
            context={context}
            labels={labels}
            suggestions={suggestions}
            storageKey="creditiq.assistant"
            contextLabel={t("assistant.context", { borrower, id: caseId })}
            tones={STATUS_TONES}
            marks={MARKS}
            {...(attach ? { attach } : {})}
            {...(documentId ? { onPage: openPage } : {})}
            answerAction={t("assistant.draftFromAnswer")}
            onClose={() => dock.setOpen(false)}
            autoFocus={open}
          />,
          dock.node,
        )}
    </>
  );
}
