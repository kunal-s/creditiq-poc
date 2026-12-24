"""Engine strings can hold text a customer wrote (document fields, counterparty names, labels of user-made document
types). They are cut short, with control and format characters removed, and are only ever sent inside JSON tool
results, never pasted into the instructions (plan 5.9). File names are customer-made text too: they are never sent
(an engine label such as "PAN card (scan_0042.pdf)" goes out as "PAN card")."""

from __future__ import annotations

import re
import unicodedata
from typing import Any


_FILE = r"[^\s()\[\]@]+\.(?:pdf|jpe?g|png|tiff?|bmp|gif|heic|webp|xlsx?|xlsm|csv|docx?|txt|zip|json|xml)(?![.@-]?\w)"
_FILE_IN_BRACKETS = re.compile(r"\s*[(\[]\s*" + _FILE + r"\s*[)\]]", re.I)
_FILE_BARE = re.compile(r"(?<![\w@.])" + _FILE, re.I)


def without_file_names(text: str) -> str:
    return _FILE_BARE.sub("a file", _FILE_IN_BRACKETS.sub("", text))


def clean(text: Any, limit: int) -> str | None:
    """`text` as one short line: control and format characters dropped, whitespace collapsed, cut to `limit`."""
    if text is None:
        return None
    s = str(text)
    kept = "".join(" " if ch.isspace() else ch for ch in s if ch.isspace() or not unicodedata.category(ch).startswith("C"))
    one = " ".join(without_file_names(kept).split())
    return one if len(one) <= limit else one[: max(limit - 1, 1)].rstrip() + "…"
