import { Check, CircleHelp } from "lucide-react";
import type { ReactNode } from "react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Switch } from "@/components/ui/switch";
import { t } from "@/config/terminology";
import { cn } from "@/lib/utils";

// The controls of the rule editor (Settings → Cross-verification rules). Each shows its value as
// text when the editor is read-only, so the same sheet explains a rule to anyone who can read it.

export const control =
  "h-7 min-w-0 rounded border border-border bg-surface px-2 text-[12.5px] outline-none focus:border-primary/60 focus:ring-1 focus:ring-ring disabled:opacity-50";

/** A choice, with what choosing it does (shown under the control and in the question's help). */
export type Option = { value: string; label: string; help?: string | undefined };
export type OptionGroup = { label: string; options: Option[] };

/** A labelled control in the editor's two-column grid. With `about`, the label carries a help button
 * that says what the question decides and, given `choices`, what each answer does. */
export function Row({
  label,
  hint,
  about,
  choices,
  current,
  children,
  testId,
}: {
  label: string;
  hint?: string | undefined;
  about?: string | undefined;
  choices?: Option[] | undefined;
  /** The answer chosen now, marked in the help. */
  current?: string | string[] | undefined;
  children: ReactNode;
  testId?: string;
}) {
  return (
    <div
      className="grid gap-1 @min-[34rem]/sheet:grid-cols-[11rem_1fr] @min-[34rem]/sheet:items-start"
      data-testid={testId}
    >
      <span className="inline-flex items-start gap-1 pt-1 text-[12px] text-muted-foreground">
        <span>{label}</span>
        {about && <About label={label} about={about} choices={choices} current={current} />}
      </span>
      <div className="min-w-0">
        {children}
        {hint && <p className="mt-0.5 text-[11px] text-muted-foreground">{hint}</p>}
      </div>
    </div>
  );
}

/** What a question decides and what each answer does, behind a small help button by its label.
 * Test ids: xv-about-open (the button), xv-about (the panel), xv-about-choice (each answer). */
export function About({
  label,
  about,
  choices = [],
  current,
}: {
  label: string;
  about: string;
  choices?: Option[] | undefined;
  current?: string | string[] | undefined;
}) {
  const chosen = (v: string) => (Array.isArray(current) ? current.includes(v) : current === v);
  const explained = choices.filter((c) => c.help);
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={t("admin.settings.fields.about.open", { label })}
          title={t("admin.settings.fields.about.open", { label })}
          className="mt-px shrink-0 rounded-full text-muted-foreground/70 hover:text-primary focus-visible:text-primary focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
          data-testid="xv-about-open"
        >
          <CircleHelp className="h-3.5 w-3.5" />
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        className="max-h-[min(28rem,70vh)] w-[min(24rem,calc(100vw-2rem))] overflow-y-auto p-3 text-[12px]"
        data-testid="xv-about"
      >
        <p className="font-semibold text-foreground">{label}</p>
        <p className="mt-1 text-muted-foreground">{about}</p>
        {explained.length > 0 && (
          <dl className="mt-2.5 space-y-2 border-t border-border pt-2.5">
            {explained.map((c) => (
              <div
                key={c.value}
                data-testid="xv-about-choice"
                data-chosen={chosen(c.value) || undefined}
              >
                <dt className="flex items-center gap-1 font-medium text-foreground">
                  {c.label}
                  {chosen(c.value) && (
                    <span className="inline-flex items-center gap-0.5 text-[11px] font-normal text-primary">
                      <Check className="h-3 w-3" aria-hidden />
                      {t("admin.settings.fields.about.chosen")}
                    </span>
                  )}
                </dt>
                <dd className="text-muted-foreground">{c.help}</dd>
              </div>
            ))}
          </dl>
        )}
      </PopoverContent>
    </Popover>
  );
}

function find(value: string, options: Option[], groups: OptionGroup[]): Option | undefined {
  return [...options, ...groups.flatMap((g) => g.options)].find((o) => o.value === value);
}

/** What the chosen answer does, under its control. */
function ChoiceHelp({ help, testId }: { help: string | undefined; testId?: string | undefined }) {
  if (!help) return null;
  return (
    <p
      className="mt-0.5 max-w-md text-[11px] leading-snug text-muted-foreground"
      data-testid={testId ? `${testId}-help` : undefined}
    >
      {help}
    </p>
  );
}

/** One value of a list; with groups, the list is grouped (a document's fields, its tables). */
export function Select({
  value,
  onChange,
  options = [],
  groups = [],
  label,
  readOnly,
  placeholder,
  testId,
  className,
}: {
  value: string;
  onChange: (value: string) => void;
  options?: Option[];
  groups?: OptionGroup[];
  label: string;
  readOnly?: boolean;
  /** Shown first, for no value yet. */
  placeholder?: string;
  testId?: string;
  className?: string;
}) {
  const picked = find(value, options, groups);
  if (readOnly) {
    return (
      <>
        <span className="text-[12.5px] text-foreground" data-testid={testId}>
          {picked?.label ?? (value || placeholder)}
        </span>
        <ChoiceHelp help={picked?.help} testId={testId} />
      </>
    );
  }
  return (
    <>
      <select
        aria-label={label}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={cn(control, "w-full max-w-md", className)}
        data-testid={testId}
      >
        {placeholder !== undefined && <option value="">{placeholder}</option>}
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
        {groups.map((g) => (
          <optgroup key={g.label} label={g.label}>
            {g.options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </optgroup>
        ))}
      </select>
      <ChoiceHelp help={picked?.help} testId={testId} />
    </>
  );
}

export function TextInput({
  value,
  onChange,
  label,
  readOnly,
  placeholder,
  testId,
  className,
}: {
  value: string;
  onChange: (value: string) => void;
  label: string;
  readOnly?: boolean;
  placeholder?: string;
  testId?: string;
  className?: string;
}) {
  if (readOnly) {
    return (
      <span className="text-[12.5px] text-foreground" data-testid={testId}>
        {value || placeholder}
      </span>
    );
  }
  return (
    <input
      type="text"
      aria-label={label}
      value={value}
      placeholder={placeholder}
      onChange={(e) => onChange(e.target.value)}
      className={cn(control, "w-full max-w-md", className)}
      data-testid={testId}
    />
  );
}

/** A whole number, typed as text; anything else is held back as the last good value. */
export function WholeInput({
  value,
  onChange,
  label,
  readOnly,
  min = 0,
  testId,
}: {
  value: number | null | undefined;
  onChange: (value: number | null) => void;
  label: string;
  readOnly?: boolean;
  min?: number;
  testId?: string;
}) {
  if (readOnly) {
    return (
      <span className="tabular text-[12.5px]" data-testid={testId}>
        {value ?? ""}
      </span>
    );
  }
  return (
    <input
      type="number"
      inputMode="numeric"
      min={min}
      step={1}
      aria-label={label}
      value={value ?? ""}
      onChange={(e) => {
        const n = e.target.value === "" ? null : Number(e.target.value);
        onChange(n === null || Number.isInteger(n) ? n : (value ?? null));
      }}
      className={cn(control, "w-20 text-right tabular")}
      data-testid={testId}
    />
  );
}

/** A number that may have decimals (a percentage, rupees), with its unit after it; empty is none.
 * A value that does not read as a number is held back as the last good value. */
export function NumberInput({
  value,
  onChange,
  label,
  unit,
  readOnly,
  max,
  testId,
}: {
  value: number | null | undefined;
  onChange: (value: number | null) => void;
  label: string;
  unit: string;
  readOnly?: boolean;
  max?: number;
  testId?: string;
}) {
  if (readOnly) {
    return (
      <span className="tabular text-[12.5px]" data-testid={testId}>
        {value ?? ""} {value !== null && value !== undefined ? unit : ""}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5">
      <input
        type="number"
        inputMode="decimal"
        min={0}
        max={max}
        step="any"
        aria-label={label}
        value={value ?? ""}
        onChange={(e) => {
          const raw = e.target.value;
          const n = raw === "" ? null : Number(raw);
          onChange(n === null || (Number.isFinite(n) && n >= 0) ? n : (value ?? null));
        }}
        className={cn(control, "w-28 text-right tabular")}
        data-testid={testId}
      />
      <span className="text-[12px] text-muted-foreground">{unit}</span>
    </span>
  );
}

/** A flag, as a switch with its words; read-only, the words of its value. */
export function Toggle({
  checked,
  onChange,
  label,
  on,
  off,
  readOnly,
  testId,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  on: string;
  off: string;
  readOnly?: boolean;
  testId?: string;
}) {
  if (readOnly) {
    return (
      <span className="text-[12.5px]" data-testid={testId}>
        {checked ? on : off}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-2" data-testid={testId}>
      <Switch checked={checked} onCheckedChange={onChange} aria-label={label} />
      <span className="text-[12.5px]">{checked ? on : off}</span>
    </span>
  );
}

/** Several values of a list, each a checkbox; read-only, the chosen ones in words. */
export function MultiCheck({
  values,
  onChange,
  options,
  label,
  readOnly,
  empty,
  testId,
}: {
  values: string[];
  onChange: (values: string[]) => void;
  options: Option[];
  label: string;
  readOnly?: boolean;
  /** What to say when none is chosen, read-only. */
  empty: string;
  testId?: string;
}) {
  if (readOnly) {
    const chosen = options.filter((o) => values.includes(o.value)).map((o) => o.label);
    return (
      <span className="text-[12.5px]" data-testid={testId}>
        {chosen.length ? chosen.join(", ") : empty}
      </span>
    );
  }
  return (
    <fieldset className="flex flex-wrap gap-x-4 gap-y-1" aria-label={label} data-testid={testId}>
      {options.map((o) => (
        <label key={o.value} className="inline-flex items-center gap-1.5 text-[12.5px]">
          <input
            type="checkbox"
            checked={values.includes(o.value)}
            onChange={(e) =>
              onChange(
                e.target.checked ? [...values, o.value] : values.filter((v) => v !== o.value),
              )
            }
            className="h-3.5 w-3.5 accent-primary"
          />
          {o.label}
        </label>
      ))}
    </fieldset>
  );
}

/** A small text button with an icon (add a row, remove one). */
export function SmallButton({
  onClick,
  children,
  label,
  testId,
  tone = "neutral",
}: {
  onClick: () => void;
  children: ReactNode;
  /** The accessible name, when the button shows only an icon. */
  label?: string;
  testId?: string;
  tone?: "neutral" | "primary";
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      className={cn(
        "inline-flex h-7 items-center gap-1 rounded border px-2 text-[12px] font-medium",
        tone === "primary"
          ? "border-primary/40 text-primary hover:bg-primary/5"
          : "border-border text-muted-foreground hover:bg-muted hover:text-foreground",
      )}
      data-testid={testId}
    >
      {children}
    </button>
  );
}
