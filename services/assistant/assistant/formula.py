"""A safe arithmetic evaluator for ratio formulas over spread line names (plan Story 5.11): numbers, line names,
+ - * /, unary minus and brackets. No exponent, no scientific notation, no functions, no attribute access and no
eval. Limits: 200 characters, 50 tokens, bracket depth 10. Decimal arithmetic at precision 28; a result above 1e15
is refused."""

from __future__ import annotations

import re
from decimal import Decimal, DivisionByZero, InvalidOperation, localcontext

MAX_CHARS = 200
MAX_TOKENS = 50
MAX_DEPTH = 10
MAX_RESULT = Decimal("1e15")

_TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d+)?)|([a-z][a-z0-9_]*)|([-+*/()]))", re.I)


class FormulaError(ValueError):
    """The formula cannot be read or is outside the limits; the message says why in plain words."""


class ZeroDenominator(ArithmeticError):
    """A division by zero while evaluating."""


def tokens(text: str) -> list[tuple[str, str]]:
    if not isinstance(text, str) or not text.strip():
        raise FormulaError("the formula is empty")
    if len(text) > MAX_CHARS:
        raise FormulaError(f"the formula is longer than {MAX_CHARS} characters")
    if "**" in text or "__" in text or ";" in text:
        raise FormulaError("the formula may use only + - * / and brackets")
    out: list[tuple[str, str]] = []
    pos = 0
    while pos < len(text):
        if text[pos:].strip() == "":
            break
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise FormulaError(f"the formula cannot be read near {text[pos:pos + 10]!r}")
        num, name, op = m.groups()
        if num is not None:
            nxt = text[m.end():m.end() + 1]
            if nxt and (nxt.isalpha() or nxt == "_"):
                raise FormulaError("numbers in scientific notation or joined to names are not allowed")
            out.append(("num", num))
        elif name is not None:
            out.append(("name", name.lower()))
        else:
            out.append(("op", op))
        pos = m.end()
        if len(out) > MAX_TOKENS:
            raise FormulaError(f"the formula has more than {MAX_TOKENS} parts")
    if not out:
        raise FormulaError("the formula is empty")
    return out


class _Parser:
    def __init__(self, toks: list[tuple[str, str]], values: dict[str, Decimal] | None):
        self.toks, self.i, self.values, self.names = toks, 0, values, []

    def peek(self) -> tuple[str, str] | None:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def take(self) -> tuple[str, str]:
        tok = self.toks[self.i]
        self.i += 1
        return tok

    def expr(self, depth: int) -> Decimal | None:
        left = self.term(depth)
        while self.peek() in (("op", "+"), ("op", "-")):
            op = self.take()[1]
            right = self.term(depth)
            left = None if left is None or right is None else (left + right if op == "+" else left - right)
        return left

    def term(self, depth: int) -> Decimal | None:
        left = self.unary(depth)
        while self.peek() in (("op", "*"), ("op", "/")):
            op = self.take()[1]
            right = self.unary(depth)
            if op == "/" and right is not None and right == 0:
                raise ZeroDenominator("denominator is zero")
            if left is None or right is None:
                left = None
            elif op == "*":
                left = left * right
            else:
                left = left / right
        return left

    def unary(self, depth: int) -> Decimal | None:
        t = self.peek()
        if t == ("op", "-"):
            self.take()
            v = self.unary(depth)
            return None if v is None else -v
        if t == ("op", "+"):
            self.take()
            return self.unary(depth)
        return self.atom(depth)

    def atom(self, depth: int) -> Decimal | None:
        t = self.peek()
        if t is None:
            raise FormulaError("the formula ends too early")
        self.take()
        if t[0] == "num":
            return Decimal(t[1])
        if t[0] == "name":
            self.names.append(t[1])
            if self.values is None:          # reading the names only: a name has no value, so nothing is divided
                return None
            return self.values.get(t[1])
        if t == ("op", "("):
            if depth + 1 > MAX_DEPTH:
                raise FormulaError(f"the formula nests brackets more than {MAX_DEPTH} deep")
            v = self.expr(depth + 1)
            if self.peek() != ("op", ")"):
                raise FormulaError("a bracket is not closed")
            self.take()
            return v
        raise FormulaError(f"unexpected {t[1]!r} in the formula")


def names(text: str) -> list[str]:
    """The line names the formula uses, in order, each once."""
    p = _Parser(tokens(text), None)
    with localcontext() as ctx:
        ctx.prec = 28
        try:
            p.expr(0)
        except ZeroDenominator as e:         # only a written 0 can be divided by here, as in "a / 0"
            raise FormulaError("the formula divides by zero") from e
    if p.peek() is not None:
        raise FormulaError(f"unexpected {p.peek()[1]!r} in the formula")
    return list(dict.fromkeys(p.names))


def evaluate(text: str, values: dict[str, Decimal]) -> Decimal | None:
    """The formula's value over `values`; None when a name has no value. ZeroDenominator on a division by zero."""
    p = _Parser(tokens(text), values)
    with localcontext() as ctx:
        ctx.prec = 28
        try:
            result = p.expr(0)
        except (InvalidOperation, DivisionByZero) as e:
            raise ZeroDenominator("denominator is zero") from e
    if p.peek() is not None:
        raise FormulaError(f"unexpected {p.peek()[1]!r} in the formula")
    if result is not None and abs(result) > MAX_RESULT:
        raise FormulaError("the result is too large to be a ratio")
    return result
