import { useState } from "react";
import { Plus, X } from "lucide-react";
import { toast } from "sonner";
import type { CaseDocumentType, LogicalDocument, ReviewItem, UserDocumentType } from "@/api/types";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { t } from "@/config/terminology";
import { useCase, useLabels } from "@/domain/cases";
import { useChecklist, useTaxonomy } from "@/domain/checklist";
import {
  foldTypeName,
  useMakeCaseDocumentType,
  useMapCaseDocumentType,
  useUseUserDocumentType,
  useUserDocumentTypes,
} from "@/domain/documents";
import { refusal } from "@/domain/errors";
import { useDecideReview } from "@/domain/review";

const inputClass =
  "mt-1 h-9 w-full min-w-0 rounded border border-border bg-surface px-2.5 text-[13px] text-foreground outline-none focus:border-primary/60 focus:ring-1 focus:ring-ring";

type Row = { key: number; name: string; hint: string };

/**
 * A document type made for one appraisal when no published type fits an
 * unclassified document (F-09.8): its name, what it is, and optionally the
 * fields to read. With no field named, the key fields are proposed from the
 * document and each waits in the review queue (F-15.8, F-17.7). It may be
 * set to count toward a checklist item that one document satisfies; a
 * mandatory item waits for a Credit Manager (F-09.9). The engine also saves
 * the type for every appraisal of the product as it makes it, with no step of
 * the person's; a name already saved is offered to use instead (F-09.11).
 * Every step is the engine's record: the type, its assignment, the mapping and
 * the saved type.
 *
 * Test ids: new-type-dialog, new-type-name, new-type-about, new-type-field,
 * new-type-hint, new-type-add-field, new-type-also-saved, new-type-counts,
 * new-type-reason, new-type-saved-match, new-type-use-saved, new-type-create.
 */
export function NewCaseTypeDialog({
  doc,
  item,
  onClose,
}: {
  doc: LogicalDocument;
  item: ReviewItem;
  onClose: () => void;
}) {
  const make = useMakeCaseDocumentType(doc.case_id);
  const decide = useDecideReview();
  const map = useMapCaseDocumentType(doc.case_id);
  const take = useUseUserDocumentType(doc.case_id);
  const saved = useUserDocumentTypes(doc.case_id);
  const kase = useCase(doc.case_id);
  const labels = useLabels();
  const checklist = useChecklist(doc.case_id);
  const taxonomy = useTaxonomy();
  const [name, setName] = useState("");
  const [about, setAbout] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  const [next, setNext] = useState(1);
  const [itemId, setItemId] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  // Only an item one document satisfies can take a type made here: the others are checked by
  // years, periods, accounts or parties, which only a published type's fields give.
  const coverage = new Map((taxonomy.data?.items ?? []).map((i) => [i.id, i.coverage]));
  const items = (checklist.data?.items ?? []).filter(
    (i) => coverage.has(i.item_id) && !coverage.get(i.item_id) && i.status !== "satisfied",
  );
  const chosen = items.find((i) => i.item_id === itemId);
  const named = rows.filter((r) => r.name.trim());
  const busy = make.isPending || decide.isPending || map.isPending || take.isPending;
  const ready = name.trim().length > 0 && (!chosen?.blocking || reason.trim().length > 0) && !busy;
  // A name saved already for the product is offered to use instead of being saved twice.
  const match = name.trim()
    ? (saved.data ?? []).find((s) => foldTypeName(s.name) === foldTypeName(name))
    : undefined;
  const product = kase.data?.product ? labels.product(kase.data.product).toLowerCase() : null;

  const assign = async (made: CaseDocumentType) => {
    await decide.mutateAsync({
      id: item.id,
      body: { decision: "assign", value: made.id, reason: null },
    });
    toast.success(t("caseType.created", { type: made.name }));
  };

  const submit = async () => {
    setError(null);
    try {
      const made = await make.mutateAsync({
        name: name.trim(),
        description: about.trim() || null,
        fields: named.map((r) => ({ name: r.name.trim(), hint: r.hint.trim() || null })),
        // The engine keeps this document's file name with the type it saves for the product.
        document_id: doc.id,
      });
      await assign(made);
      if (chosen) {
        const mapped = await map.mutateAsync({
          typeId: made.id,
          item_id: chosen.item_id,
          reason: reason.trim() || null,
        });
        // Counts at once for an item that is not mandatory; waits for a checker for one that is.
        const status = mapped.mappings?.find((m) => m.item_id === chosen.item_id)?.status;
        if (status) toast.success(t(`caseType.mapping.${status}`, { item: chosen.name }));
      }
      onClose();
    } catch (e) {
      setError(refusal(e) ?? t("caseType.failed"));
    }
  };

  // The saved type, taken onto this appraisal and assigned, as choosing it from the row's list.
  const takeSaved = async (s: UserDocumentType) => {
    setError(null);
    try {
      await assign(await take.mutateAsync(s.id));
      onClose();
    } catch (e) {
      setError(refusal(e) ?? t("caseType.failed"));
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        className="max-h-[90vh] max-w-lg overflow-y-auto"
        data-testid="new-type-dialog"
      >
        <DialogHeader>
          <DialogTitle>{t("caseType.title")}</DialogTitle>
          <DialogDescription>{t("caseType.description")}</DialogDescription>
        </DialogHeader>

        <label className="block">
          <span className="field-label">{t("caseType.name")}</span>
          <input
            className={inputClass}
            value={name}
            maxLength={80}
            onChange={(e) => setName(e.target.value)}
            placeholder={t("caseType.namePlaceholder")}
            data-testid="new-type-name"
          />
        </label>
        {match && (
          <div
            role="status"
            className="flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded border border-info/25 bg-info-soft/60 px-2.5 py-1.5 text-[12px] text-foreground"
            data-testid="new-type-saved-match"
          >
            <span className="min-w-0 flex-1">{t("caseType.savedMatch")}</span>
            <button
              type="button"
              disabled={busy}
              onClick={() => void takeSaved(match)}
              className="h-7 rounded border border-primary/40 bg-surface px-2.5 text-[12px] font-medium text-primary hover:bg-primary/10 disabled:opacity-40"
              data-testid="new-type-use-saved"
            >
              {t("caseType.useSaved")}
            </button>
          </div>
        )}
        <label className="block">
          <span className="field-label">{t("caseType.about")}</span>
          <input
            className={inputClass}
            value={about}
            onChange={(e) => setAbout(e.target.value)}
            placeholder={t("caseType.aboutPlaceholder")}
            data-testid="new-type-about"
          />
        </label>

        <fieldset className="space-y-2">
          <legend className="field-label">{t("caseType.fields")}</legend>
          {rows.length === 0 && (
            <p className="text-[12px] text-muted-foreground" data-testid="new-type-fields-none">
              {t("caseType.fieldsNone")}
            </p>
          )}
          {rows.map((r) => (
            <div key={r.key} className="flex items-start gap-2">
              <input
                className={inputClass}
                value={r.name}
                aria-label={t("caseType.fieldName")}
                placeholder={t("caseType.fieldName")}
                onChange={(e) =>
                  setRows((all) =>
                    all.map((x) => (x.key === r.key ? { ...x, name: e.target.value } : x)),
                  )
                }
                data-testid="new-type-field"
              />
              <input
                className={inputClass}
                value={r.hint}
                aria-label={t("caseType.fieldHint")}
                placeholder={t("caseType.fieldHintPlaceholder")}
                onChange={(e) =>
                  setRows((all) =>
                    all.map((x) => (x.key === r.key ? { ...x, hint: e.target.value } : x)),
                  )
                }
                data-testid="new-type-hint"
              />
              <button
                type="button"
                onClick={() => setRows((all) => all.filter((x) => x.key !== r.key))}
                aria-label={t("caseType.removeField", { name: r.name || t("caseType.fieldName") })}
                className="mt-1 grid h-9 w-9 shrink-0 place-items-center rounded border border-border text-muted-foreground hover:bg-muted"
              >
                <X className="h-3.5 w-3.5" aria-hidden />
              </button>
            </div>
          ))}
          <button
            type="button"
            onClick={() => {
              setRows((all) => [...all, { key: next, name: "", hint: "" }]);
              setNext((n) => n + 1);
            }}
            className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[12px] font-medium text-primary hover:bg-muted"
            data-testid="new-type-add-field"
          >
            <Plus className="h-3 w-3" aria-hidden /> {t("caseType.addField")}
          </button>
          {/* The engine saves the type for the product as it makes it; a saved name is offered above. */}
          {!match && (
            <p className="text-[12px] text-muted-foreground" data-testid="new-type-also-saved">
              {product ? t("caseType.alsoSaved", { product }) : t("caseType.alsoSavedProduct")}
            </p>
          )}
        </fieldset>

        {items.length > 0 && (
          <label className="block">
            <span className="field-label">{t("caseType.countsToward")}</span>
            <select
              className={inputClass}
              value={itemId}
              onChange={(e) => setItemId(e.target.value)}
              data-testid="new-type-counts"
            >
              <option value="">{t("caseType.countsNone")}</option>
              {items.map((i) => (
                <option key={i.item_id} value={i.item_id}>
                  {i.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {chosen?.blocking && (
          <>
            <p className="text-[12px] text-muted-foreground">
              {t("caseType.countsMandatory", { name: chosen.name })}
            </p>
            <label className="block">
              <span className="field-label">{t("caseType.reason")}</span>
              <textarea
                className={`${inputClass} h-16 py-1.5`}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                data-testid="new-type-reason"
              />
            </label>
          </>
        )}

        {error && (
          <p role="alert" className="text-[12px] text-critical-text" data-testid="new-type-error">
            {error}
          </p>
        )}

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
            disabled={!ready}
            onClick={() => void submit()}
            data-testid="new-type-create"
            className="h-9 rounded bg-primary px-3.5 text-[12.5px] font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40"
          >
            {busy ? t("caseType.creating") : t("caseType.create")}
          </button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
