"""Masking of identity numbers (plan 5.9), applied to the question, every tool result and the case card before any
of them reaches the model or the store. It cannot be turned off.

Fields are masked by name first; then every string is swept with the patterns as a second guard. The sweep masks
any 12-digit number (an Aadhaar or a bank account; even next to the word "account") and any run of 13 to 18 digits
(longer account numbers), keeping the last 4. It leaves alone what only looks like one: three years in a row
("2024 2025 2026") and the digits of a decimal amount. Numbers held as numbers (amounts) are not text and are never
swept; a field is masked by name as a bank account only when its name says it is the account's number
("account_number", "acc_no"), never a ledger account ("capital_account", "profit_and_loss_account")."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

# A GSTIN holds a PAN in characters 3 to 12: masked before the PAN sweep, which then leaves it alone.
_GSTIN = re.compile(r"(?i)(?<![A-Za-z0-9])(\d{2})([A-Z]{5})(\d{4})([A-Z])([0-9A-Z]{3})(?![A-Za-z0-9])")
# A PAN: 5 letters, 4 digits, 1 letter; any letter case; spaces inside allowed.
_PAN = re.compile(r"(?i)(?<![A-Za-z0-9])((?:[A-Z]\s?){5})((?:\d\s?){4})([A-Z])(?![A-Za-z0-9])")
# A Virtual ID: 16 digits, in groups of 4 or not. Before Aadhaar, so its first 12 are not read as one.
_VID = re.compile(r"(?<![\d])(\d{4})[ ./-]?(\d{4})[ ./-]?(\d{4})[ ./-]?(\d{4})(?![\d])")
# Any 12 digits, in groups of 4 or not: an Aadhaar number (first digit 2 to 9), and any other 12-digit number such as
# a bank account, so that no 12-digit value reaches the model whole (plan 5.9).
_AADHAAR = re.compile(r"(?<![\d])(?<!\d\.)(\d{4})[ ./-]?(\d{4})[ ./-]?(\d{4})(?![\d])(?!\.\d)")
# 13 to 18 digits in one run (a longer bank account number), not part of a decimal amount.
_LONG = re.compile(r"(?<![\d])(?<!\d\.)(\d{13,18})(?![\d])(?!\.\d)")
_YEARS = range(1900, 2100)


def _twelve(m: re.Match) -> str:
    groups = (m.group(1), m.group(2), m.group(3))
    if len(m.group(0)) > 12 and all(int(g) in _YEARS for g in groups):
        return m.group(0)            # "2024 2025 2026": three years written apart, not one number
    return f"XXXX XXXX {m.group(3)}"

PAN_FIELDS = {"pan", "pan_number", "pan_no", "permanent_account_number"}
AADHAAR_FIELDS = {"aadhaar", "aadhaar_number", "aadhaar_no", "aadhar", "aadhar_number", "uid", "uid_number"}
VID_FIELDS = {"vid", "virtual_id"}
DIN_FIELDS = {"din", "din_number"}
GSTIN_FIELDS = {"gstin", "gst_number", "gstin_number"}


def _pan(m: re.Match) -> str:
    digits = re.sub(r"\s", "", m.group(2))
    return f"XXXXX{digits}{m.group(3).upper()}"


def _gstin(m: re.Match) -> str:
    return f"{m.group(1)}XXXXX{m.group(3)}{m.group(4).upper()}{m.group(5).upper()}"


# Full-width ASCII (U+FF01 to U+FF5E) and the ideographic space, mapped to their plain forms.
_FULL_WIDTH = {**{c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)}, 0x3000: 0x20}


def _visible(text: str) -> str:
    """The text with full-width letters and digits folded to plain ones ("ＡＢＣ１２３" to "ABC123"; nothing else is
    changed, so "…" stays one character) and without invisible
    characters (zero-width spaces, soft hyphens, controls other than whitespace), so that "ABCDE\u200b1234F" or a
    full-width PAN cannot slip past the patterns and be read as a PAN later."""
    folded = text.translate(_FULL_WIDTH)
    return "".join(ch for ch in folded if ch.isspace() or not unicodedata.category(ch).startswith("C"))


def sweep(text: str) -> str:
    """The text with every Aadhaar, Virtual ID, GSTIN and PAN shape masked (invisible characters dropped first)."""
    if not text:
        return text
    text = _visible(text)
    text = _GSTIN.sub(_gstin, text)
    text = _PAN.sub(_pan, text)
    text = _VID.sub(lambda m: f"XXXX XXXX XXXX {m.group(4)}", text)
    text = _AADHAAR.sub(_twelve, text)
    text = _LONG.sub(lambda m: "XXXXXX" + m.group(1)[-4:], text)
    return text


def _last4(value: str, prefix: str) -> str:
    digits = re.sub(r"[^0-9A-Za-z]", "", value)
    return prefix + digits[-4:] if len(digits) >= 4 else prefix


# A value already masked to the house form is left as it is, so masking twice gives the same text.
_ALREADY = {"pan": re.compile(r"(?i)X{5}\d{4}[A-Z]"), "gstin": re.compile(r"(?i)\d{2}X{5}\d{4}[A-Z][0-9A-Z]{3}")}

_ID_WORDS = {"pan": "pan", "din": "din", "aadhaar": "aadhaar", "aadhar": "aadhaar", "uid": "aadhaar", "vid": "vid",
             "gstin": "gstin", "account": "account", "acc": "account", "ac": "account"}
_ID_TAILS = {"number", "no", "num", "id"}


def field_kind(name: str) -> str | None:
    """Which identity number a field holds, from its name: "pan", "director_din", "din_1", "co_applicant_pan_no",
    "virtual_id" and "bank_account_no" do; "pan_card_status", "company_name" and "capital_account" do not (the
    identity word must end the name, before an optional "number", "no" or "id" and a counter; an account only with
    that tail, since a bare "account" in a statement is a ledger account holding money)."""
    key = str(name).strip().lower()
    if key in PAN_FIELDS | AADHAAR_FIELDS | VID_FIELDS | DIN_FIELDS | GSTIN_FIELDS:
        return next(k for k, names in (("pan", PAN_FIELDS), ("aadhaar", AADHAAR_FIELDS), ("vid", VID_FIELDS),
                                       ("din", DIN_FIELDS), ("gstin", GSTIN_FIELDS)) if key in names)
    words = [w for w in re.split(r"[^a-z0-9]+", key) if w]
    while words and words[-1].isdigit():
        words.pop()
    tail = bool(words) and words[-1] in _ID_TAILS and len(words) > 1
    if tail:
        words.pop()
    kind = _ID_WORDS.get(words[-1]) if words else None
    if kind == "account" and not tail:
        return None                   # "capital_account", "profit_and_loss_account": a ledger account, money
    return kind


def by_name(name: str, value: Any) -> Any:
    """A value masked for the field it is in, before the sweep; None and numbers of other fields pass."""
    if value is None:
        return None
    kind = field_kind(name)
    text = _visible(str(value))
    if kind in _ALREADY and _ALREADY[kind].fullmatch(text.strip()):
        return text
    if kind == "account":           # a bank account number: its last 4 digits, as the engine shows accounts
        digits = re.sub(r"\D", "", text)
        return "XXXXXX" + digits[-4:] if len(digits) >= 6 else value
    if kind == "din":
        return _last4(text, "XXXX")
    if kind == "aadhaar":
        return _last4(text, "XXXX XXXX ")
    if kind == "vid":
        return _last4(text, "XXXX XXXX XXXX ")
    if kind == "pan":
        swept = sweep(text)
        return swept if swept != text else _last4(text, "XXXXX")
    if kind == "gstin":
        swept = sweep(text)
        return swept if swept != text else _last4(text, "XXXXXXXXXXX")
    return value


def mask(obj: Any, _key: str | None = None) -> Any:
    """`obj` with every string masked: by its key's name first, then swept. Returns new objects; never mutates."""
    if isinstance(obj, dict):
        return {(sweep(k) if isinstance(k, str) else k): mask(v, str(k)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [mask(v, _key) for v in obj]
    if _key is not None and not isinstance(obj, bool) and obj is not None:
        named = by_name(_key, obj)
        if named is not obj:
            return sweep(str(named))
    if isinstance(obj, str):
        return sweep(obj)
    return obj
