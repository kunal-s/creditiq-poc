// Test ids: prefill-panel, prefill-input, prefill-read, prefill-none, prefill-row (data-id,
// data-effect), prefill-check, prefill-source, prefill-candidate, prefill-apply, prefill-clear,
// prefill-error.
import { ClipboardPaste } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import type { LapForm, LapPrefill } from "@/api/types";
import { Panel } from "@/components/common/Panel";
import { ErrorState } from "@/components/common/States";
import { t } from "@/config/terminology";
import { fieldLabel, type FormValue, type LapDraft } from "@/domain/lap";
import {
  applyReviews,
  reviewOf,
  shown,
  useLapPrefill,
  whereTitle,
  type Review,
} from "@/domain/lapPrefill";
import { cn } from "@/lib/utils";

const EXCERPT_CHARS = 80;
const BUTTON =
  "inline-flex h-8 items-center rounded border px-2.5 text-[12px] font-medium disabled:opacity-50";

/** What the message said where a value was read: the words, trimmed to a line. */
function excerpt(text: string, span: { start: number; end: number } | null | undefined): string {
  if (!span) return "";
  const words = text.slice(span.start, span.end).replace(/\s+/g, " ").trim();
  return words.length > EXCERPT_CHARS ? `${words.slice(0, EXCERPT_CHARS)}…` : words;
}

/** Fill the form from a pasted message (L-02.1): the engine reads it into proposed values, each
 * with the words it was read from; the person ticks the ones to put on the form. A value on the
 * form that was typed is replaced only when its box is ticked on purpose, and two readings are
 * left for the person to choose between. Nothing is stored. */
export function LapPrefillPanel({
  form,
  draft,
  onApply,
}: {
  form: LapForm;
  draft: LapDraft;
  onApply: (draft: LapDraft, applied: string[]) => void;
}) {
  const [text, setText] = useState("");
  const [read, setRead] = useState<{ text: string; result: LapPrefill } | null>(null);
  const [chosen, setChosen] = useState<Record<string, FormValue>>({});
  const [ticked, setTicked] = useState<Record<string, boolean>>({});
  const prefill = useLapPrefill();

  const reviews = read ? reviewOf(form, draft, read.result.values, chosen) : [];
  const on = (r: Review) => ticked[r.id] ?? r.effect === "fill";
  const selected = reviews.filter(
    (r) => on(r) && (r.effect === "fill" || r.effect === "replace") && r.value != null,
  );

  const submit = () =>
    prefill.mutate(text, {
      onSuccess: (result) => {
        setRead({ text, result });
        setChosen({});
        setTicked({});
      },
    });
  const clear = () => {
    setRead(null);
    setChosen({});
    setTicked({});
  };
  const apply = () => {
    const next = applyReviews(form, draft, selected);
    onApply(next.draft, next.applied);
    toast.success(
      next.applied.length === 1
        ? t("lap.prefill.appliedOne")
        : t("lap.prefill.applied", { n: next.applied.length }),
    );
    clear();
    setText("");
  };

  return (
    <Panel title={t("lap.prefill.title")} subtitle={t("lap.prefill.help")} testId="prefill-panel">
      <div className="space-y-3 px-4 py-3">
        <textarea
          rows={8}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={t("lap.prefill.placeholder")}
          aria-label={t("lap.prefill.label")}
          data-testid="prefill-input"
          className="w-full resize-y rounded border border-border bg-surface p-2.5 text-[12.5px] leading-relaxed outline-none focus:ring-1 focus:ring-ring"
        />
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            data-testid="prefill-read"
            disabled={!text.trim() || prefill.isPending}
            onClick={submit}
            className="flex h-9 items-center gap-1.5 rounded bg-primary px-3.5 text-[12.5px] font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40"
          >
            <ClipboardPaste className="size-3.5" aria-hidden />
            {prefill.isPending ? t("lap.prefill.reading") : t("lap.prefill.read")}
          </button>
          {read && (
            <button
              type="button"
              data-testid="prefill-clear"
              onClick={clear}
              className={cn(BUTTON, "border-border bg-surface text-foreground hover:bg-muted")}
            >
              {t("lap.prefill.clear")}
            </button>
          )}
        </div>
        {prefill.isError && (
          <div data-testid="prefill-error">
            <ErrorState error={prefill.error} compact />
          </div>
        )}
        {read && reviews.length === 0 && (
          <p className="text-[12.5px] text-muted-foreground" data-testid="prefill-none">
            {t("lap.prefill.none")}
          </p>
        )}
        {read && reviews.length > 0 && (
          <>
            <p className="text-[12px] text-muted-foreground">
              {reviews.length === 1
                ? t("lap.prefill.foundOne")
                : t("lap.prefill.found", { n: reviews.length })}
            </p>
            <ul className="@container/review divide-y divide-border rounded border border-border">
              {reviews.map((r) => (
                <ReviewRow
                  key={r.id}
                  form={form}
                  draft={draft}
                  review={r}
                  text={read.text}
                  checked={on(r)}
                  onCheck={(v) => setTicked((s) => ({ ...s, [r.id]: v }))}
                  onChoose={(v) => {
                    setChosen((s) => ({ ...s, [r.id]: v }));
                    setTicked((s) => ({ ...s, [r.id]: true }));
                  }}
                />
              ))}
            </ul>
            <button
              type="button"
              data-testid="prefill-apply"
              disabled={selected.length === 0}
              onClick={apply}
              className={cn(BUTTON, "border-primary bg-primary text-primary-foreground")}
            >
              {selected.length === 0
                ? t("lap.prefill.applyNone")
                : t("lap.prefill.apply", { n: selected.length })}
            </button>
          </>
        )}
      </div>
    </Panel>
  );
}

function ReviewRow({
  form,
  draft,
  review,
  text,
  checked,
  onCheck,
  onChoose,
}: {
  form: LapForm;
  draft: LapDraft;
  review: Review;
  text: string;
  checked: boolean;
  onCheck: (on: boolean) => void;
  onChoose: (value: FormValue) => void;
}) {
  const { proposed: p, effect } = review;
  const label = fieldLabel(p.field);
  const where = whereTitle(form, draft, p.section, p.row);
  const canTick = effect === "fill" || effect === "replace";
  return (
    <li
      data-testid="prefill-row"
      data-id={review.id}
      data-effect={effect}
      className="grid gap-x-3 gap-y-1 px-3 py-2 text-[12.5px] @min-[28rem]/review:grid-cols-[1.25rem_minmax(0,10rem)_minmax(0,1fr)]"
    >
      <input
        type="checkbox"
        data-testid="prefill-check"
        checked={canTick && checked}
        disabled={!canTick}
        aria-label={t("lap.prefill.selectLabel", { field: `${where}, ${label}` })}
        onChange={(e) => onCheck(e.target.checked)}
        className="mt-0.5 size-4 accent-primary"
      />
      <div className="min-w-0">
        <p className="font-medium text-foreground">{label}</p>
        <p className="text-[11.5px] text-muted-foreground">{where}</p>
      </div>
      <div className="min-w-0 space-y-1">
        {p.status === "unclear" ? (
          <Candidates form={form} review={review} text={text} onChoose={onChoose} />
        ) : (
          <>
            <p className="break-words text-foreground">
              {shown(form, p.section, p.field, review.value ?? undefined)}
            </p>
            <p
              className="break-words text-[11.5px] text-muted-foreground"
              data-testid="prefill-source"
            >
              {t("lap.prefill.readFrom", { text: excerpt(text, p.span) })}
            </p>
          </>
        )}
        {p.note && <p className="text-[11.5px] text-muted-foreground">{p.note}</p>}
        {effect !== "choose" && (
          <p
            className={cn(
              "text-[11.5px]",
              effect === "flagged" ? "text-critical-text" : "text-muted-foreground",
            )}
          >
            {t(`lap.prefill.effect.${effect}`, {
              current: shown(form, p.section, p.field, review.current ?? undefined),
            })}
          </p>
        )}
      </div>
    </li>
  );
}

/** Two readings: each is a button with the words it was read from; the one chosen goes in. */
function Candidates({
  form,
  review,
  text,
  onChoose,
}: {
  form: LapForm;
  review: Review;
  text: string;
  onChoose: (value: FormValue) => void;
}) {
  const p = review.proposed;
  return (
    <div className="space-y-1">
      <p className="text-[11.5px] text-muted-foreground">{t("lap.prefill.chooseOne")}</p>
      <div className="flex flex-wrap gap-1.5">
        {(p.candidates ?? []).map((c, i) => {
          const picked = review.value !== undefined && String(review.value) === String(c.value);
          return (
            <button
              key={`${String(c.value)}-${i}`}
              type="button"
              data-testid="prefill-candidate"
              aria-pressed={picked}
              onClick={() => onChoose(c.value as FormValue)}
              className={cn(
                "rounded border px-2 py-1 text-left text-[12px]",
                picked
                  ? "border-primary/50 bg-primary/10 font-medium text-primary"
                  : "border-border bg-surface text-foreground hover:bg-muted",
              )}
            >
              <span className="block">{shown(form, p.section, p.field, c.value as FormValue)}</span>
              <span className="block text-[11px] text-muted-foreground">
                {t("lap.prefill.readFrom", { text: excerpt(text, c.span) })}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
