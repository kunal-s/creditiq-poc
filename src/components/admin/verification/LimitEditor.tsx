import type { CompareSpec, Limit, VerificationCatalogue } from "@/api/types";
import { t } from "@/config/terminology";
import {
  about,
  choices,
  compareLimit,
  limitAllows,
  limitChoices,
  limitIsSimilarity,
} from "@/domain/verificationFields";
import { NumberInput, Row, Select, type Option } from "./controls";

// How far apart a comparison's values may be. A rule states its own limit — a percentage and/or a
// rupee amount (agreeing within either or within both), or how alike names must be — or it names a
// shared limit that governs several rules (set under Tolerances). A source may hold its own leg to a
// limit of its own, or keep the rule's. Test ids: <testId> (the choice), <testId>-percent,
// <testId>-amount, <testId>-pass-when, <testId>-similarity.

const OWN = "__own__";
const RULES = "";

type Held = Pick<CompareSpec, "tolerance" | "limit">;

const EMPTY: Limit = { pass_when: "either" };

export function LimitEditor({
  cat,
  method,
  value,
  onChange,
  readOnly,
  forSource = false,
  inherited,
  label,
  testId,
}: {
  cat: VerificationCatalogue;
  /** The comparison the limit is for: a similarity for names, a gap for amounts. */
  method: string;
  value: Held;
  onChange: (next: { tolerance: string | null; limit: Limit | null }) => void;
  readOnly: boolean;
  /** A source's own limit: it may keep the rule's limit instead. */
  forSource?: boolean;
  /** For a source: the rule's limit it keeps, in words ("The rule's limit · 1%") and what it allows. */
  inherited?: { label: string; help: string } | undefined;
  /** The accessible name's prefix: which source or comparison this limit belongs to. */
  label: string;
  testId: string;
}) {
  const names = limitIsSimilarity(method);
  const mode = value.limit ? OWN : (value.tolerance ?? (forSource ? RULES : OWN));
  const own: Option = {
    value: OWN,
    label: t(
      forSource ? "admin.settings.fields.limit.ownSource" : "admin.settings.fields.limit.own",
    ),
    help:
      mode === OWN && value.limit
        ? (limitAllows(value.limit) ?? t("admin.settings.fields.optionHelp.ownLimit"))
        : t("admin.settings.fields.optionHelp.ownLimit"),
  };
  const shared = limitChoices(cat, forSource ? "amount" : method, value.tolerance);
  const top: Option[] = [
    ...(forSource
      ? [
          {
            value: RULES,
            label: inherited?.label ?? t("admin.settings.fields.sources.sameLimit"),
            help: inherited?.help ?? t("admin.settings.fields.optionHelp.sameLimit"),
          },
        ]
      : []),
    own,
  ];
  const groups = shared.length
    ? [{ label: t("admin.settings.fields.limit.shared"), options: shared }]
    : [];
  const question = forSource
    ? t("admin.settings.fields.sources.tolerance")
    : t("admin.settings.fields.compare.limit");
  const limit = value.limit ?? EMPTY;
  const setLimit = (patch: Partial<Limit>) =>
    onChange({ tolerance: null, limit: { ...limit, ...patch } });
  const both = typeof limit.percent === "number" && typeof limit.amount === "number";
  const passWhen = choices("pass_when", cat.options.pass_when);

  return (
    <div className="space-y-2">
      <Row
        label={question}
        about={about(forSource ? "tolerance" : "limit")}
        choices={[...top, ...shared]}
        current={mode}
      >
        <Select
          label={`${label} · ${question}`}
          value={mode}
          options={top}
          groups={groups}
          readOnly={readOnly}
          onChange={(v) => {
            if (v === OWN) {
              // Starts from the shared limit's numbers, when one was chosen, to adjust from there.
              const from = compareLimit(cat, value);
              onChange({ tolerance: null, limit: from ? { ...from } : { ...EMPTY } });
            } else {
              onChange({ tolerance: v || null, limit: null });
            }
          }}
          testId={testId}
        />
      </Row>
      {mode === OWN && !readOnly && (
        <div className="space-y-2 border-l-2 border-border pl-3">
          {names ? (
            <Row
              label={t("admin.settings.fields.limit.similarity")}
              about={about("limitSimilarity")}
            >
              <NumberInput
                label={`${label} · ${t("admin.settings.fields.limit.similarity")}`}
                value={
                  typeof limit.similarity === "number" ? Math.round(limit.similarity * 100) : null
                }
                unit={t("admin.settings.fields.limit.alikeUnit")}
                max={100}
                onChange={(n) =>
                  setLimit({ similarity: n === null ? null : Math.min(n, 100) / 100 })
                }
                testId={`${testId}-similarity`}
              />
            </Row>
          ) : (
            <>
              <Row label={t("admin.settings.fields.limit.percent")} about={about("limitPercent")}>
                <NumberInput
                  label={`${label} · ${t("admin.settings.fields.limit.percent")}`}
                  value={limit.percent}
                  unit="%"
                  onChange={(percent) => setLimit({ percent })}
                  testId={`${testId}-percent`}
                />
              </Row>
              <Row label={t("admin.settings.fields.limit.amount")} about={about("limitAmount")}>
                <NumberInput
                  label={`${label} · ${t("admin.settings.fields.limit.amount")}`}
                  value={limit.amount}
                  unit={t("admin.settings.fields.limit.rupees")}
                  onChange={(amount) => setLimit({ amount })}
                  testId={`${testId}-amount`}
                />
              </Row>
              {both && (
                <Row
                  label={t("admin.settings.fields.limit.passWhen")}
                  about={about("passWhen")}
                  choices={passWhen}
                  current={limit.pass_when}
                >
                  <Select
                    label={`${label} · ${t("admin.settings.fields.limit.passWhen")}`}
                    value={limit.pass_when}
                    options={passWhen}
                    onChange={(v) => setLimit({ pass_when: v as Limit["pass_when"] })}
                    testId={`${testId}-pass-when`}
                  />
                </Row>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
