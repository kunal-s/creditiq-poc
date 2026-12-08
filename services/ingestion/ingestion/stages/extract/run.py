"""Stage 4: extract one instance (FRD F-15). Deterministic first, the model for what remains,
every value verified on its page, tables from word positions."""

from __future__ import annotations

import re

from ...config.models import FieldDef, FieldRule, IngestionConfig, ModelTable
from ...contracts import CaseType
from ...llm.recorder import ModelClient
from ...pageindex import Page
from . import llm_extract, llm_tables
from . import extra as extra_data
from . import contract as table_contract
from . import formrows
from . import kwtables, units
from .evidence import evidence_for_lines
from .fields import Found, extract_scalar
from .identifiers import PATTERNS as IDENTIFIER_PATTERNS
from .normalise import normalise, number_forms
from ...util import fold
from .tables import build_table


def _kind(f: FieldDef, rule: FieldRule) -> str:
    return rule.normaliser or {"date": "date", "number": "number", "boolean": "present"}.get(f.type, "text")


def _finish(f: FieldDef, rule: FieldRule, found: Found) -> dict:
    src = found.evidence.source()
    base = {"method": found.method, "source": src, "required": f.required, "key_field": bool(rule.key_field) or f.required}
    if f.type == "array":
        raw_list = found.raw if isinstance(found.raw, list) else [found.raw]
        if f.items and f.items.type == "object":
            keys = [s.name for s in f.items.fields]
            value = [e if isinstance(e, dict) else {keys[0]: e, **{k: None for k in keys[1:]}} for e in raw_list]
            value = [{k: e.get(k) for k in keys} for e in value]
            raw_text = "; ".join(str(e.get(keys[0])) for e in value)
        else:
            value, raw_text = list(raw_list), "; ".join(map(str, raw_list))
        return {**base, "status": "found", "reason": None, "value": value, "raw_text": raw_text}
    raw = str(found.raw)
    if found.corrected:
        # Read by undoing a scan's confusion, confirmed by a check (Story 2.6): the value read, the text as printed,
        # and a person confirms it.
        return {**base, "status": "found", "reason": None, "value": found.corrected, "raw_text": raw,
                "correction": f'printed "{raw}", read as {found.corrected} by a check on this document; please confirm'}
    value, why = normalise(raw, _kind(f, rule))
    if why:
        return {**base, "status": "missing", "reason": why, "value": None, "raw_text": raw}
    return {**base, "status": "found", "reason": None, "value": value, "raw_text": raw}


def _missing(f: FieldDef, rule: FieldRule, reason: str) -> dict:
    return {"status": "missing", "reason": reason, "value": None, "raw_text": None, "method": None, "source": None,
            "required": f.required, "key_field": bool(rule.key_field) or f.required}


def cue_pages(rules: dict[str, FieldRule], names: list[str], pages: list[Page], limit: int, select: str = "count") -> list[Page]:
    """Story 6.7: the pages the model reads for the fields `names`: the first page, and the `limit` pages on which the
    most of those fields have a cue (an alias, a pattern, or the identifier's own form), in page order. A document
    of no more pages than that is read whole; with no cue anywhere, its first pages are read."""
    if len(pages) <= limit + 1:
        return pages
    if select == "cover":
        return _cover_pages(rules, names, pages, limit)
    scored = list(zip(cue_scores(rules, names, pages[1:]), pages[1:]))
    best = [p for s, p in sorted(scored, key=lambda x: (-x[0], x[1].no)) if s > 0][:limit]
    if not best:
        return pages[:limit + 1]
    keep = {pages[0].no} | {p.no for p in best}
    return [p for p in pages if p.no in keep]


def _cover_pages(rules: dict[str, FieldRule], names: list[str], pages: list[Page], limit: int) -> list[Page]:
    """llm.fill_pages_select `cover`: the first page, then, one at a time, the page with cues for the most fields no page
    chosen so far has (at equal count, the page whose fields have the fewest other pages with a cue, then the earlier
    page), until every field with a cue on a later page has one or `limit` pages are chosen. A field with no cue at all
    may be on any page: when one is asked for, the pages left are the ones with cues for the most fields (`count`)."""
    rest = pages[1:]
    cues = _cues(rules, names)
    hits = {n: {p.no for p in rest if any(rx.search(p.text()) for rx in rxs)} for n, rxs in cues.items()}
    open_ = {n: h for n, h in hits.items() if h}
    if not open_:
        return pages[:limit + 1]
    chosen: set[int] = set()
    while open_ and len(chosen) < limit:
        def gain(p: Page) -> tuple:
            mine = [n for n, h in open_.items() if p.no in h]
            return len(mine), sum(1 / len(open_[n]) for n in mine), -p.no
        best = max((p for p in rest if p.no not in chosen), key=gain)
        if gain(best)[0] == 0:
            break
        chosen.add(best.no)
        open_ = {n: h for n, h in open_.items() if best.no not in h}
    if any(n not in cues for n in names):
        counts = {p.no: sum(1 for h in hits.values() if p.no in h) for p in rest}
        for p in sorted(rest, key=lambda p: (-counts[p.no], p.no)):
            if len(chosen) >= limit or counts[p.no] == 0:
                break
            chosen.add(p.no)
    return [p for p in pages if p.no == pages[0].no or p.no in chosen]


def _cues(rules: dict[str, FieldRule], names: list[str]) -> dict[str, list[re.Pattern]]:
    """Each field's cues (its aliases, patterns and identifier form), for the fields that have any."""
    out: dict[str, list[re.Pattern]] = {}
    for n in names:
        rule = rules.get(n, FieldRule())
        rxs = [re.compile(a, re.I) for a in rule.aliases] + [re.compile(p.regex, re.I | re.M) for p in rule.pattern_list()]
        if rule.identifier and rule.identifier in IDENTIFIER_PATTERNS:
            rxs.append(re.compile(IDENTIFIER_PATTERNS[rule.identifier]))
        if rxs:
            out[n] = rxs
    return out


def cue_scores(rules: dict[str, FieldRule], names: list[str], pages: list[Page]) -> list[int]:
    """For each page, how many of the fields `names` have a cue on it (an alias, a pattern, the identifier's form)."""
    cues: list[list[re.Pattern]] = []
    for n in names:
        rule = rules.get(n, FieldRule())
        rxs = [re.compile(a, re.I) for a in rule.aliases] + [re.compile(p.regex, re.I | re.M) for p in rule.pattern_list()]
        if rule.identifier and rule.identifier in IDENTIFIER_PATTERNS:
            rxs.append(re.compile(IDENTIFIER_PATTERNS[rule.identifier]))
        if rxs:
            cues.append(rxs)
    return [sum(1 for rxs in cues if any(rx.search(p.text()) for rx in rxs)) for p in pages]


def _by_rules(cfg: IngestionConfig, f: FieldDef, rule: FieldRule, pages: list[Page]) -> tuple[dict, list[str]] | None:
    """A field read by its rules (identifier, aliases, patterns): the field's entry and the lines it claims; None when
    it has no rule or the rules find nothing."""
    if not (rule.identifier or rule.aliases or rule.patterns):
        return None
    accept = None if f.type == "array" else (lambda c, k=_kind(f, rule): normalise(str(c.raw), k)[1] is None)
    found = extract_scalar(rule, pages, accept, cfg.fields.identifier_reading)
    if not found:
        return None
    return _finish(f, rule, found), list(found.evidence.line_ids)


def _extract_instance(cfg: IngestionConfig, doc_type: str, pages: list[Page], model: ModelClient | None,
                     prompt: str = "extract", subs: dict[str, str] | None = None) -> dict:
    td = cfg.document_types.by_id()[doc_type]
    rules = cfg.fields.types.get(doc_type)
    rules_f = rules.fields if rules else {}
    out_fields: dict[str, dict] = {}
    claimed: set[str] = set()
    pending: list[FieldDef] = []
    model_first = bool(rules and rules.extraction == "model" and model is not None)
    for f in td.schema_.fields:
        rule = rules_f.get(f.name, FieldRule())
        if model_first and not rule.identifier and rule.llm is not False:
            out_fields[f.name] = _missing(f, rule, "not_found")
            pending.append(f)
            continue
        got = _by_rules(cfg, f, rule, pages)
        if got is not None:
            out_fields[f.name] = got[0]
            if got[0]["status"] == "found":
                claimed.update(got[1])
                continue
        else:
            out_fields[f.name] = _missing(f, rule, "not_found")
        allowed = rule.llm is True or (rule.llm is None and cfg.llm.fill == "missing")
        if allowed and model is not None and rule.llm is not False:
            pending.append(f)

    trace: list[dict] = []
    if pending and model is not None:
        hints = {f.name: rules_f.get(f.name, FieldRule()).llm_hint for f in pending}
        read = cue_pages(rules_f, [f.name for f in pending], pages, cfg.llm.fill_pages, cfg.llm.fill_pages_select) if model_first else pages
        found, reasons, trace = llm_extract.fill(cfg, td.display_name, pending, hints, read, model, prompt, subs)
        for f in pending:
            rule = rules_f.get(f.name, FieldRule())
            if f.name in found:
                out_fields[f.name] = _finish(f, rule, found[f.name])
                claimed.update(found[f.name].evidence.line_ids)
            elif f.name in reasons:
                out_fields[f.name] = _missing(f, rule, reasons[f.name])
                # The model could not be asked (unavailable, or no recording to replay): a model-first field is then
                # read by its rules, as it is when no model is configured. Its reason stays when they find nothing.
                if model_first and reasons[f.name].startswith("model_unavailable:"):
                    got = _by_rules(cfg, f, rule, pages)
                    if got is not None and got[0]["status"] == "found":
                        out_fields[f.name] = got[0]
                        claimed.update(got[1])
    elif pending and model is None:
        for f in pending:
            out_fields[f.name]["reason"] = "not_found"

    tables: dict[str, dict] = {}
    trules = rules.tables if rules else {}
    for t in td.schema_.tables:
        tr = trules.get(t.name) or []
        if not tr and not (rules and t.name in rules.table_keywords):
            tables[t.name] = {"status": "missing", "reason": "no_rule", "columns": [c.name for c in t.columns], "rows": [], "source": None, "repairs": [], "unparsed": 0, "method": "rules"}
            continue
        variants = tr if isinstance(tr, list) else [tr]
        kt = rules.table_keywords.get(t.name) if rules else None
        spec = rules.model_tables.get(t.name) if rules else None
        shown = None
        if spec is None and kt is not None and kt.model:
            # No header found: the model maps the table from the pages the keyword scorer chooses for it.
            spec = ModelTable(label_column=kt.label, hints=kt.hints, max_pages=kt.model_pages)
            shown = kwtables.candidate_pages(cfg, kt, pages)

        def by_model() -> object:
            # The model maps the rows, and code reads every value from the page (llm_tables).
            got, table_trace = llm_tables.map_table(cfg, td.display_name, t.name, t.description or t.name, t.columns, spec,
                                                    pages, model, dash_is_zero=any(v.dash_is_zero for v in variants)
                                                    or bool(kt and kt.dash_is_zero), shown=shown)
            trace.extend(table_trace)
            return got

        contract = rules.table_contracts.get(t.name) if rules else None
        verdict = None
        if contract is None:
            # By its headings first (any layout); the configured layouts stay as a fallback until they are retired.
            res = kwtables.read(cfg, kt, t.columns, pages, list(rules.table_keywords.values())) if kt else None
            if res is None:
                res = next((r for v in variants if (r := build_table(v, t.columns, pages, cfg.routing.reading))), None)
                if res is not None:
                    res.method = "layout"
            if res is None and spec is not None and model is not None:
                res = by_model()
        else:
            # Every reader proposes the table and its contract chooses: the header under the part's title (as the
            # table has always been read), every other header its headings name, each configured layout, and the model
            # only when none of those meets the contract. A header found without the part's title above it counts only
            # when its reading holds a row the table must have: otherwise it is some other table of the document.
            others = list(rules.table_keywords.values())
            readings = []
            if kt and kt.form is not None:
                # A statutory form's rows (formrows.py): each schedule it prints proposes the table.
                readings += formrows.readings(cfg, kt, t.columns, pages, others)
            if kt and not (kt.form is not None and kt.form.only):
                titled = kwtables.read(cfg, kt, t.columns, pages, others)
                readings += [titled] if titled is not None else []
                held = {tuple(titled.claimed[:3])} if titled is not None else set()
                # Read from where the figures line up first (bands.py), then from each header the headings name.
                readings += [r for r in kwtables.band_readings(cfg, kt, t.columns, pages, others)
                             + kwtables.candidates(cfg, kt, t.columns, pages, others)
                             if tuple(r.claimed[:3]) not in held and table_contract.holds_any(contract, r.rows)]
            for v in variants:
                if (r := build_table(v, t.columns, pages, cfg.routing.reading)) is not None:
                    r.method = "layout"
                    readings.append(r)
            res, verdict, seen = table_contract.choose(contract, readings)
            # The model is asked only when no reading by code holds the rows the table must have. A reading that holds
            # them and whose sums do not add up is kept and reported: the document itself may not add up, and a mapping
            # that does (another pair of year columns, say) is not a better reading of it.
            if (verdict is None or verdict["missing"] or verdict["rows"] < contract.min_rows) and spec is not None and model is not None:
                if (mapped := by_model()) is not None:
                    res, verdict, more = table_contract.choose(contract, ([res] if res is not None else []) + [mapped])
                    seen += more[-1:]
            trace.append({"table": t.name, "contract": "met" if verdict and verdict["met"] else "not_met" if verdict else "not_found",
                          "chosen": {"method": res.method, "page": res.page_start} if res is not None else None,
                          "readings": seen[:20], "readings_total": len(seen)})
        if res is None:
            tables[t.name] = {"status": "missing", "reason": "table_not_found", "columns": [c.name for c in t.columns], "rows": [], "source": None, "repairs": [], "unparsed": 0, "method": "rules"}
            continue
        claimed.update(res.claimed)
        src = {"sheet": res.sheet} if res.sheet else {"page_start": res.page_start, "page_end": res.page_end, "bbox": res.bbox}
        tables[t.name] = {"status": "found", "reason": None, "columns": res.columns, "rows": res.rows, "source": src, "repairs": res.repairs, "unparsed": res.unparsed, "method": res.method}
        if verdict is not None:
            tables[t.name]["contract"] = {**{k: v for k, v in verdict.items() if k != "unparsed"}, "summary": table_contract.summary(verdict)}
    _unit(cfg, td, rules, pages, out_fields, tables)
    extra, more = extra_data.collect(pages, claimed, cfg.routing.reading.column_gap, cfg.fields.extra_data, model,
                                     cfg.llm.prompts.get("describe_table"))
    return {"fields": out_fields, "tables": tables, "trace": trace + more, "extra": extra}


def _unit(cfg: IngestionConfig, td, rules, pages: list[Page], out_fields: dict, tables: dict) -> None:
    """The unit the document's amounts are printed in (fields.yaml units): stated in a table's caption or a page's
    title lines. It fills `amount_unit` when the field's own rules found none, as the engine's name for it; a value
    they found is put in that name. A type that must state its unit and does not is marked so, never read as rupees."""
    names = {f.name for f in td.schema_.fields}
    if "amount_unit" not in names:
        return
    before: dict[int, int] = {}
    for t in tables.values():
        rows = t.get("rows") or []
        src = rows[0].get("source", {}) if rows else {}
        page = next((p for p in pages if p.no == src.get("page")), None)
        ids = src.get("line_ids") or []
        if page and ids:
            idx = next((i for i, l in enumerate(page.content_lines()) if l.id == ids[0]), None)
            if idx is not None:
                before[page.no] = max(before.get(page.no, -1), idx - 1)
    zones = {}
    if cfg.keywords:
        from .. import keywords as K
        zones = {p.no: [l for l, z in K.line_zones(cfg.keywords, p) if z in ("title", "footer")] for p in pages}
    f = out_fields.get("amount_unit") or {}
    # The unit the statements' own captions print (the lines above the tables read) comes first: it is the unit their
    # figures are in. A unit the document states elsewhere (its field rules found it) counts when no caption states one;
    # where the two differ the captions' stands and a person confirms it (a side table "in lakhs" in a report in crores).
    caption = units.find(pages, cfg.fields.units, before, None) if before else None
    elsewhere = None
    if f.get("status") == "found":
        elsewhere = units.in_line(f"in {f.get('raw_text') or f.get('value')}", cfg.fields.units)
        if caption is None:
            if elsewhere:
                f["value"] = elsewhere
            return
    got = caption or units.find(pages, cfg.fields.units, before, zones)
    if got is None:
        if td.document_type in cfg.fields.units.required:
            out_fields["amount_unit"] = {**f, "status": "missing", "reason": "unit_not_stated", "value": None}
        return
    page = next(p for p in pages if p.no == got.page)
    line = next(l for l in page.content_lines() if l.id == got.line_id)
    found = Found(got.text, "pattern", evidence_for_lines(page, [(line, 0, len(line.text))]))
    rule = (rules.fields.get("amount_unit") if rules else None) or FieldRule()
    fd = next(x for x in td.schema_.fields if x.name == "amount_unit")
    out_fields["amount_unit"] = {**_finish(fd, rule, found), "value": got.name}
    if elsewhere and elsewhere != got.name:
        out_fields["amount_unit"]["correction"] = (f'the statements print "{got.text}" (page {got.page}); the document also says '
                                                   f'"{f.get("raw_text")}" (page {(f.get("source") or {}).get("page")}): please confirm')


def _extract_case_type(cfg: IngestionConfig, ct: CaseType, pages: list[Page], model: ModelClient | None) -> dict:
    """A document of a case document type (F-09.8, F-15.8): only the model reads it, since no rule in the
    published configuration knows the type. Named fields are read with the extraction prompt, each a key
    field; with none named, the model proposes the fields itself and every one is marked discovered."""
    out: dict[str, dict] = {}
    trace: list[dict] = []
    if ct.fields:
        defs = [FieldDef(name=f.name, type="string") for f in ct.fields]
        rule = FieldRule(key_field=True)
        for f in defs:
            out[f.name] = {**_missing(f, rule, "not_found" if model is not None else "no_model"), "origin": "named"}
        if model is not None:
            found, reasons, trace = llm_extract.fill(cfg, ct.name, defs, {f.name: f.hint for f in ct.fields}, pages, model)
            for f in defs:
                if f.name in found:
                    out[f.name] = {**_finish(f, rule, found[f.name]), "origin": "named"}
                elif f.name in reasons:
                    out[f.name] = {**_missing(f, rule, reasons[f.name]), "origin": "named"}
    elif model is not None:
        found, trace = llm_extract.discover(cfg, ct.name, ct.description, pages, model)
        rule = FieldRule()
        for name, (label, got) in found.items():
            out[name] = {**_finish(FieldDef(name=name, type="string"), rule, got), "origin": "discovered", "label": label}
    gaps = _gap_fields(cfg, ct, pages, model, taken=set(out), trace=trace)
    # A gap field the model also proposed under its own label is one fact: kept under the gap field's
    # name, which the checks read, with the document's label.
    for gname, g in gaps.items():
        same = [k for k, f in out.items() if f.get("origin") == "discovered" and f["status"] == "found"
                and fold(str(f["raw_text"])) == fold(str(g["raw_text"]))]
        if same:
            g["label"] = out[same[0]].get("label")
            for k in same:
                del out[k]
    out.update(gaps)
    return {"fields": out, "tables": {}, "trace": trace}


def _gap_fields(cfg: IngestionConfig, ct: CaseType, pages: list[Page], model: ModelClient | None, *,
                taken: set[str], trace: list[dict]) -> dict[str, dict]:
    """F-15.9: the published gap fields, read the same way from every such document: identifiers by
    pattern first, then the model with each field's hint. A field the person named, or the model
    proposed under the same name, is read once. Only values found are reported."""
    out: dict[str, dict] = {}
    pending: list[FieldDef] = []
    for name, rule in cfg.fields.gap_fields.items():
        if name in taken:
            continue
        f = FieldDef(name=name, type="string")
        found = extract_scalar(rule, pages, lambda c, k=_kind(f, rule): normalise(str(c.raw), k)[1] is None,
                               cfg.fields.identifier_reading) if (rule.identifier or rule.aliases or rule.patterns) else None
        done = _finish(f, rule, found) if found else None
        if done and done["status"] == "found":
            out[name] = {**done, "origin": "gap"}
        elif model is not None and rule.llm is not False:
            pending.append(f)
    if pending and model is not None:
        hints = {f.name: cfg.fields.gap_fields[f.name].llm_hint for f in pending}
        found, _, more = llm_extract.fill(cfg, ct.name, pending, hints, pages, model)
        trace.extend(more)
        for f in pending:
            if f.name in found:
                done = _finish(f, cfg.fields.gap_fields[f.name], found[f.name])
                if done["status"] == "found":
                    out[f.name] = {**done, "origin": "gap"}
    return out


def extract_instance(cfg: IngestionConfig, doc_type: str, pages: list[Page], model: ModelClient | None,
                     prompt: str = "extract", subs: dict[str, str] | None = None) -> dict:
    """One document's fields and tables, its amounts read in the configured number forms (fields.yaml numbers)."""
    with number_forms(cfg.fields.numbers):
        return _extract_instance(cfg, doc_type, pages, model, prompt, subs)


def extract_case_type(cfg: IngestionConfig, ct: CaseType, pages: list[Page], model: ModelClient | None) -> dict:
    with number_forms(cfg.fields.numbers):
        return _extract_case_type(cfg, ct, pages, model)
