"""Writing a section an Administrator edited on the screen back into the file it is authored in.

The files under config/ are the one source of the cross-verification settings (the verification
fields, the shared limits and the earlier rules): a publish from the Administration screen writes the
edited section into its file and publishes that, as `creditiq config publish` would. The file is then
committed and shared like any other change; the published versions stay the record of what each case
was checked with.

Only what changed is rewritten. An unchanged rule (an item of the section's list, matched by its id
or key) keeps its text byte for byte, so the file's diff in git shows the change alone; a changed one
is re-emitted with ruamel.yaml, keeping its comments and the parts of it that did not change, in the
form they were written. The text is read back as a publish from the files reads it, and refused unless
it gives exactly the edited section.

Part of the configuration writer (engine/configstore/writer.py): runtime code must not import it
(CLAUDE.md rule 4, .importlinter).
"""

from __future__ import annotations

import copy
import io
import os
import tempfile
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.scalarbool import ScalarBoolean

# The sections a publish from the screen writes back into config/<name>.yaml: those of cross
# verification. The policy norms and the approval matrix stay in the published version alone: a
# deployment keeps the bank's own in a private directory, never in the repository.
WRITTEN_BACK = ("verification_fields", "tolerances", "crosschecks")

# An item of a section's list is the same item across an edit when this key matches.
_IDENTITY = ("id", "key")


class WriteBackError(ValueError):
    """The edited section could not be written into its file as exactly what is published."""


def _rt() -> YAML:
    y = YAML(typ="rt")
    y.preserve_quotes = True
    y.width = 4096
    y.indent(mapping=2, sequence=4, offset=2)
    return y


def plain(node: Any) -> Any:
    """A ruamel node as plain Python values."""
    if isinstance(node, dict):
        return {str(k): plain(v) for k, v in node.items()}
    if isinstance(node, list):
        return [plain(v) for v in node]
    if isinstance(node, ScalarBoolean):
        return bool(node)
    if isinstance(node, bool) or node is None:
        return node
    if isinstance(node, int):
        return int(node)
    if isinstance(node, float):
        return float(node)
    if isinstance(node, str):
        return str(node)
    return node


def _flowable(value: Any) -> bool:
    if isinstance(value, dict):
        return len(value) <= 8 and all(not isinstance(v, (dict, list)) or _flowable(v) for v in value.values())
    if isinstance(value, list):
        return all(not isinstance(v, (dict, list)) for v in value)
    return True


def _to_rt(value: Any, flow: bool | None = None) -> Any:
    """Plain values as ruamel nodes: a small mapping or a list of scalars in flow style (as the
    files write a source or a list of keys), anything larger in block style."""
    if isinstance(value, dict):
        node = CommentedMap()
        for k, v in value.items():
            node[k] = _to_rt(v, flow=True if flow else None)
        if flow or (flow is None and _flowable(value) and not any(isinstance(v, list) for v in value.values())):
            node.fa.set_flow_style()
        else:
            node.fa.set_block_style()
        return node
    if isinstance(value, list):
        seq = CommentedSeq(_to_rt(v, flow=True if flow else None) for v in value)
        if flow or _flowable(value):
            seq.fa.set_flow_style()
        else:
            seq.fa.set_block_style()
        return seq
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _is_flow(node: Any) -> bool | None:
    fa = getattr(node, "fa", None)
    return fa.flow_style() if fa is not None else None


def _set(doc: Any, path: list, value: Any) -> Any:
    """A copy of doc with value at path (a missing last key is added); the whole of it at []."""
    if not path:
        return copy.deepcopy(value)
    out = copy.deepcopy(doc)
    cur = out
    for step in path[:-1]:
        cur = cur[step]
    cur[path[-1]] = value
    return out


class _Render:
    """One section's new text, from its file's text and the section as edited.

    The file is walked as written: a block mapping key by key, a block list item by item (matched by
    id or key where its items have one, else by position). A part that still gives the same section
    keeps its lines; a changed block collection is walked into; anything else changed is re-emitted
    on its own lines. Blank and comment lines between parts stay where they are."""

    def __init__(self, text: str, model: type[BaseModel], target: BaseModel):
        self.lines = text.splitlines(keepends=True)
        self.model = model
        self.target = target.model_dump(mode="json")
        # The edited section as it would be written: without the values it takes by default, unless
        # that reads differently (then in full).
        minimal = target.model_dump(mode="json", by_alias=True, exclude_defaults=True)
        self.authored = minimal if self._same(minimal) else target.model_dump(mode="json", by_alias=True)
        self.full = target.model_dump(mode="json", by_alias=True)
        self.cand = copy.deepcopy(self.authored)
        self.old_rt = _rt().load(text)
        self.old = yaml.safe_load(text)

    # --- The candidate: the authored section, each part kept as written where that reads the same ---

    def _same(self, doc: Any) -> bool:
        try:
            return self.model.model_validate(doc).model_dump(mode="json") == self.target
        except (ValidationError, TypeError, ValueError):
            return False

    def _keep(self, path: list, value: Any) -> bool:
        """Whether value written at path gives the same section; if so the candidate takes it."""
        doc = _set(self.cand, path, value)
        if self._same(doc):
            self.cand = doc
            return True
        return False

    def _stated(self, path: list) -> Any:
        """The value a key written in the file now takes, though it is the default: a key the file
        states keeps being stated (severity: moderate stays, rather than the line going). None for
        no value."""
        doc: Any = self.full
        for step in path:
            try:
                doc = doc[step]
            except (KeyError, IndexError, TypeError):
                return None
        return doc

    def _at(self, path: list) -> Any:
        doc = self.cand
        for step in path:
            doc = doc[step]
        return doc

    # --- Lines ---

    def _trim_end(self, start: int, stop: int) -> int:
        """The end (exclusive) of the content in lines [start, stop): trailing blank and comment lines
        belong to what follows."""
        end = stop
        while end > start + 1 and (not self.lines[end - 1].strip() or self.lines[end - 1].lstrip().startswith("#")):
            end -= 1
        return end

    def _text(self, start: int, stop: int) -> str:
        return "".join(self.lines[start:stop])

    @staticmethod
    def _indent(text: str, first: str, rest: str) -> str:
        lines = text.splitlines(keepends=True)
        return "".join((first if n == 0 else rest) + line if line.strip() else line for n, line in enumerate(lines))

    @staticmethod
    def _strip_trailing(text: str) -> str:
        lines = text.splitlines(keepends=True)
        while lines and (not lines[-1].strip() or lines[-1].lstrip().startswith("#")):
            lines.pop()
        return "".join(lines)

    def _dump(self, data: Any) -> str:
        buf = io.StringIO()
        _rt().dump(data, buf)
        return self._strip_trailing(buf.getvalue())

    # --- Re-emitting a changed part ---

    def _merge(self, node: Any, new: Any, path: list) -> Any:
        """node (as written) brought to new, keeping each part of it that still gives the same section."""
        if self._keep(path, plain(node)):
            return node
        if isinstance(node, CommentedMap) and isinstance(new, dict):
            for k in list(node.keys()):
                if k in new:
                    node[k] = self._merge(node[k], new[k], [*path, k])
                elif not self._keep([*path, k], plain(node[k])):
                    stated = self._stated([*path, k])
                    if stated is not None and self._keep([*path, k], stated):
                        node[k] = self._merge(node[k], stated, [*path, k])
                    else:
                        del node[k]
            for k, v in new.items():
                if k not in node:
                    node[k] = _to_rt(v, flow=True if _is_flow(node) else None)
            return node
        if isinstance(node, CommentedSeq) and isinstance(new, list):
            flow = _is_flow(node)
            for i, v in enumerate(new):
                if i < len(node):
                    node[i] = self._merge(node[i], v, [*path, i])
                else:
                    hint = _is_flow(node[0]) if len(node) else None
                    node.append(_to_rt(v, flow=True if (flow or hint) else None))
            del node[len(new):]
            return node
        return _to_rt(new, flow=True if _is_flow(node) else None)

    def _emit_key(self, parent: CommentedMap, key: Any, path: list, prefix: str, col: int) -> str:
        """key and its value, changed, at the key's place (prefix: what stood before the key on its line)."""
        wrap = CommentedMap()
        wrap[key] = self._merge(parent[key], self._at(path), path)
        if key in parent.ca.items:
            wrap.ca.items[key] = parent.ca.items[key]
        return self._indent(self._dump(wrap), prefix, " " * col)

    def _emit_item(self, parent: CommentedSeq | None, index: int | None, node: Any, dash_col: int) -> str:
        wrap = CommentedSeq([node])
        if parent is not None and index is not None and index in parent.ca.items:
            wrap.ca.items[0] = parent.ca.items[index]
        text = self._dump(wrap)
        # The dump puts the dash at column 2 (indent(sequence=4, offset=2)).
        lines = [line[2:] if line[:2] == "  " else line for line in text.splitlines(keepends=True)]
        return self._indent("".join(lines), " " * dash_col, " " * dash_col)

    # --- Walking the file ---

    @staticmethod
    def _block(node: Any) -> bool:
        return isinstance(node, (CommentedMap, CommentedSeq)) and _is_flow(node) is not True and len(node) > 0

    @staticmethod
    def _first_line(node: Any) -> int:
        return node.lc.key(next(iter(node)))[0] if isinstance(node, CommentedMap) else node.lc.item(0)[0]

    def _map(self, node: CommentedMap, old: dict, path: list, end: int) -> str | None:
        """The text of a block mapping whose first key is on its first line, ending at line end."""
        new = self._at(path)
        if not isinstance(new, dict) or not isinstance(old, dict):
            return None
        keys = list(node.keys())
        lines = [node.lc.key(k)[0] for k in keys]
        if any(b <= a for a, b in zip(lines, lines[1:])) or lines[-1] >= end:
            return None
        col = node.lc.key(keys[0])[1]
        parts: list[list[str]] = []
        for n, key in enumerate(keys):
            line = self.lines[lines[n]]
            prefix = line[:node.lc.key(key)[1]]
            stop = lines[n + 1] if n + 1 < len(keys) else end
            kend = self._trim_end(lines[n], stop)
            gap = self._text(kend, stop)
            if key not in new:
                stated = self._stated([*path, key])
                if self._keep([*path, key], old.get(key)):
                    parts.append([self._text(lines[n], kend), gap])
                elif stated is not None and self._keep([*path, key], stated):
                    parts.append([self._emit_key(node, key, [*path, key], prefix, col), gap])
                elif n == 0 and prefix.strip():
                    return None  # the first key of a list item carries its dash: re-emit the item
                else:
                    parts.append(["", gap])
                continue
            if key in old and self._keep([*path, key], old[key]):
                parts.append([self._text(lines[n], kend), gap])
                continue
            value = node[key]
            body = None
            if self._block(value) and self._first_line(value) > lines[n] and key in old:
                first = self._first_line(value)
                inner = self._walk(value, old[key], [*path, key], first, kend)
                if inner is not None:
                    body = self._text(lines[n], first) + inner
            parts.append([body if body is not None else self._emit_key(node, key, [*path, key], prefix, col), gap])
        added = [self._indent(self._dump(CommentedMap([(k, _to_rt(v))])), " " * col, " " * col)
                 for k, v in new.items() if k not in node]
        if added:
            parts[-1] = [parts[-1][0] + "".join(added), parts[-1][1]]
        return "".join(a + b for a, b in parts)

    def _seq(self, seq: CommentedSeq, old: list, path: list, end: int) -> str | None:
        """The text of a block list whose first item is on its first line, ending at line end."""
        new = self._at(path)
        if not isinstance(new, list) or not isinstance(old, list) or len(old) != len(seq):
            return None
        lines = [seq.lc.item(i)[0] for i in range(len(seq))]
        if any(b <= a for a, b in zip(lines, lines[1:])) or lines[-1] >= end:
            return None
        first = self.lines[lines[0]]
        dash_col = len(first) - len(first.lstrip(" "))
        if not first.lstrip(" ").startswith("-"):
            return None
        ends = [self._trim_end(lines[i], lines[i + 1] if i + 1 < len(lines) else end) for i in range(len(lines))]
        leads = [""] + [self._text(ends[i - 1], lines[i]) for i in range(1, len(lines))]
        spaced = len(leads) > 1 and sum(1 for lead in leads[1:] if lead.startswith("\n")) * 2 >= len(leads) - 1
        ident = next((k for k in _IDENTITY if old and new and all(isinstance(i, dict) and k in i for i in old + new)),
                     None)
        if ident is not None:
            by_id = {str(item[ident]): i for i, item in enumerate(old)}
            pairs = [(j, by_id.get(str(item[ident]))) for j, item in enumerate(new)]
        else:
            pairs = [(j, j if j < len(old) else None) for j in range(len(new))]
        out: list[str] = []
        for j, i in pairs:
            sep = "\n" if spaced and j else ""
            if i is None:
                out += [sep, self._emit_item(None, None, _to_rt(self._ordered(new[j], old)), dash_col)]
                continue
            out.append((leads[i] if i else sep) if j else "")
            if self._keep([*path, j], old[i]):
                out.append(self._text(lines[i], ends[i]))
                continue
            body = None
            if isinstance(seq[i], CommentedMap) and self._block(seq[i]) and seq[i].lc.key(next(iter(seq[i])))[0] == lines[i]:
                body = self._map(seq[i], old[i], [*path, j], ends[i])
            out.append(body if body is not None else self._emit_item(seq, i, self._merge(seq[i], new[j], [*path, j]),
                                                                     dash_col))
        return "".join(out)

    @staticmethod
    def _ordered(item: Any, siblings: list) -> Any:
        """A new item's keys in the order the list's other items write them (id, title, ... sources)."""
        if not isinstance(item, dict):
            return item
        order: list[str] = []
        for sibling in siblings:
            if not isinstance(sibling, dict):
                continue
            keys = list(sibling)
            for n, k in enumerate(keys):
                if k in order:
                    continue
                # Before the first key that follows it in this item and is placed already.
                after = next((order.index(f) for f in keys[n + 1:] if f in order), len(order))
                order.insert(after, k)
        rank = {k: n for n, k in enumerate(order)}
        return dict(sorted(item.items(), key=lambda kv: rank.get(kv[0], len(rank))))

    def _walk(self, node: Any, old: Any, path: list, start: int, end: int) -> str | None:
        if isinstance(node, CommentedMap):
            return self._map(node, old, path, end)
        if isinstance(node, CommentedSeq):
            return self._seq(node, old, path, end)
        return None

    def render(self) -> str:
        root = self.old_rt
        if self._block(root) and isinstance(root, CommentedMap):
            start = self._first_line(root)
            end = self._trim_end(start, len(self.lines))
            body = self._map(root, self.old, [], end)
            if body is not None:
                text = self._text(0, start) + body + self._text(end, len(self.lines))
                if self._reads_back(text):
                    return text
        return self._whole()

    def _whole(self) -> str:
        """The whole file re-emitted (comments kept, its layout normalised): when it cannot be
        walked part by part."""
        self.cand = copy.deepcopy(self.authored)
        self.old_rt = _rt().load(self._text(0, len(self.lines)))
        merged = self._merge(self.old_rt, self.cand, []) if isinstance(self.old_rt, CommentedMap) else _to_rt(self.cand)
        buf = io.StringIO()
        _rt().dump(merged, buf)
        text = buf.getvalue()
        if not self._reads_back(text):
            raise WriteBackError("the edited settings could not be written into their file")
        return text

    def _reads_back(self, text: str) -> bool:
        try:
            return self._same(yaml.safe_load(text))
        except yaml.YAMLError:
            return False


def render(text: str, model: type[BaseModel], section: BaseModel) -> str:
    """The file's new text: text (the file as it is) with the section as edited. Raises WriteBackError."""
    if not text.strip():
        raise WriteBackError("the file is empty")
    return _Render(text, model, section).render()


def write(path: Path, text: str) -> None:
    """Replace the file at once, so a reader never sees half of it."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, path.stat().st_mode & 0o777 if path.exists() else 0o644)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
