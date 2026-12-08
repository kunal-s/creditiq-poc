"""Page typing (FRD F-08.1, F-09; decision 14; Epic 3 of the classification restructure).

Each page, and each section of a page that a title opens, is typed on its own by the keyword lists
(config/ingestion/keywords.yaml), in this order:

1. Index pages. A page whose titles name `index_min_types` types or more is a cover or index, not each of them.
2. Categories. The categories whose types place a page among the first `categories.first_pages` pages, then the next
   ones if none does; every category that does is kept.
3. Keywords. Each section is placed within the chosen categories' types; one that does not place is tried against
   every type, and its type's category joins the chosen ones. Where look-alike types share a part (audited and
   provisional statements share the balance sheet), the run of sections they share decides, by each type's own words.
4. Continued. An untitled section at the head of a page continues the type the page before ended with (a table running
   onto the next page; the closing pages of a document), also when its words alone would place it as another type that
   the page before's type shares words with (step 3b).
5. Gap fill. An unplaced page between pages of one type, up to `max_gap` pages, takes that type; any number of
   them do when they share the pages' running header or footer (furniture.py).
6. The model, one page at a time, with the page's lines and the closed list; a title warning on the page for the type
   it names overrules it. Its answers are recorded and replayed like every model call.
7. What is left stays unplaced, with its three best guesses.

A page may carry several types: the end of the balance sheet and the start of the profit and loss on one page, each in
its own section. Documents are the runs of pages that carry one type."""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass, field

from ..config.models import IngestionConfig
from ..llm.provider import ModelError, ModelRequest
from ..llm.recorder import ModelClient
from ..llm.schema_gen import classify_schema
from ..pageindex import Page
from . import keywords as K


@dataclass
class Section:
    page: int
    lines: list                      # the page's content lines in this section
    titled: bool                     # opened by a title of some part
    types: list[str] = field(default_factory=list)
    placed_by: str | None = None     # keywords | all_types | continued | gap | model | index
    score: float = 0.0
    candidates: list[tuple[str, float]] = field(default_factory=list)
    signals: dict = field(default_factory=dict)
    note: str | None = None


@dataclass
class PageTyping:
    pages: dict[int, list[Section]]
    categories: list[str]
    trace: list[dict]
    cfg: IngestionConfig

    def types_of(self, no: int) -> list[str]:
        out: list[str] = []
        for s in self.pages.get(no, []):
            out += [t for t in s.types if t not in out]
        return out

    def page_info(self, no: int) -> dict:
        secs = self.pages.get(no, [])
        placed = [s for s in secs if s.types]
        cands = max(secs, key=lambda s: s.score).candidates if secs else []
        return {"types": self.types_of(no), "placed_by": placed[0].placed_by if placed else None,
                "type_candidates": [{"type": t, "score": s} for t, s in cands[:3]],
                "sections": [{"first_line": s.lines[0].idx if s.lines else 0, "types": s.types, "placed_by": s.placed_by,
                              "part": (s.signals or {}).get("part")} for s in secs] if len(secs) > 1 else []}


def _sub_page(kw, page: Page, lines: list) -> Page:
    """A section as a page of its own, its zones those its lines have on the whole page. A section that is the whole
    page is the page itself, so what is worked out on it (its zones and part scores) is kept for later stages."""
    labels = {id(l): z for l, z in K.line_zones(kw, page)}
    if len(lines) == len(labels) and all(id(l) in labels for l in lines):
        return page
    sub = dataclasses.replace(page, words=[w for l in lines for w in l.words], lines=list(lines))
    sub._kw_lines = [(l, labels.get(id(l), "body")) for l in lines]  # type: ignore[attr-defined]
    sub._furniture = getattr(page, "_furniture", {})  # type: ignore[attr-defined]
    return sub


def _titles_of(kw, text: str) -> set[str]:
    """The parts whose title phrases a title line holds."""
    z = K.Zones(text, "", "", confused=kw.settings.matching.confused_digits)
    return {pn for pn, p in kw.parts.items() if any(K._found(kw, e, z, "title") for e in p.title)}




def _sections(kw, page: Page) -> list[tuple[list, bool]]:
    """The page cut at each title line that opens a part below the page's first lines: (lines, opened by a title)."""
    labelled = K.line_zones(kw, page)
    heads = [i for i, (l, z) in enumerate(labelled) if z == "title" and _titles_of(kw, l.text)]
    # Title lines in a row are one heading; the page's own heading (before any body line) does not cut it.
    first_body = next((i for i, (_, z) in enumerate(labelled) if z == "body"), len(labelled))
    cuts = [i for i in heads if i > first_body and (i - 1) not in heads]
    if not cuts:
        return [([l for l, _ in labelled], bool(heads))]
    out, start = [], 0
    for c in cuts:
        if c > start:
            out.append(([l for l, _ in labelled[start:c]], start == 0 and any(h < first_body for h in heads)))
        start = c
    out.append(([l for l, _ in labelled[start:]], True))
    return out


def _scores(cfg: IngestionConfig, sub: Page) -> list[dict]:
    return K.score_types(cfg, [sub])


def _candidates(cfg: IngestionConfig, ranked: list[dict], allowed: set[str] | None) -> list[dict]:
    s = cfg.keywords.settings  # type: ignore[union-attr]
    pool = [r for r in ranked if r["eligible"] and (allowed is None or r["type"] in allowed)]
    if not pool:
        return []
    best = pool[0]["score"]
    return [r for r in pool if r["score"] >= s.page_threshold and r["score"] >= best - s.margin]


def type_pages(cfg: IngestionConfig, pages: list[Page], model: ModelClient | None) -> PageTyping:
    kw = cfg.keywords
    assert kw is not None
    s = kw.settings
    by_id = cfg.document_types.by_id()
    enabled = cfg.document_types.enabled_ids()
    real = [p for p in pages if not p.blank]
    trace: list[dict] = []

    # 1. Index and cover pages: titles of many parts, of more than one document type's family.
    out: dict[int, list[Section]] = {}
    index_pages = set()
    from . import furniture
    for p in real:
        parts = _titles_of(kw, K.zones(kw, p).title)
        owners = {frozenset(t for t, tt in kw.types.items() if pn in tt.parts and t in enabled) for pn in parts}
        # A page whose running header (the file's own, printed on its other pages too) is the title of a document is a
        # page of that document, not a cover: a list of the documents enclosed, on the application form's third page.
        headed = _titles_of(kw, " ".join(l.text for l in furniture.lines(p, "top")))
        if headed & set(kw.parts):
            continue
        if len(parts) >= s.index_min_types and len({min(o) for o in owners if o}) >= 2:
            index_pages.add(p.no)
            out[p.no] = [Section(p.no, p.content_lines(), True, [], "index", 0.0,
                                 note=f"titles {len(parts)} parts of several documents: a cover or index page")]

    # Every section scored against every enabled type once.
    secs: list[tuple[Section, Page, list[dict]]] = []
    for p in real:
        if p.no in index_pages:
            continue
        out[p.no] = []
        for lines, titled in _sections(kw, p):
            sub = _sub_page(kw, p, lines)
            sec = Section(p.no, lines, titled)
            ranked = _scores(cfg, sub)
            sec.candidates = [(r["type"], r["score"]) for r in ranked[:3]]
            sec.score = ranked[0]["score"] if ranked else 0.0
            out[p.no].append(sec)
            secs.append((sec, sub, ranked))

    # 2. Categories, from the first pages, then the next ones.
    cat_of = {t: by_id[t].category for t in by_id}
    chosen: list[str] = []
    first = [no for no in sorted(out) if no not in index_pages]
    for start in range(0, len(first), s.categories.first_pages):
        window = set(first[start:start + s.categories.first_pages])
        for sec, _, ranked in secs:
            if sec.page in window:
                for r in ranked:
                    if r["eligible"] and r["score"] >= s.categories.threshold and cat_of[r["type"]] not in chosen:
                        chosen.append(cat_of[r["type"]])
        if chosen:
            break
    trace.append({"step": "categories", "chosen": list(chosen)})

    # 3. Keywords: within the chosen categories, then against every type.
    for sec, _, ranked in secs:
        allowed = {t for t in enabled if cat_of[t] in chosen}
        cands = _candidates(cfg, ranked, allowed)
        how = "keywords"
        if not cands:
            cands = _candidates(cfg, ranked, None)
            how = "all_types"
            if cands and cat_of[cands[0]["type"]] not in chosen:
                chosen.append(cat_of[cands[0]["type"]])
        if cands:
            # Look-alikes that share the part stay candidates: the run they are in decides between them (a profit and
            # loss under a "provisional financial statements" heading is provisional), not this section alone.
            part = cands[0]["signals"].get("part")
            mates = [r["type"] for r in ranked if part and r["type"] not in [c["type"] for c in cands]
                     and part in kw.types[r["type"]].parts and not r["signals"]["contrary"]
                     and (how == "all_types" or r["type"] in allowed)]
            sec.types = [c["type"] for c in cands] + mates
            sec.placed_by = how
            sec.signals = cands[0]["signals"]
    # Look-alikes that share a part: the run of sections whose candidates overlap decides, by each type's own words.
    order = [sec for sec, _, _ in secs]
    subs = {id(sec): sub for sec, sub, _ in secs}
    i = 0
    while i < len(order):
        if len(order[i].types) <= 1:
            i += 1
            continue
        group = set(order[i].types)
        j = i
        while j + 1 < len(order) and set(order[j + 1].types) & group:
            j += 1
            group |= set(order[j].types)
        run = order[i:j + 1]
        ranked = [r for r in K.score_types(cfg, [subs[id(x)] for x in run]) if r["type"] in group and r["eligible"]]
        keep = [ranked[0]["type"]] if ranked else []
        for x in run:
            if len(x.types) > 1:
                x.types = [t for t in x.types if t in keep]
                if not x.types:
                    x.placed_by = None
        i = j + 1

    # A section of a type whose parts are all another's, next to a section of that other type, carries both: an
    # acknowledgement filed with its computation is the acknowledgement and part of the return.
    for k, sec in enumerate(order):
        for nb in (order[k - 1] if k else None, order[k + 1] if k + 1 < len(order) else None):
            if nb is None:
                continue
            for t in list(nb.types):
                if t not in sec.types and any(K.within(cfg, u, t) for u in sec.types):
                    sec.types.append(t)

    # 3b. Continuity: an untitled section at the head of a page that its words alone place as another type than the page
    # before ended with continues the page before when that type's words are on it too, or when the page states no
    # period, account or person of its own for the other type (a return's later pages print the tax columns another
    # return also prints; a computation page follows its acknowledgement). A page opens another document by a title
    # or an identity of its own.
    from . import identity
    scores = {id(sec): {r["type"]: r["score"] for r in ranked} for sec, _, ranked in secs}
    by_page = {p.no: p for p in real}

    def own_identity(page: Page, types: list[str]) -> bool:
        """Whether the page states a period, account or person of its own for any of these types."""
        return any(identity._key_of(cfg, identity.rule_of(cfg, t), page) for t in types)

    last: list[str] = []
    for no in sorted(out):
        page_secs = out[no]
        if not page_secs or page_secs[0].placed_by == "index":
            last = []
            continue
        head = page_secs[0]
        if (last and head.types and not head.titled and head.placed_by in ("keywords", "all_types")
                and not set(head.types) & set(last)
                and (any(scores.get(id(head), {}).get(t, 0) > 0 for t in last)
                     or not own_identity(by_page[no], head.types))):
            head.note = (f"continues the page before ({', '.join(last)}): no title of its own, though its words also "
                         f"read as {', '.join(head.types)}")
            head.types, head.placed_by = list(last), "continued"
        last = next((x.types for x in reversed(page_secs) if x.types), last)

    # 4. Continued: an untitled section at a page's head takes the type the page before ended with.
    prev_last: list[str] = []
    for no in sorted(out):
        page_secs = out[no]
        if page_secs and page_secs[0].placed_by != "index":
            head = page_secs[0]
            if not head.types and not head.titled and prev_last:
                head.types, head.placed_by = list(prev_last), "continued"
            prev_last = next((x.types for x in reversed(page_secs) if x.types), prev_last if not page_secs else [])
        else:
            prev_last = []
    _carry_through_continuations(cfg, [x for no in sorted(out) for x in out[no]])

    # 5. Gap fill: unplaced pages between pages of one type: up to `max_gap` of them, or any number when they and the
    # pages either side print the same running header or footer (furniture.py): one document's pages.
    from . import furniture
    nos = sorted(out)
    page_of = {p.no: p for p in real}

    def shared(lo: int, hi: int) -> bool:
        common = None
        for m in range(lo, hi + 1):
            ks = furniture.keys(page_of[nos[m]]) if nos[m] in page_of else set()
            common = ks if common is None else common & ks
        return bool(common)

    for k, no in enumerate(nos):
        if any(x.types for x in out[no]) or out[no] and out[no][0].placed_by == "index":
            continue
        before = next((out[nos[m]] for m in range(k - 1, -1, -1)), None)
        for g in range(1, len(nos) - k):
            after = out[nos[k + g]]
            if any(x.types for x in after):
                left = next((x.types for x in reversed(before or []) if x.types), None)
                right = next((x.types for x in after if x.types), None)
                near = g <= s.max_gap or (k > 0 and shared(k - 1, k + g))
                if near and left and left == right and all(not any(x.types for x in out[nos[m]]) for m in range(k, k + g)):
                    for m in range(k, k + g):
                        for x in out[nos[m]]:
                            x.types, x.placed_by = list(left), "gap"
                break

    # 5b. Bound by a running line: within pages that print the same running header or footer and open as a type that
    # `contains` other types' parts, a section placed as one of them is that type's (furniture.binds).
    if s.zones.furniture.binds:
        _bind(cfg, out, [page_of[no] for no in nos if no in page_of and no not in index_pages], trace)

    # 6. The model, one page at a time.
    if model is not None:
        by_no = {p.no: p for p in real}
        for no in nos:
            if no in index_pages or any(x.types for x in out[no]):
                continue
            answer = _ask(cfg, by_no[no], model)
            trace.append({"step": "model", "page": no, **answer})
            t = answer.get("type")
            if t:
                why = _ruled_out(cfg, by_no[no], t)
                if why:
                    for x in out[no]:
                        x.note = f"the model named {t}, but the page carries {why}"
                    continue
                for x in out[no]:
                    x.types, x.placed_by = [t], "model"
                    x.note = answer.get("reason")
    return PageTyping(out, chosen, trace, cfg)


def _binding_keys(cfg: IngestionConfig, page: Page) -> set[str]:
    """The page's running lines that can bind pages into one document: those naming something beyond a page number."""
    from . import furniture

    f = cfg.keywords.settings.zones.furniture  # type: ignore[union-attr]
    ignore = {w.casefold() for w in f.bind_ignore}
    return {k for k in furniture.keys(page)
            if len([w for w in re.findall(r"[^\W\d_]+", k) if w not in ignore]) >= f.bind_min_words}


def _bind(cfg: IngestionConfig, out: dict[int, list[Section]], pages: list[Page], trace: list[dict]) -> None:
    kw = cfg.keywords
    assert kw is not None
    spans: list[list[Page]] = []
    span: list[Page] = []
    common: set[str] = set()
    for p in pages:
        ks = _binding_keys(cfg, p)
        if span and span[-1].no == p.no - 1 and common & ks:
            span.append(p)
            common &= ks
        else:
            if len(span) > 1:
                spans.append(span)
            span, common = ([p], ks) if ks else ([], set())
    if len(span) > 1:
        spans.append(span)
    for span in spans:
        secs = [x for p in span for x in out.get(p.no, [])]
        opener = next((x for x in secs if x.types), None)
        container = next((t for t in (opener.types if opener else []) if kw.types[t].contains), None)
        if container is None:
            continue
        mine = set(kw.types[container].parts) | set(kw.types[container].contains)
        # The types made of the parts it contains are what its schedules look like (audited statements, for a return's
        # balance sheet): placed as one of them, a section of these pages is the container's.
        lookalike = {t for t, tt in kw.types.items() if set(tt.parts) & set(kw.types[container].contains)}
        moved, prev_mine = [], True
        for x in secs:
            part = (x.signals or {}).get("part")
            ours = (container in x.types or not x.types or part in mine
                    or (x.placed_by in ("continued", "gap") and prev_mine)
                    or all(t in lookalike or K.within(cfg, t, container) for t in x.types))
            if ours and container not in x.types:
                x.note = (f"prints the running line of the {container} it sits in"
                          + (f", whose form holds {', '.join(x.types)} pages" if x.types else ""))
                x.types, x.placed_by = [container], "continued"
                moved.append(x.page)
            prev_mine = ours
        trace.append({"step": "bound", "type": container, "pages": [span[0].no, span[-1].no], "moved": sorted(set(moved))})


def _carry_through_continuations(cfg: IngestionConfig, order: list[Section]) -> None:
    """A section that continues the page before, followed by a section of a type that holds its own (an assessee's
    details above the "Computation of Total Income" title, after the acknowledgement), carries that type too, and so do
    the sections it continues, back to the one that opened them: the acknowledgement and its computation are one
    return. Only along that continuation: an acknowledgement with a title of its own is not joined to a later one's
    computation."""
    for k, sec in enumerate(order):
        if sec.placed_by != "continued" or k + 1 >= len(order):
            continue
        for t in order[k + 1].types:
            if t in sec.types or not any(K.within(cfg, u, t) for u in sec.types):
                continue
            own = set(sec.types)
            sec.types.append(t)
            for m in range(k - 1, -1, -1):
                back = order[m]
                if not own & set(back.types):
                    break
                if t not in back.types:
                    back.types.append(t)
                if back.placed_by != "continued":
                    break


def _ruled_out(cfg: IngestionConfig, page: Page, doc_type: str) -> str | None:
    """The title warning on the page that rules `doc_type` out: its own, or one on every one of its parts."""
    kw = cfg.keywords
    assert kw is not None
    own = K.score_words(kw, kw.types[doc_type], K.zones(kw, page)).ruled_out if kw.types[doc_type].has_words() else None
    if own:
        return own
    ps = K.part_scores(kw, page)
    outs = [ps[pn].ruled_out for pn in kw.types[doc_type].parts]
    return outs[0] if outs and all(outs) else None


def _ask(cfg: IngestionConfig, page: Page, model: ModelClient) -> dict:
    offered = [d for d in cfg.document_types.documents if d.enabled]
    ids = [d.document_type for d in offered]
    types = "\n".join(f"- {d.document_type}: {d.display_name} ({d.category})" for d in offered)
    lines, budget = [], cfg.llm.classify_chars
    for l in page.content_lines():
        row = f"{l.id}: {l.text}"
        if budget - len(row) < 0:
            break
        budget -= len(row) + 1
        lines.append(row)
    pr = cfg.llm.prompts["classify_page"]
    req = ModelRequest("classify_page", pr.system.strip(),
                       pr.user.replace("{{types}}", types).replace("{{lines}}", "\n".join(lines)).strip(), classify_schema(ids))
    try:
        ans = model.call(req)
    except ModelError as e:
        return {"type": None, "reason": f"model unavailable ({e.code}): {e}", "model_error": e.code}
    t = ans.get("type")
    return {"type": t if t in ids else None, "reason": str(ans.get("reason", ""))[:300]}


def assigned(cfg: IngestionConfig, pages: list[Page], type_id: str) -> PageTyping:
    """Every page typed as the type a person gave the file (F-09.5): its documents are then split by period, account or
    person like any other (stages/identity.py)."""
    secs = {p.no: [Section(p.no, p.content_lines(), False, [type_id], "person", 1.0, [(type_id, 1.0)])]
            for p in pages if not p.blank}
    return PageTyping(secs, [], [{"assigned": type_id}], cfg)


def documents(typing: PageTyping, pages: list[Page]) -> tuple[list[tuple[str, list[Page]]], list[list[int]]]:
    """(type, pages) for each run of consecutive non-blank pages carrying one type, in page order; and the runs of
    pages left unplaced."""
    real = [p for p in pages if not p.blank]
    runs: list[tuple[str, list[Page]]] = []
    open_runs: dict[str, list[Page]] = {}
    unplaced: list[list[int]] = []
    for p in real:
        types = typing.types_of(p.no)
        for t in list(open_runs):
            if t not in types:
                runs.append((t, open_runs.pop(t)))
        for t in types:
            open_runs.setdefault(t, []).append(p)
        if not types:
            if unplaced and unplaced[-1][-1] == p.no - 1:
                unplaced[-1].append(p.no)
            else:
                unplaced.append([p.no])
    runs += list(open_runs.items())
    # A run of an inner type wholly inside a run of the type that holds it (an acknowledgement inside a return) is
    # carried on its pages, but read once, as part of that document.
    inner = [r for r in runs if any(K.within(cfg_of(typing), r[0], o[0]) and {p.no for p in r[1]} <= {p.no for p in o[1]}
                                    for o in runs)]
    runs = [r for r in runs if r not in inner]
    runs.sort(key=lambda r: (r[1][0].no, r[0]))
    return runs, unplaced


def cfg_of(typing: PageTyping) -> IngestionConfig:
    return typing.cfg

