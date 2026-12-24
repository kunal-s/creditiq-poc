# Copy: every word on screen

## Where words live

Every visible string — labels, buttons, statuses, empty states, errors, tooltips, `aria-label`s,
placeholders, page titles — is a key in `terminology/rbl.yaml`, read with `t("area.key", { vars })`
from `@/config/terminology`. Add new keys beside their neighbours with a one-line YAML comment
saying where they show. Interpolate with `{name}`; for counts the house style is "{n} file(s)" or a
separate key for one (`toGo` / `toGoOne`).

Why: the bank's terms change (the reviewers renamed "Completeness" to "Document readiness" across
every screen in one pass); a word kept in code would be missed.

## Voice

- British English, plain and formal; sentence case for everything except panel titles and field
  labels (which the CSS uppercases — write them in sentence case).
- Say what a thing *is* or what happens, not how the system works inside: "Reading the documents
  (3 of 4)", not "Job queued".
- Short. A heading is a noun phrase ("Document readiness"); a status line is one sentence; an empty
  state is a title plus one sentence on what to do.
- Numbers as the bank writes them: `INR 3.00 cr`, `INR 50.00 lakh`, `1.59x`, `12 Jun 2015`,
  `29 Sep 2026`; percentages without decimals unless the gate needs one (`74.3 points to go`).
- Buttons are verbs: "Create case", "Download Excel", "Save my words", "Add to query list".

## Every line earns its place

Putting a word in `terminology/rbl.yaml` decides *where* it lives, not *whether* it belongs on screen.
Before adding a line, read it as the credit analyst: if they would ask "what does that mean?" or
"so what?", it does not go on the screen. A professional screen says less, not more.

- **No internal identifiers.** Rule and check codes (`VF-05`, `TO-01`, `ID-02`), run, finding and
  record ids (`XV-000018-01`), configuration versions, field keys. They are the engine's handles,
  not the bank's words: name the thing instead ("Turnover", "Directors and promoters"). Use them as
  keys and `data-*` attributes, never as text. The one exception is a reference a person must quote
  to someone else, and then only in a detail view or the Audit Trail, never in a heading, banner,
  chip or card.
- **No placeholders for what is not there.** "Owner not yet assigned", "TBD", "pending setup",
  "—" for a field that has no value in this deployment: leave the field out. Show a gap only when
  the reader must act on it, and then say what to do ("Upload the GST returns to compare turnover").
- **How a check works is not what it found.** The rule's definition, its tolerance, the
  configuration it ran under, when it ran and how many checks ran are audit detail. Put them behind
  a disclosure ("How this was checked") or in the Audit Trail, not on the line the reader scans.
  The one exception: a tolerance is shown beside a figure *that breached it*.
- **Zero needs no sentence.** A `0` tile is complete on its own; do not add "No moderate
  discrepancy" under it. Do not print zero counts in breakdowns ("0 could not be checked") — list
  only the parts that have something in them.
- **One count, one place.** The same figure shown in the summary, the area card and the section
  header is noise; show it where the reader decides, link to it elsewhere.
- **One word per idea.** Pick the verb and its states once (for example *Decide* / *Decision
  pending* / *Decided*) and use them on every screen; never mix *adjudicate*, *decide* and
  *resolve* for the same act. Prefer the plain word over the legal one.
- **Dates as the bank writes them** (`01 Dec 2026`, through `formatDay`/`formatDate`), never an ISO
  date (`2026-12-01`) or a timestamp.
- **No narration of the system** in the chrome: no "every check runs under the configuration…"
  footers, version stamps or run ids in the sidebar, headers or tiles. That belongs to
  Administration and the Audit Trail.

`ui_check.py` flags the mechanical cases (codes and ids in terminology values or rendered from a
component, placeholder phrases, ISO dates); the rest is the critique's job.

## The readiness vocabulary (agreed with the bank's reviewers)

- The measure is **Document readiness**, shown as satisfied of total: **"3 / 7 requirements
  satisfied"**. The weighted percentage is secondary and always says so: "38% weighted · 85% review
  gate".
- Every requirement is **Satisfied** or **Not satisfied**; Not satisfied breaks down into **Missing**,
  **Insufficient** and **In review**. **Waived** counts with Satisfied and is named when present.
  Total = Satisfied + Not satisfied, always.
- **Blocking** is a property of a not-satisfied requirement: "Blocks credit review", "Blocking credit
  review: 2" — never a separate count beside the others.
- Retired words — do not bring back: *Outstanding*, *Blocking gaps*, *Readiness score*,
  *Completeness* (as the name of the step), *Validation and completeness*.
- Name documents, not fractions: list each document under its category with its mark and status
  rather than "1 of 3 satisfied".

## Never on screen

- *fraud, forged, fake, tampered* (and their variants): describe what was found ("the figures on
  page 2 do not match the totals").
- A full model id, an internal job, run, rule, check or finding id, a configuration version, a
  stack trace, a file path on the server (see "Every line earns its place").
- People at the bank, meetings, reviewers, requirement rationale or project notes ("until the
  template is received", "as agreed on Tuesday") — the screen must read as a working system at the
  bank (CLAUDE.md rule 9). Stakeholder names: `npm run check:terms` finds them.

## Errors and empty states

- An error says what failed and what to do: "The file could not be downloaded. Try again." A
  refusal from the engine already carries its reason in words — show it (`refusal(error)`).
- An empty state says why it is empty and the next step: "Nothing on this sheet yet." / "Upload the
  documents to start."
- A disabled control explains itself in its `title`: "Every condition must be met first: …".
