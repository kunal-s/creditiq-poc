"""The tool input check, and a turn that runs out of time."""

import asyncio
import dataclasses
import sqlite3

import pytest

from assistant.tools.inputs import problem

from .conftest import Harness
from .fakes import completion

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["lines"],
          "properties": {"lines": {"type": "array", "minItems": 1, "maxItems": 2, "items": {"type": "string", "maxLength": 5}},
                         "years": {"type": "array", "items": {"type": "string", "pattern": "^FY\\d{4}$"}},
                         "unit": {"type": "string", "enum": ["x", "%"]}, "only": {"type": "boolean"},
                         "n": {"type": "integer", "minimum": 1, "maximum": 3}}}


@pytest.mark.parametrize("value", [
    {}, {"lines": []}, {"lines": ["a", "b", "c"]}, {"lines": ["toolong"]}, {"lines": [1]}, {"lines": "ebitda"},
    {"lines": ["a"], "years": ["2026"]}, {"lines": ["a"], "unit": "days"}, {"lines": ["a"], "only": "yes"},
    {"lines": ["a"], "n": 0}, {"lines": ["a"], "n": 4}, {"lines": ["a"], "n": True}, {"lines": ["a"], "extra": 1},
])
def test_bad_inputs_are_named(value):
    assert problem(SCHEMA, value, "input")


def test_good_input_passes():
    assert problem(SCHEMA, {"lines": ["a"], "years": ["FY2026"], "unit": "x", "only": True, "n": 2}, "input") is None


def test_a_slow_turn_times_out_and_is_saved(cfg, engine, store):
    limits = cfg.runtime.limits.model_copy(update={"turn_timeout_s": 0.3})
    short = dataclasses.replace(cfg, runtime=cfg.runtime.model_copy(update={"limits": limits}))
    h = Harness(short, engine, store)

    async def slow(_body):
        await asyncio.sleep(2)
        return completion(text="late")

    class Slow:
        provider, request_model = "azure", "x"
        async def send(self, body, deadline, on_attempt):
            return await slow(body)

    h.app.state.provider = Slow()
    r = h.ask("Current ratio?")
    assert r.status_code == 504 and r.json()["error"] == "timeout"
    with sqlite3.connect(store.path) as c:
        assert c.execute("SELECT error FROM messages").fetchall() == [("timeout",)]
        assert c.execute("SELECT busy_until FROM chats").fetchone()[0] is None
    h.close()
