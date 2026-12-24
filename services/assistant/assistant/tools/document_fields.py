"""get_document_fields: the field values read from one document, as that document prints them (plan tool 3; rule 7:
never adjusted toward another document). Only the fields, the document's status and its type label are used: page
text, label-and-value pairs, tables, the file name and user-made type names hold free text a customer controls and
are never sent. Values are sent as printed (strings); identity numbers are masked by field name and by pattern.
Plain fields come first; a table's rows ("profit_and_loss[3]") share what is left of the result's size fairly, with
a count of the rows sent; a table's name in `fields` sends only that table."""

from __future__ import annotations

import json
import re
from datetime import date

from .. import masking
from ..engine_client import case_path
from . import ToolContext, closest, engine_refusal, norm_name, tool

READ = {"extracted", "accepted"}
ROW = re.compile(r"^(?P<table>[A-Za-z_]\w*)\[(?P<i>\d+)\]$")      # a table row field: "profit_and_loss[12]"
FRAME = 700          # characters kept for the rest of the result (type, missing, the table counts)
# A table asked by name that is still longer than one result: there is no paging; bank figures have their own tools.
TABLE_TOO_LONG = "only the first rows fit; bank figures: use get_monthly_series or get_bank_conduct"


def _size(value) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def _fit(plain: dict, tables: dict[str, list[tuple[str, dict]]], budget: int) -> tuple[dict, dict]:
    """Plain fields first, then each table's rows in order, each table a fair share of what is left (a table that
    needs less passes the rest on). What the shares leave goes, in table order, to any table still waiting, so a
    table whose first row is bigger than its share still gets it when there is room. Returns the fields sent and,
    for each table not sent whole, its row counts."""
    out = dict(plain)
    left = budget - _size(plain)
    sent = {name: 0 for name in tables}

    def take(name: str, room: int) -> int:
        """Sends the table's next rows while they fit in `room`; returns the characters used."""
        used, rows = 0, tables[name]
        while sent[name] < len(rows):
            key, row = rows[sent[name]]
            cost = _size({key: row}) + 1
            if used + cost > room:
                break
            out[key] = row
            used += cost
            sent[name] += 1
        return used

    waiting = [name for name in tables if tables[name]]
    while waiting and left > 0:
        share = left // len(waiting)
        still = []
        for name in waiting:
            used = take(name, share)
            left -= used
            if used and sent[name] < len(tables[name]):
                still.append(name)
        waiting = still
    for name in tables:
        if left > 0:
            left -= take(name, left)
    counts = {name: {"rows": len(rows), "sent": sent[name]} for name, rows in tables.items() if sent[name] < len(rows)}
    return out, counts


MIN_INSIDE = 6       # characters: shorter names ("date", "name") sit inside too many others
MAX_ALSO = 3         # other documents of the same type read for the fields asked


def _inside(asked: str, labels: dict[str, str]) -> str | None:
    """The one field whose name sits inside the name asked or holds it ("consideration" in "saleconsideration"); None
    when no field or more than one does. Told only "not a field", a model gave up on a figure the deed prints."""
    if len(asked) < MIN_INSIDE:
        return None
    keys = {key for name, key in labels.items()
            if len(name) >= MIN_INSIDE and not ROW.match(key) and (name in asked or asked in name)}
    return keys.pop() if len(keys) == 1 else None


# A statement's two figure columns (config/ingestion/fields.yaml: current_period is the year the statements are for,
# previous_period the year before), as the engine writes them in a row's value.
_CURRENT = re.compile(r"\bCurrent period:")
_PREVIOUS = re.compile(r"\bPrevious period:")


def column_names(doc) -> tuple[str, str] | None:
    """The years a statement's columns are for, by the document's period: ("FY2025", "FY2024") for April 2024 to
    March 2025; ("Apr 2026–Sep 2026, part of FY2027", "FY2026") for a half year. Unnamed, a model took the year
    before's column for the year itself. None when the period's dates are not known."""
    try:
        start, end = date.fromisoformat(doc.start), date.fromisoformat(doc.end)
    except (TypeError, ValueError):
        return None
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    if not 1 <= months <= 12:
        return None
    fy = end.year + 1 if end.month >= 4 else end.year
    if months == 12 and end.month == 3:
        return f"FY{fy}", f"FY{fy - 1}"
    if months == 12:
        return f"year to {end:%b %Y}", f"year to {end:%b} {end.year - 1}"
    return f"{doc.period}, part of FY{fy}", f"FY{fy - 1}"


def _yearly(doc, others: list) -> bool:
    """Documents of a type filed once a period (accounts, returns): asked with no year, the latest is a fair answer,
    and "give each" made "what is the net worth?" look short. Deeds and valuation reports carry no such period."""
    return any("–" in (d.period or "") or (d.period or "").startswith(("AY ", "FY")) for d in [doc, *others])


# A statement's printed summary can be misread (page 4's balance for the last page's); the months, read from the
# transactions and checked against the running balance, are the figures to give.
_BANK_FIGURE = re.compile(r"(?i)balance|credit|debit")


def _also(d, more: dict) -> dict:
    out = {"document": d.d, "fields": more["fields"]}
    if d.period:
        out["period"] = d.period
    return out


@tool("get_document_fields")
async def get_document_fields(ctx: ToolContext, args: dict) -> dict:
    doc = ctx.card.by_d(args["document"])
    if doc is None:
        return {"status": "refused", "reason": f"{args['document']} is not a document on this case"}
    if doc.engine_status not in READ:
        return {"status": "not_available", "reason": f"the document is {doc.status}", "document": doc.d}
    if doc.type == "bank_statement" and args.get("fields"):
        asked = [f for f in args["fields"] if not _BANK_FIGURE.search(f)]
        if not asked:          # a statement's closing balance was taken from its misread summary, not the months
            return {"status": "refused", "document": doc.d,
                    "reason": "a balance, credits or debits: use get_monthly_series, read from the transactions"}
        args = {**args, "fields": asked}
    read = await ctx.engine.get(case_path(ctx.case_id, f"/documents/{doc.document_id}/content"))
    if (refusal := engine_refusal(read)):
        return refusal
    body = read.body or {}
    if body.get("status") and body["status"] not in READ:
        return {"status": "not_available", "reason": "the document has not been read yet", "document": doc.d}
    fields: dict[str, dict] = {}
    labels: dict[str, str] = {}
    table_of: dict[str, str] = {}
    columns = column_names(doc)
    for f in body.get("fields") or []:
        if not isinstance(f, dict) or not f.get("field"):
            continue
        name = str(f["field"])
        key, n = name, 2
        while key in fields:
            key, n = f"{name}#{n}", n + 1
        value = masking.by_name(name, f.get("value"))
        if columns and isinstance(value, str):
            value = _PREVIOUS.sub(f"{columns[1]}:", _CURRENT.sub(f"{columns[0]}:", value))
        entry = {"label": ctx.text(f.get("label")), "value": ctx.text(value), "page": f.get("page")}
        if f.get("status") != "confirmed":
            entry["status"] = f.get("status")
        fields[key] = entry
        labels[norm_name(name)] = labels.get(norm_name(name)) or key
        labels.setdefault(norm_name(f.get("label") or ""), key)
        if (row := ROW.match(name)):
            table_of[key] = row["table"]
    if doc.type == "bank_statement":
        fields = {k: v for k, v in fields.items() if k in table_of or not _BANK_FIGURE.search(k)}
        labels = {n: k for n, k in labels.items() if k in fields}
    table_names = {norm_name(t): t for t in table_of.values()}
    names = sorted({k.split("#")[0] for k in fields if k not in table_of} | set(table_of.values()))
    missing, unknown, by_name = [], [], False
    matched: dict[str, str] = {}
    if args.get("fields"):
        chosen = {}
        for asked in args["fields"]:
            table, key = table_names.get(norm_name(asked)), labels.get(norm_name(asked))
            if table is None and key is None and (near := _inside(norm_name(asked), labels)):
                key = near
                matched[asked] = near.split("#")[0]
            if table is None and key is None:
                missing.append(f"{asked}: not a field of this document")
                unknown.append(asked)
                continue
            if table is not None:                        # a whole table, asked by its name
                chosen.update({k: v for k, v in fields.items() if table_of.get(k) == table})
            if key is not None:
                chosen.update({k: v for k, v in fields.items() if k == key or k.startswith(key + "#")})
        if chosen:                                       # else none is named so here: the whole document is given
            fields, by_name = chosen, True
    plain = {k: v for k, v in fields.items() if k not in table_of}
    tables: dict[str, list[tuple[str, dict]]] = {}
    for k, v in fields.items():
        if k in table_of:
            tables.setdefault(table_of[k], []).append((k, v))
    for rows in tables.values():
        rows.sort(key=lambda kv: int(ROW.match(kv[0].split("#")[0])["i"]))
    same = [d for d in ctx.card.documents if d.type == doc.type and d.d != doc.d and d.engine_status in READ]
    budget = args.get("_budget") or ctx.cfg.runtime.limits.max_result_chars - FRAME
    whole_too = bool(args.get("fields")) and not by_name and bool(same) and not args.get("_alone")
    if whole_too:                                # each other document of the type is given whole too: share the room
        budget //= 1 + len(same[:MAX_ALSO])
    sent, counts = _fit(plain, tables, budget)
    result = {"document": doc.d, "type": doc.label, "status": "ok", "fields": sent, "missing": missing}
    if doc.period:
        result["period"] = doc.period
    if missing and not by_name:                 # not a missing figure: the whole document is given instead
        result["fields_note"] = "no field is named so on this document; all its fields are given"
        result["not_field_names"], result["missing"] = missing, []
    elif unknown:                               # some names found, some not: the document's names to call again with
        result["known"] = closest(unknown[0], names, 8)
    if counts:
        result["tables"] = counts
        result["note"] = TABLE_TOO_LONG if by_name else "rows were left out: name a table in fields for more"
    # The other documents of the same type: told only in the case card, a model read one of two sale deeds and gave
    # its figure as the deed's.
    others_docs = [d for d in ctx.card.documents if d.type == doc.type and d.d != doc.d and d.engine_status in READ]
    others = [f"{d.d} ({d.period})" if d.period else d.d for d in others_docs]
    if matched:
        result["matched"] = matched              # the name asked, and the document's field given for it
    if others:
        result["same_type"] = others
        if by_name and not args.get("_alone"):
            # Told to read the others too, a model still gave one of two sale deeds as "the sale deed". So the fields
            # asked are read from each other document of the type here (a few at most), each under its D-number.
            also = []
            for d in [d for d in ctx.card.documents if d.type == doc.type and d.d != doc.d
                      and d.engine_status in READ][:MAX_ALSO]:
                more = await get_document_fields(ctx, {"document": d.d, "fields": args["fields"], "_alone": True})
                if more.get("fields_note"):          # none of the fields asked is on it: said so, not its whole text
                    also.append({"document": d.d, "not_on_it": list(args["fields"])})
                elif more.get("status") == "ok":
                    also.append(_also(d, more))
            if also:
                result["also"] = also
        elif whole_too:
            # No field is named as asked ("sale_deed_price"): this document is given whole, and so is each other one
            # of its type. Given only their D-numbers, a model gave one of two sale deeds as "the sale deed".
            also = []
            for d in same[:MAX_ALSO]:
                more = await get_document_fields(ctx, {"document": d.d, "_alone": True, "_budget": budget})
                if more.get("status") == "ok":
                    also.append(_also(d, more))
            if also:
                result["also"] = also
        if any(a.get("fields") for a in result.get("also") or []) and not _yearly(doc, others_docs):
            # Given both deeds, a model still gave one as "the sale deed" ("the question asked for the sale deed, which
            # is D25"). Each is a document of its own; only the question can pick one.
            ds = ", ".join([doc.d] + [a["document"] for a in result["also"] if a.get("fields")])
            # Kept under the 120 characters a result string is cut to: cut, the note lost its "give each".
            result["each"] = f"{ds}: one type. Unless the question picks one, give each's values, D-number and date"
    if doc.type == "bank_statement":
        # A statement's summary can be misread (a closing balance taken from page 4, not the last page); the months
        # are read from the transactions and checked against the running balance.
        result["balances"] = "a balance, credits or debits: use get_monthly_series, read from the transactions"
    if not fields:
        result["status"] = "missing"
    return result
