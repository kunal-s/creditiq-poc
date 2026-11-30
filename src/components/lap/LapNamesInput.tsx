// Test ids: names-input, names-add, name-<n> (data-name), name-remove.
import { Plus, X } from "lucide-react";
import { useState } from "react";
import { t } from "@/config/terminology";
import { TEXT_MAX_CHARS } from "@/domain/lap";

/** A list of names typed one by one (the owners of a property who are not applicants): each is
 * added with Add or Enter and taken off with its cross. A name already listed is not added twice. */
export function LapNamesInput({
  value,
  onChange,
  label,
  inputClass,
}: {
  value: string[];
  onChange: (names: string[]) => void;
  /** The field named for a screen reader with its row. */
  label: string;
  /** The form's text input style. */
  inputClass: string;
}) {
  const [typed, setTyped] = useState("");
  const name = typed.trim();
  const listed = value.some((v) => v.trim().toLowerCase() === name.toLowerCase());
  const add = () => {
    if (!name || listed) return;
    onChange([...value, name]);
    setTyped("");
  };
  return (
    <div className="mt-1" role="group" aria-label={label}>
      <div className="flex gap-1.5">
        <input
          className={`${inputClass} !mt-0 flex-1`}
          aria-label={label}
          data-testid="names-input"
          value={typed}
          maxLength={TEXT_MAX_CHARS}
          placeholder={t("lap.names.placeholder")}
          autoComplete="off"
          onChange={(e) => setTyped(e.target.value)}
          onKeyDown={(e) => {
            if (e.key !== "Enter") return;
            e.preventDefault();
            add();
          }}
        />
        <button
          type="button"
          data-testid="names-add"
          disabled={!name || listed}
          onClick={add}
          className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded border border-border bg-surface px-2.5 text-[12px] font-medium text-foreground hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Plus className="size-3.5" aria-hidden />
          {t("lap.names.add")}
        </button>
      </div>
      <p className="mt-0.5 text-[11px] leading-4 text-muted-foreground">{t("lap.hint.names")}</p>
      {value.length > 0 && (
        <ul className="mt-1.5 flex flex-wrap gap-1.5">
          {value.map((n, i) => (
            <li
              key={n}
              data-testid={`name-${i + 1}`}
              data-name={n}
              className="inline-flex items-center gap-1 rounded border border-border bg-surface-muted px-2 py-1 text-[12px] text-foreground"
            >
              {n}
              <button
                type="button"
                data-testid="name-remove"
                aria-label={t("lap.names.remove", { name: n })}
                onClick={() => onChange(value.filter((v) => v !== n))}
                className="rounded text-muted-foreground hover:text-foreground"
              >
                <X className="size-3" aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
