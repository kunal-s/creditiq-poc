// Test ids: field-<id> (data-kind), field-note, role-fixed, choice-<id>, owner-<key>.
import { useId, useState, type ReactNode } from "react";
import type { LapField, LapOption } from "@/api/types";
import { t } from "@/config/terminology";
import { formatInr } from "@/domain/cases";
import {
  cleanTyped,
  CODES,
  DIGIT_KINDS,
  FULL_LENGTH,
  TEXT_MAX_CHARS,
  fieldLabel,
  given,
  wellFormed,
  type FormValue,
} from "@/domain/lap";
import { cn } from "@/lib/utils";
import { LapNamesInput } from "./LapNamesInput";

export const inputClass =
  "mt-1 h-9 w-full min-w-0 rounded border border-border bg-surface px-2.5 text-[13px] text-foreground outline-none placeholder:text-muted-foreground/70 focus:border-primary/60 focus:ring-1 focus:ring-ring";

/** Kinds with a line kept under them for their hint or their format check, so nothing moves. */
const NOTED = new Set<LapField["kind"]>([
  "pan",
  "aadhaar_last4",
  "gstin",
  "udyam",
  "pin",
  "months",
  "amount",
]);
/** Kinds that take the full width of their row. */
export const WIDE_KINDS = new Set<LapField["kind"]>(["checks", "owners", "names"]);

type Props = {
  field: LapField;
  value: FormValue | undefined;
  onChange: (value: FormValue) => void;
  options: LapOption[];
  /** The field named for a screen reader with its row ("Co-applicant 2, PAN"). */
  label: string;
  required: boolean;
  /** A value the row cannot change (the main applicant's role): shown as text. */
  fixed?: boolean | undefined;
  /** For an owners field: the applicants to choose from. */
  owners?: { key: string; label: string }[] | undefined;
  /** "cell": drawn as a cell of the New appraisal form, as on the business banking screen: the
   * label in sentence case with `aside` (a status chip) at its right. */
  variant?: "cell" | undefined;
  aside?: ReactNode;
};

/** One field of the form, by its kind: a list, text, rupees with the amount in words under them,
 * months, a PAN, GSTIN or Udyam number typed in capitals with its format, a tick, the last four
 * digits of an Aadhaar number (whatever is typed or pasted), toggles for several choices, or the
 * applicants who own a property. A code's format is judged once it is complete or left. */
export function LapFieldInput(props: Props) {
  const { field, label, required, variant, aside } = props;
  const id = useId();
  const mark = required && (
    <span className="text-critical-text" aria-hidden>
      {" "}
      *
    </span>
  );
  if (variant === "cell") {
    return (
      <div className="min-w-0" data-testid={`field-${field.id}`} data-kind={field.kind}>
        {field.kind === "checkbox" ? (
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Editor {...props} id={id} label={label} />
            {aside}
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label htmlFor={id} className="text-[12px] font-medium text-muted-foreground">
                {fieldLabel(field.id)}
                {mark}
              </label>
              {aside}
            </div>
            <Editor {...props} id={id} label={label} />
          </>
        )}
      </div>
    );
  }
  return (
    <div className="min-w-0" data-testid={`field-${field.id}`} data-kind={field.kind}>
      {field.kind !== "checkbox" && (
        <label htmlFor={id} className="field-label block">
          {fieldLabel(field.id)}
          {mark}
        </label>
      )}
      <Editor {...props} id={id} label={label} />
    </div>
  );
}

function Editor(props: Props & { id: string }) {
  const { field, value, onChange, options, label, id, fixed } = props;
  if (fixed) {
    const shown = options.find((o) => o.id === value)?.label ?? String(value ?? "");
    return (
      <p
        id={id}
        className="mt-1 flex h-9 items-center text-[13px] text-foreground"
        data-testid="role-fixed"
      >
        {shown}
      </p>
    );
  }
  switch (field.kind) {
    case "select":
      return (
        <select
          id={id}
          aria-label={label}
          aria-required={props.required || undefined}
          className={inputClass}
          value={typeof value === "string" ? value : ""}
          onChange={(e) => onChange(e.target.value)}
        >
          <option value="">{t("lap.choose")}</option>
          {options.map((o) => (
            <option key={o.id} value={o.id}>
              {o.label}
            </option>
          ))}
        </select>
      );
    case "checkbox":
      return (
        <label
          className={cn(
            "mt-1 flex min-h-9 items-center gap-2 text-[13px] text-foreground",
            props.variant !== "cell" && "@min-[30rem]/row:mt-6",
          )}
        >
          <input
            id={id}
            type="checkbox"
            aria-label={label}
            checked={value === true}
            onChange={(e) => onChange(e.target.checked)}
            className="size-4 accent-primary"
          />
          {fieldLabel(field.id)}
        </label>
      );
    case "checks":
    case "owners": {
      const chosen = Array.isArray(value) ? value : [];
      const choices =
        field.kind === "owners"
          ? (props.owners ?? [])
          : options.map((o) => ({ key: o.id, label: o.label }));
      return (
        <div className="mt-1 flex flex-wrap gap-1.5" role="group" aria-label={label}>
          {choices.map((c) => {
            const on = chosen.includes(c.key);
            return (
              <button
                key={c.key}
                type="button"
                aria-pressed={on}
                data-testid={field.kind === "owners" ? `owner-${c.key}` : `choice-${c.key}`}
                onClick={() =>
                  onChange(on ? chosen.filter((k) => k !== c.key) : [...chosen, c.key])
                }
                className={cn(
                  "rounded border px-2 py-1 text-[12px]",
                  on
                    ? "border-primary/50 bg-primary/10 font-medium text-primary"
                    : "border-border bg-surface text-muted-foreground hover:bg-muted",
                )}
              >
                {c.label}
              </button>
            );
          })}
        </div>
      );
    }
    case "names":
      return (
        <LapNamesInput
          value={Array.isArray(value) ? value : []}
          onChange={onChange}
          label={label}
          inputClass={inputClass}
        />
      );
    default:
      return <TextEditor {...props} />;
  }
}

function TextEditor({ field, value, onChange, label, id, required }: Props & { id: string }) {
  const noteId = useId();
  const [left, setLeft] = useState(false);
  const text = typeof value === "string" ? value : value == null ? "" : String(value);
  const full = FULL_LENGTH[field.kind];
  const judged = left || (full !== undefined && text.length >= full);
  const invalid = judged && given(text) && !wellFormed(field.kind, text, field.zero_allowed);
  const noted = NOTED.has(field.kind);
  const code = CODES.has(field.kind);
  const figure = field.kind in DIGIT_KINDS || field.kind === "aadhaar_last4";
  const amount = field.kind === "amount" && Number(text) > 0 ? formatInr(Number(text)) : null;
  const hint = noted && field.kind !== "amount" ? t(`lap.hint.${field.kind}`) : null;
  return (
    <>
      <input
        id={id}
        aria-label={label}
        aria-required={required || undefined}
        aria-invalid={invalid || undefined}
        aria-describedby={noted ? noteId : undefined}
        className={cn(inputClass, (code || figure) && "tabular", code && "uppercase")}
        value={text}
        inputMode={figure ? "numeric" : undefined}
        maxLength={field.kind === "text" ? TEXT_MAX_CHARS : undefined}
        autoComplete="off"
        onBlur={() => setLeft(true)}
        onChange={(e) => onChange(cleanTyped(field.kind, e.target.value))}
      />
      {noted && (
        <p
          id={noteId}
          data-testid="field-note"
          className={cn(
            "mt-0.5 min-h-4 text-[11px] leading-4",
            invalid ? "text-flag-foreground" : "text-muted-foreground",
            amount && "tabular",
          )}
        >
          {invalid ? t(`lap.invalid.${field.kind}`) : (amount ?? hint)}
        </p>
      )}
    </>
  );
}
