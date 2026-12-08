// Test ids: lap-form (the form and its panels, once the form has loaded), lap-sections (the
// application panel); the panels' own ids are in LapSectionPanel, LapFilesPanel and LapCreatePanel.
import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { toast } from "sonner";
import type { CaseSummary, LapForm } from "@/api/types";
import { api } from "@/api/client";
import { Panel } from "@/components/common/Panel";
import { ErrorState, LoadingBlock } from "@/components/common/States";
import { t } from "@/config/terminology";
import { errorKind } from "@/domain/errors";
import {
  duplicatesIn,
  initialDraft,
  missing,
  refusalIn,
  toPayload,
  useCreateLapCase,
  useLapForm,
  type LapDraft,
} from "@/domain/lap";
import { fromDraft, isPristine, toDraftBody, useSaveLapDraft } from "@/domain/lapDrafts";
import { keepMarks } from "@/domain/lapPrefill";
import { useQueryClient } from "@tanstack/react-query";
import { LapCreatePanel } from "./LapCreatePanel";
import { LapDraftsPanel, LapDraftSave } from "./LapDraftsPanel";
import { LapFilesPanel } from "./LapFilesPanel";
import { LapPrefillPanel } from "./LapPrefillPanel";
import { LapSectionPanel } from "./LapSectionPanel";

/** The two columns of the business banking screen once its message is read. */
const COLUMNS = "grid items-start gap-4 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]";

/** The body of New appraisal for a loan against property, drawn from the engine's form and laid
 * out as the business banking screen: the message, the documents and the saved drafts on the
 * left; the application's fields on the right; under both, what is still needed, Save as draft
 * and Create. */
export function LapIntake() {
  const form = useLapForm();
  if (form.isPending) {
    return (
      <div className={COLUMNS}>
        <LoadingBlock rows={6} />
        <LoadingBlock rows={3} />
      </div>
    );
  }
  if (form.isError) return <ErrorState error={form.error} onRetry={() => void form.refetch()} />;
  return <LapFormBody form={form.data} />;
}

function LapFormBody({ form }: { form: LapForm }) {
  const navigate = useNavigate();
  const create = useCreateLapCase();
  const [draft, setDraft] = useState<LapDraft>(() => initialDraft(form));
  const [duplicates, setDuplicates] = useState<CaseSummary[]>([]);
  const [override, setOverride] = useState(false);
  const [reason, setReason] = useState("");
  const [creating, setCreating] = useState(false);
  // The values put on the form from a pasted message (marked until edited by hand), and the saved
  // draft the form was opened from or last saved as.
  const [marks, setMarks] = useState<ReadonlySet<string>>(new Set());
  const [draftId, setDraftId] = useState<string | null>(null);
  const saveDraft = useSaveLapDraft();
  const queries = useQueryClient();

  /** Every change to the form: a value edited by hand is no longer the message's. */
  const change = (next: LapDraft) => {
    setMarks((m) => keepMarks(m, draft, next));
    setDraft(next);
  };
  const save = () =>
    saveDraft.mutate(
      { body: toDraftBody(form, draft, marks), id: draftId },
      {
        onSuccess: (saved) => {
          setDraftId(saved.id);
          toast.success(t("lap.draft.saved"), { description: t("lap.draft.savedNote") });
        },
      },
    );
  const open = async (id: string) => {
    const saved = await api.lapDraft(id);
    const opened = fromDraft(form, saved);
    setDraft(opened.draft);
    setMarks(opened.marks);
    setDraftId(saved.id);
    setDuplicates([]);
  };

  const needed = missing(form, draft);
  const refusal = refusalIn(create.error, form, draft);
  const otherError = create.error && !refusal && !duplicatesIn(create.error) ? create.error : null;

  async function submit() {
    setCreating(true);
    try {
      const created = await create.mutateAsync(
        toPayload(form, draft, override && reason.trim() ? reason.trim() : null),
      );
      toast.success(t("lap.create.created", { id: created.id }));
      // The draft it was made from is done with: the appraisal now holds the form.
      if (draftId) {
        void api
          .deleteLapDraft(draftId)
          .then(() => queries.invalidateQueries({ queryKey: ["lap", "drafts"] }))
          .catch(() => undefined);
      }
      try {
        await api.uploadFiles(created.id, draft.files);
      } catch (error) {
        toast(t("lap.create.attachmentsLater"), {
          description: t(`state.${errorKind(error)}.description`),
        });
      }
      // Processing has started: the Overview shows it.
      void navigate({ to: "/appraisals/$caseId", params: { caseId: created.id } });
    } catch (error) {
      // A matching appraisal (409) shows as the duplicate warning; a refusal (422) names each
      // value; anything else shows as the designed error state.
      const found = duplicatesIn(error);
      if (found) {
        const known = new Set(duplicates.map((d) => d.id));
        setDuplicates([...duplicates, ...found.filter((d) => !known.has(d.id))]);
        setOverride(false);
      }
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="space-y-4" data-testid="lap-form">
      <div className={COLUMNS}>
        <div className="min-w-0 space-y-4">
          <LapPrefillPanel
            form={form}
            draft={draft}
            onApply={(next, applied) => {
              setDraft(next);
              setMarks((m) => new Set([...keepMarks(m, draft, next), ...applied]));
            }}
          />
          <LapFilesPanel
            files={draft.files}
            onAdd={(files) => setDraft((d) => ({ ...d, files: [...d.files, ...files] }))}
            onRemove={(i) => setDraft((d) => ({ ...d, files: d.files.filter((_, j) => j !== i) }))}
          />
          <LapDraftsPanel
            editing={draftId}
            pristine={isPristine(form, draft)}
            onOpen={(id) =>
              void open(id).catch((error: unknown) =>
                toast.error(error instanceof Error ? error.message : String(error)),
              )
            }
            onDeleted={(id) => {
              if (id === draftId) setDraftId(null);
            }}
          />
        </div>
        <Panel title={t("lap.form.title")} testId="lap-sections">
          {form.sections.map((section) => (
            <LapSectionPanel
              key={section.id}
              form={form}
              section={section}
              draft={draft}
              onChange={change}
              marks={marks}
            />
          ))}
        </Panel>
      </div>
      <LapCreatePanel
        needed={needed}
        duplicates={duplicates}
        override={override}
        reason={reason}
        onOverride={() => setOverride(true)}
        onReason={setReason}
        refusal={refusal}
        error={otherError}
        creating={creating}
        onCreate={() => void submit()}
        draftSave={
          <LapDraftSave
            editing={draftId}
            saving={saveDraft.isPending}
            failed={saveDraft.isError}
            onSave={save}
          />
        }
      />
    </div>
  );
}
