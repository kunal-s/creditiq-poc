"""Configuration models and loader. Everything the assistant does is set here; nothing is read from code.

A configuration directory holds host.yaml, llm.yaml, tools.yaml, registry.yaml, runtime.yaml and prompts/*.md.
It is loaded once, validated across sections, hashed, and frozen. Nothing in this service writes it (CLAUDE.md rule 4).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import compute

Kind = Literal["read", "draft", "act"]
PLACEHOLDER = re.compile(r"\{(\w+)\}")
RESERVED_SLOTS = {"pending_id"}  # filled by the runtime for an act tool: the id of the confirmed action, used as its idempotency key


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ConfigError(ValueError):
    pass


class IdentityFields(_M):
    """Names of the fields in the host's identity response."""

    id: str = "id"
    role: str = "role"
    permissions: str = "permissions"


class HostConfig(_M):
    base_url: str
    identity_path: str  # GET with the user's bearer token; returns the user's id, role and permissions
    identity_fields: IdentityFields = IdentityFields()
    identity_timeout_s: float = Field(5, gt=0)
    cors_origins: list[str] = []
    context_keys: list[str] = []  # keys the client may send in `context` (e.g. case_id); others are dropped


class RetryConfig(_M):
    """How a failed model request is retried, by the kind of failure (copilot/model_errors.py)."""

    server_attempts: int = Field(3, ge=1)            # total attempts for server_unavailable / timeout
    server_backoff_s: list[float] = Field(default_factory=lambda: [2.0, 4.0], min_length=1)
    backoff_jitter: float = Field(0.2, ge=0, lt=1)
    rate_limit_attempts: int = Field(3, ge=1)
    rate_limit_wait_s: float = Field(60, gt=0)
    max_wait_s: float = Field(90, gt=0)
    breaker_failures: int = Field(5, ge=1)
    breaker_cooldown_s: float = Field(120, gt=0)


class PromptCacheConfig(_M):
    """How requests ask the provider to reuse the processed start of a prompt (its prompt cache). Neither setting
    changes an answer, so neither is a sampling parameter nor part of a recording's key (copilot/recording.py)."""

    key: Literal["none", "context"] = "none"
    """context: requests about the same open case and chosen document carry the same key (a hash of their ids, no
    names), so the provider routes them to the same cache."""
    retention: Literal["in_memory", "24h"] | None = None
    """How long the provider keeps a cached start; not sent when unset (the provider's default for the model)."""


class LlmConfig(_M):
    provider: Literal["openai", "azure"] = "openai"
    base_url: str
    """Azure: <endpoint>/openai/v1 (the v1 API, no api-version)."""
    api_key_env: str
    router_model: str
    """The model ids: the call log, the prices and the names on Model usage use them."""
    runner_model: str
    deployment: str | None = None
    """Azure only: the deployment's name, sent as the request's `model` for both roles."""
    temperature: float = 0
    seed: int = 1
    timeout_s: float = Field(60, gt=0)
    max_retries: int | None = Field(None, ge=0)
    """Superseded by `retry`; still read (server_attempts = max_retries + 1) when `retry` is not given."""
    retry: RetryConfig = RetryConfig()
    prompt_cache: PromptCacheConfig = PromptCacheConfig()

    @model_validator(mode="after")
    def _azure(self):
        if self.provider == "azure" and not self.deployment:
            raise ValueError("provider azure needs `deployment`: the name the model was deployed under")
        return self

    @model_validator(mode="before")
    @classmethod
    def _retry(cls, data):
        if isinstance(data, dict) and data.get("retry") is None and data.get("max_retries") is not None:
            data = {**data, "retry": {"server_attempts": int(data["max_retries"]) + 1}}
        return data


class ToolParam(_M):
    type: Literal["string", "integer", "boolean"] = "string"
    description: str
    required: bool = True
    from_slot: str | None = None  # filled by the runtime from the resolved slot; hidden from the model
    enum: list[str] = []  # the only values allowed, when listed


class FormulaSpec(_M):
    label: str  # the ratio's name, as the answer shows it
    expression: str  # + - * / and brackets over the source's line keys
    formula: str  # the same in words, for the answer
    decimals: int = Field(2, ge=0, le=6)
    suffix: str = ""  # after the number: "x", "%", " days"
    names: list[str] = Field(min_length=1)  # what a reply may call it; a reply must use one (it names the ratio worked out)
    change_suffix: str | None = None  # after a change between years; the suffix when not set (a % ratio changes in " pts")

    @model_validator(mode="after")
    def _parses(self):
        compute.parse(self.expression)
        return self


class ComputeLines(_M):
    """Where the source's lines are: a list of rows, each with a key, a label and one value per period."""

    list: str
    key: str
    label: str
    values: str
    value: str  # the number inside each value; a value that is a bare number is read as it is
    status: str | None = None  # the key inside each value holding its status (for example confirmed or not confirmed)
    page: str | None = None  # the key inside each value holding the page it was read from (a trend shows it)


class ComputePeriods(_M):
    list: str
    label: str  # a format string over each period's fields, e.g. "{fy} ({basis})"


class SmallAmounts(_M):
    """The unit an answer's amounts are shown in instead when every one of them is under `below`, in the source's own
    figures: a small firm's lakhs, which in crore would all read 0.01."""

    below: float = Field(gt=0)
    divisor: float = Field(1, gt=0)
    decimals: int = Field(2, ge=0, le=6)
    suffix: str = ""


class AmountFormat(_M):
    divisor: float = Field(1, gt=0)  # the source's figures are divided by this for display (e.g. rupees to crore)
    decimals: int = Field(2, ge=0, le=6)
    suffix: str = ""
    small: SmallAmounts | None = None  # one unit for the whole answer: this one when all its amounts are small


class ComputeSpec(_M):
    """The tool works out one of `formulas` (chosen by the model in parameter `select`) over what the host returns.
    `lines.list` and `periods.list` may be dotted paths into the answer (for example figures.rows)."""

    select: str
    lines: ComputeLines
    periods: ComputePeriods
    amount: AmountFormat = AmountFormat()
    formulas: dict[str, FormulaSpec] = Field(min_length=1)
    # With lines.status: the status of a value that needs nothing more. A year worked out from any value of another
    # status carries that status (as the words value_words gives it), so the answer can say the figure is not settled.
    settled: str | None = None
    # The reply when the source gives no years to work from (a cover page, a letter): shown to the user as it is, in
    # place of the general "could not complete the request", so the answer says why and what to choose instead.
    none_found: str | None = None

    @model_validator(mode="after")
    def _status(self):
        if (self.settled is None) != (self.lines.status is None):
            raise ValueError("compute: lines.status and settled are set together")
        return self


class SeriesChart(_M):
    """One picture of a series for the screen (copilot/trend.py): the amounts under `keys`, as columns side by side for
    each period or as lines over the periods. `id` is the name the host titles it by."""

    id: str
    kind: Literal["columns", "line"]
    keys: list[str] = Field(min_length=1)


class SeriesCompare(_M):
    """The periods in which one amount is above another (debits above credits), listed in the summary under `key`
    as "{period}: {of} against {over}"; `none` when there is no such period."""

    key: str
    of: str
    over: str
    none: str = "none"


class TrendSeries(_M):
    """Periods as rows (a bank statement's months): each row's amounts and counts as the host gives them, and over the
    rows each amount's total and average (when it adds up), its highest and lowest row and, for one that does not add
    up (a closing balance), how it moved from the first row to the last."""

    list: str  # a key or dotted path to the rows (months.rows)
    period: str  # the key holding each row's period, as it is shown ("Apr 2025")
    title: str  # the column the period is shown under
    amounts: list[str] = Field(min_length=1)  # keys of amounts, shown in `amount` units under the same key
    totals: list[str] = []  # the amounts that add up over the rows (credits do; a closing balance does not)
    counts: list[str] = []  # keys of whole numbers (cheques returned), added up over the rows when the host gives them
    page: str | None = None  # the key holding the row's page
    status: str | None = None  # the key holding the row's status
    working: str | None = None  # a format string over the row's own keys: how its figures were reached
    span: str = "{first} to {last}"  # the periods covered, with {count}, {first} and {last}
    amount: AmountFormat = AmountFormat()
    settled: str | None = None  # with status: the status that needs nothing more; the rows of another are listed
    charts: list[SeriesChart] = []  # the pictures drawn of the rows, each of some of the amounts
    counts_missing: str | None = None  # said in the summary ("{count key}_missing") when the host gave a count for no row
    compare: list[SeriesCompare] = []  # periods where one amount is above another, listed in the summary

    @model_validator(mode="after")
    def _keys(self):
        if set(self.totals) - set(self.amounts):
            raise ValueError("trend.series: totals must be listed under amounts")
        if any(set(c.keys) - set(self.amounts) for c in self.charts):
            raise ValueError("trend.series: a chart draws only keys listed under amounts")
        if any({c.of, c.over} - set(self.amounts) for c in self.compare):
            raise ValueError("trend.series: compare names only keys listed under amounts")
        if self.settled is not None and self.status is None:
            raise ValueError("trend.series: settled needs status")
        return self


class TrendLines(_M):
    """Lines across periods (statements year on year): for each listed line, its earliest and its latest year with an
    amount, the change and the change as a percentage, with the working."""

    lines: ComputeLines
    periods: ComputePeriods
    keys: list[str] = Field(min_length=1)  # the lines compared, in the order shown
    span: str = "{first} to {last}"
    amount: AmountFormat = AmountFormat()
    settled: str | None = None  # as in compute: a line resting on a value of another status carries that status

    @model_validator(mode="after")
    def _status(self):
        if (self.settled is None) != (self.lines.status is None):
            raise ValueError("trend.lines: lines.status and settled are set together")
        return self


class TrendSpec(_M):
    """The tool lays out how the host's figures moved instead of passing them on (copilot/trend.py): by `series` when
    the answer has rows of periods, else by `lines`. The arithmetic is done there, never by the model."""

    series: TrendSeries | None = None
    lines: TrendLines | None = None
    # The reply when the document has no figures to lay out: shown to the user as it is, in place of the general
    # "could not complete the request", so a one-year document says why there is no trend.
    none_found: str = "The document gives no figures by month or by year to compare."

    @model_validator(mode="after")
    def _one(self):
        if self.series is None and self.lines is None:
            raise ValueError("trend needs series, lines or both")
        return self


class ToolSpec(_M):
    name: str
    kind: Kind
    description: str  # says when to use it and when not to
    method: Literal["GET", "POST"] = "GET"
    path: str  # relative to host.base_url; {param} placeholders
    params: dict[str, ToolParam] = {}
    timeout_s: float = Field(15, gt=0)
    row_limit: int = Field(200, gt=0)
    result_fields: list[str] = []  # keep only these keys of each result row (none listed: keep all); drops ids and noise
    compute: ComputeSpec | None = None  # work out a formula over the answer instead of passing it on
    trend: TrendSpec | None = None  # lay out how the answer's figures moved instead of passing it on
    # Add the total and counts of the rows by these fields beside the rows: the metrics the model reports. Each field maps
    # the host's values to the words to count them under (several values may share one); a value not listed is counted as it is.
    count_by: dict[str, dict[str, str]] = {}
    # The words for the host's values, by key, put in place of them wherever that key appears in the answer, before
    # anything else reads it (e.g. status: {not_confirmed: not confirmed}): the model sees and copies the words.
    value_words: dict[str, dict[str, str]] = {}

    @model_validator(mode="after")
    def _placeholders(self):
        missing = set(PLACEHOLDER.findall(self.path)) - set(self.params)
        if missing:
            raise ValueError(f"tool {self.name}: path placeholders without params: {sorted(missing)}")
        if self.trend and (self.kind != "read" or self.compute):
            raise ValueError(f"tool {self.name}: only a read tool without compute can lay out a trend")
        if self.compute:
            if self.kind != "read":
                raise ValueError(f"tool {self.name}: only a read tool can compute")
            p = self.params.get(self.compute.select)
            if p is None or p.from_slot or sorted(p.enum) != sorted(self.compute.formulas):
                raise ValueError(f"tool {self.name}: compute.select must be a parameter the model fills, whose enum lists exactly the formulas")
        return self


class ToolsConfig(_M):
    tools: list[ToolSpec]


class OutputSpec(_M):
    format: Literal["text", "table", "draft"] = "text"  # a draft is text the panel shows as a message preview, with a copy button
    columns: list[str] = []
    # The key of the tool's answer that holds the table's rows (a trend's `results`): they are shown exactly as the tool
    # laid them out, under the listed columns that some row fills; the model writes only the text and copies no cell.
    rows_from: str | None = None

    @model_validator(mode="after")
    def _cols(self):
        if self.format == "table" and not self.columns:
            raise ValueError("a table output needs columns")
        if self.rows_from and self.format != "table":
            raise ValueError("rows_from needs a table output")
        return self


class ActSpec(_M):
    """How an act use case turns the user's draft into one confirmed call. The model takes no part in it."""

    tool: str  # the act tool; it runs only after the user confirms, with the values on the confirmation card
    from_draft: str | list[str]  # the draft use case(s) whose most recent draft the card is filled from
    draft_marker: str = "Draft - not sent"  # first line of a draft; not part of the message
    subject_marker: str = "Subject:"  # the line that starts the message; everything after it is the body
    blocked_pattern: str | None = None  # a regular expression; text that still matches it cannot be sent (unfilled placeholders)
    confirm_text: str  # the reply that shows the confirmation card
    needs_draft: str  # the reply when there is no live draft to act on
    done: str  # {to} is filled
    blocked: str  # shown on the card when `blocked_pattern` matches

    @property
    def drafts(self) -> list[str]:
        return [self.from_draft] if isinstance(self.from_draft, str) else list(self.from_draft)

    @model_validator(mode="after")
    def _pattern(self):
        if self.blocked_pattern:
            try:
                re.compile(self.blocked_pattern)
            except re.error as e:
                raise ValueError(f"blocked_pattern: {e}") from None
        return self


class MetricSpec(_M):
    """One line of key figures under an answer, written by the runtime from the tool's `summary` (never by the model)."""

    label: str
    field: str  # a key of the summary: a number or text, a list (joined), or counts by value ("2 held for review")
    detail: str | None = None  # a second key shown in brackets after it, when present


class UseCase(_M):
    id: str
    title: str
    kind: Kind
    examples: list[str] = Field(min_length=1)
    required_slots: list[str] = []
    optional_slots: list[str] = []
    context_slots: dict[str, str] = {}  # slot -> context key supplying it (the open case)
    tools: list[str] = []  # at least one, except for a use case that writes from the previous answer
    max_steps: int = Field(gt=0)
    permissions: list[str] = Field(min_length=1)  # host permission names; the user needs all
    prompt: str = ""  # file in prompts/; an act use case has none (no model runs for it)
    act: ActSpec | None = None  # required for kind "act", not allowed otherwise
    output: OutputSpec = OutputSpec()
    confirmation: Literal["none", "user"] = "none"
    follow_ups: list[str] = []  # next steps offered under a real answer, each worded as the user would type it
    metrics: list[MetricSpec] = []  # key-figure lines added under the answer from the tool's summary; a line without its figure is left out
    empty_message: str | None = None  # the reply when every lookup succeeds but returns nothing; the model's text is not used
    slot_questions: dict[str, str] = {}  # slot -> question to ask when it is missing
    # Offered to the router only when the open screen supplies these context keys (for example a chosen document).
    requires_context: list[str] = []
    # Writes from the conversation's previous answer instead of calling a tool: the runner gives the model that answer
    # (its text and table) as what to write from, and every number in the reply must appear in it.
    from_answer: bool = False

    @model_validator(mode="after")
    def _tools(self):
        if self.from_answer and self.tools:
            raise ValueError(f"{self.id}: a use case that writes from the previous answer calls no tool")
        if not self.from_answer and not self.tools:
            raise ValueError(f"{self.id}: a use case needs at least one tool")
        if self.from_answer and self.kind != "draft":
            raise ValueError(f"{self.id}: only a draft use case writes from the previous answer")
        return self


class RegistryConfig(_M):
    use_cases: list[UseCase]


class RouterConfig(_M):
    prompt: str
    confidence_threshold: float = Field(ge=0, le=1)
    # A line added to the router's instructions when the context holds the key (for example that a document is chosen);
    # the value itself is never sent, so a recorded answer replays for any case or document.
    context_notes: dict[str, str] = {}
    # The use case that answers, while the context holds the key, a message the router cannot place with confidence
    # (for example a misspelt question with a document chosen): it replaces the clarifying question. It acts after the
    # router's answer and is never sent to the model. The first listed key the context holds applies.
    context_fallbacks: dict[str, str] = {}
    # A line added to the router's instructions naming the conversation's previous question ({question}), so a short
    # follow-up ("and last year?") goes to the same use case. Not added when unset, or on a conversation's first question.
    previous_note: str | None = None


class SessionConfig(_M):
    history_token_limit: int = Field(gt=0)
    """The most the earlier turns sent with a question may take (about four characters a token); the oldest go first."""
    summary_threshold: int = Field(gt=0)
    pending_action_ttl_s: int = Field(gt=0)
    max_message_chars: int = Field(2000, gt=0)
    history_turns: int = Field(0, ge=0)
    """Earlier questions and answers of the conversation sent with each new question, after what the lookups returned
    and before the question; 0 sends none (each question stands alone)."""


class GuardsConfig(_M):
    block_repeat_calls: bool = True
    ground_table_cells: bool = True  # every table cell must appear in the tool results
    ground_text_numbers: bool = True  # every number in a read answer's text must appear in the tool results
    default_max_steps: int = Field(4, gt=0)


class ReasonsConfig(_M):
    """Fills {missing} in messages.cannot_do."""

    step_limit: str
    repeat_call: str
    no_data: str
    ungrounded: str
    unavailable: str | None = None  # the host could not be read just now (a failure, not "nothing there"); no_data when not set


class MessagesConfig(_M):
    reasons: ReasonsConfig
    decline: str
    clarify: str
    cannot_do: str  # {found} / {missing} are filled by the runner
    cannot_do_nothing: str | None = None  # the same when nothing was found ({missing} only): "found: nothing" tells nobody anything
    forbidden: str
    context_case_differs: str  # {open} / {named}
    action_expired: str  # a confirmation that lapsed, or belongs to another case
    action_cancelled: str
    no_answer: str | None = None  # a use case that writes from the previous answer, when there is none yet
    model_errors: dict[str, str] = Field(default_factory=dict)
    """What the assistant says when the model could not answer, by the kind of failure; `default` for the rest."""


class RuntimeConfig(_M):
    role: str | None = None  # a file in prompts/ put before every use case's prompt: who the assistant is and how it writes
    router: RouterConfig
    session: SessionConfig
    guards: GuardsConfig = GuardsConfig()
    context_wins: bool = True  # the open case beats a case named in the text
    messages: MessagesConfig


class CopilotConfig(_M):
    host: HostConfig
    llm: LlmConfig
    tools: ToolsConfig
    registry: RegistryConfig
    runtime: RuntimeConfig
    prompts: dict[str, str]
    hash: str

    def tool(self, name: str) -> ToolSpec:
        return next(t for t in self.tools.tools if t.name == name)

    def use_case(self, uid: str) -> UseCase:
        return next(u for u in self.registry.use_cases if u.id == uid)

    def act_for(self, draft_id: str) -> UseCase | None:
        """The act use case that sends what the given draft use case writes."""
        return next((u for u in self.registry.use_cases if u.act and draft_id in u.act.drafts), None)


SECTIONS = {"host": HostConfig, "llm": LlmConfig, "tools": ToolsConfig, "registry": RegistryConfig, "runtime": RuntimeConfig}


def _fallback_errors(host: HostConfig, reg: RegistryConfig, rt: RuntimeConfig) -> list[str]:
    """A context fallback answers from what the context names, so it must be a read use case offered only with that key."""
    errs: list[str] = []
    by_id = {u.id: u for u in reg.use_cases}
    for key, uid in rt.router.context_fallbacks.items():
        where = f"router.context_fallbacks {key}"
        if key not in host.context_keys:
            errs.append(f"router.context_fallbacks key {key!r} is not listed in host.context_keys")
        u = by_id.get(uid)
        if u is None:
            errs.append(f"{where}: {uid!r} is not a use case")
            continue
        if key not in u.requires_context:
            errs.append(f"{where}: {uid} does not require context key {key!r}")
        if u.kind != "read":
            errs.append(f"{where}: {uid} must be a read use case")
    return errs


def _cross_check(host: HostConfig, tools: ToolsConfig, reg: RegistryConfig, rt: RuntimeConfig, prompts: dict[str, str]) -> None:
    errs: list[str] = []
    names = [t.name for t in tools.tools]
    if len(set(names)) != len(names):
        errs.append("duplicate tool names")
    by_name = {t.name: t for t in tools.tools}
    ids = [u.id for u in reg.use_cases]
    if len(set(ids)) != len(ids):
        errs.append("duplicate use case ids")
    if rt.router.prompt not in prompts:
        errs.append(f"router prompt {rt.router.prompt!r} not found in prompts/")
    if rt.role and rt.role not in prompts:
        errs.append(f"role prompt {rt.role!r} not found in prompts/")
    for key in rt.router.context_notes:
        if key not in host.context_keys:
            errs.append(f"router.context_notes key {key!r} is not listed in host.context_keys")
    errs += _fallback_errors(host, reg, rt)
    for u in reg.use_cases:
        slots = set(u.required_slots) | set(u.optional_slots)
        if u.kind != "act" and u.prompt not in prompts:
            errs.append(f"{u.id}: prompt {u.prompt!r} not found in prompts/")
        if (u.kind == "act") != (u.act is not None):
            errs.append(f"{u.id}: `act` is required for an act use case and only allowed there")
        if u.act:
            a = u.act
            t = by_name.get(a.tool)
            if a.tool not in u.tools or t is None or t.kind != "act":
                errs.append(f"{u.id}: act.tool {a.tool!r} must be an act tool the use case lists")
            elif not any(not p.from_slot for p in t.params.values()):
                errs.append(f"{u.id}: act tool {a.tool} has no fields for the user to confirm")
            for draft_id in a.drafts:
                d = next((x for x in reg.use_cases if x.id == draft_id), None)
                if d is None or d.kind != "draft":
                    errs.append(f"{u.id}: act.from_draft {draft_id!r} must be a draft use case")
                elif d.context_slots != u.context_slots:
                    errs.append(f"{u.id}: act and its draft must take the same context slots")
                if sum(1 for x in reg.use_cases if x.act and draft_id in x.act.drafts) > 1:
                    errs.append(f"{u.id}: more than one act use case sends the draft of {draft_id}")
        for tn in u.tools:
            t = by_name.get(tn)
            if t is None:
                errs.append(f"{u.id}: unknown tool {tn!r}")
                continue
            if u.kind == "read" and t.kind != "read":
                errs.append(f"{u.id}: a read use case cannot use the {t.kind} tool {tn}")
            if u.kind != "act" and t.kind == "act":
                errs.append(f"{u.id}: only an act use case can use the act tool {tn}")
            for pn, p in t.params.items():
                if p.from_slot and p.from_slot not in slots and p.from_slot not in RESERVED_SLOTS:
                    errs.append(f"{u.id}: tool {tn} param {pn} needs slot {p.from_slot!r} the use case does not declare")
        if u.output.rows_from and not any(by_name[tn].trend or by_name[tn].compute for tn in u.tools if tn in by_name):
            errs.append(f"{u.id}: output.rows_from needs a tool that lays out rows (trend or compute)")
        used = {p.from_slot for tn in u.tools if tn in by_name for p in by_name[tn].params.values() if p.from_slot}
        if u.from_answer:  # it calls no tool: its slots tie the draft to the open case, for the act that sends it
            used = slots
        for key in u.requires_context:
            if key not in host.context_keys:
                errs.append(f"{u.id}: requires_context key {key!r} is not listed in host.context_keys")
        for slot in sorted(slots - used):
            errs.append(f"{u.id}: slot {slot!r} is not used by any of its tools")
        if u.kind == "act" and u.confirmation != "user":
            errs.append(f"{u.id}: an act use case must require user confirmation")
        for slot, key in u.context_slots.items():
            if slot not in slots:
                errs.append(f"{u.id}: context slot {slot!r} is not a declared slot")
            if key not in host.context_keys:
                errs.append(f"{u.id}: context key {key!r} is not listed in host.context_keys")
        for slot in u.required_slots:
            if slot not in u.slot_questions and slot not in u.context_slots:
                errs.append(f"{u.id}: required slot {slot!r} has no slot_questions entry")
    if errs:
        raise ConfigError("; ".join(errs))


def _read(path: Path):
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"missing configuration file {path.name} in {path.parent}") from None
    except yaml.YAMLError as e:
        raise ConfigError(f"{path.name}: {e}") from None


def load_dir(path: Path | str) -> CopilotConfig:
    path = Path(path)
    raw = {k: _read(path / f"{k}.yaml") for k in SECTIONS}
    prompts = {p.name: p.read_text(encoding="utf-8") for p in sorted((path / "prompts").glob("*.md"))}
    try:
        built = {k: SECTIONS[k].model_validate(v) for k, v in raw.items()}
    except Exception as e:  # pydantic ValidationError carries the field paths
        raise ConfigError(str(e)) from None
    _cross_check(built["host"], built["tools"], built["registry"], built["runtime"], prompts)
    digest = hashlib.sha256(json.dumps([raw, prompts], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return CopilotConfig(**built, prompts=prompts, hash=digest)
