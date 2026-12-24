"""Configuration loading, the store's guarantees, the usage summary and the command line."""

import json
import os
import shutil
import sqlite3
import stat
from datetime import date

import pytest

from assistant import cli, config, usage
from assistant.config import ConfigError

from .conftest import CONFIG


def copy_config(tmp_path):
    folder = tmp_path / "config"
    shutil.copytree(CONFIG, folder)
    return folder


def test_shipped_config_is_valid(cfg):
    assert cfg.llm.provider == "azure" and cfg.llm.api_key_env == "AZURE_OPENAI_API_KEY"
    assert len(cfg.tools.tools) == 9 and len(cfg.version) == 12
    assert cli.validate(CONFIG) == []


@pytest.mark.parametrize("file, change, words", [
    ("llm.yaml", lambda s: s.replace("deployment:", "#deployment:"), "deployment"),
    ("llm.yaml", lambda s: s + "\ntop_p: 0.9\n", "top_p"),
    ("runtime.yaml", lambda s: s.replace("max_model_calls: 6", "max_model_calls: 3"), "max_model_calls"),
    ("tools.yaml", lambda s: s.replace("name: get_parties", "name: get_policy_results"), "unique"),
    ("ratios.yaml", lambda s: s + "\n  - nonsense\n", "ratios.yaml"),
])
def test_bad_config_is_refused_naming_the_file(tmp_path, file, change, words):
    folder = copy_config(tmp_path)
    path = folder / file
    path.write_text(change(path.read_text()))
    with pytest.raises(ConfigError) as e:
        config.load(folder)
    assert file in str(e.value) or words in str(e.value)


def test_a_tool_without_a_handler_fails_validation(tmp_path):
    folder = copy_config(tmp_path)
    path = folder / "tools.yaml"
    path.write_text(path.read_text().replace("name: get_parties", "name: get_weather"))
    assert any("get_weather" in p for p in cli.validate(folder))


def test_settings_mode_and_folders(monkeypatch, tmp_path, cfg):
    monkeypatch.setenv("ASSISTANT_MODEL_MODE", "LIVE")
    monkeypatch.setenv("CREDITIQ_DATA_ROOT", str(tmp_path))
    s = config.settings(cfg)
    assert s.model_mode == "live" and s.data_dir == tmp_path / "assistant" and s.port == 8020
    monkeypatch.setenv("ASSISTANT_MODEL_MODE", "sometimes")
    with pytest.raises(ConfigError):
        config.settings(cfg)


def test_store_is_private_and_append_only(store):
    assert stat.S_IMODE(os.stat(store.folder).st_mode) == 0o700
    store.create_chat("c1", "BBG-2026-000101", "u1", "bbg")
    store.save_turn(chat_id="c1", message_id="m1", question="q", reply={"answer": "a"}, confidence="high", error=None,
                    ms=5, tool_calls=[], model_calls=[])
    with sqlite3.connect(store.path) as c, pytest.raises(sqlite3.DatabaseError):
        c.execute("UPDATE messages SET question = 'changed'")
    with sqlite3.connect(store.path) as c, pytest.raises(sqlite3.DatabaseError):
        c.execute("DELETE FROM messages")


def test_history_skips_failed_turns(store):
    store.create_chat("c1", "BBG-2026-000101", "u1", "bbg")
    store.save_turn(chat_id="c1", message_id="m1", question="q1", reply={"answer": "a1"}, confidence="high", error=None,
                    ms=1, tool_calls=[], model_calls=[])
    store.save_turn(chat_id="c1", message_id="m2", question="q2", reply={"error": "timeout"}, confidence=None,
                    error="timeout", ms=1, tool_calls=[], model_calls=[])
    assert store.history("c1", 6) == [{"question": "q1", "answer": "a1", "confidence": "high"}]


def test_recordings_round_trip_through_the_cli(tmp_path, monkeypatch, store):
    store.record("h" * 64, {"choices": []}, "m")
    monkeypatch.setenv("ASSISTANT_DATA_DIR", str(store.folder))
    out = tmp_path / "rec.json"
    assert cli.main(["export-recordings", str(out)]) == 0
    other = tmp_path / "other"
    monkeypatch.setenv("ASSISTANT_DATA_DIR", str(other))
    assert cli.main(["import-recordings", str(out)]) == 0
    assert json.loads(out.read_text())[0]["request_hash"] == "h" * 64
    assert cli.main(["config-validate", str(CONFIG)]) == 0
    monkeypatch.setenv("ASSISTANT_CONFIG_DIR", str(tmp_path / "missing"))
    assert cli.main(["export-recordings", str(out)]) == 2


def test_usage_summary_groups_by_local_day():
    rows = [{"id": "1", "at": "2026-12-22T20:00:00+00:00", "task": "agent", "model": "m", "status": "ok", "source": "live",
             "latency_ms": 100, "input_tokens": 10},
            {"id": "2", "at": "2026-12-23T01:00:00+00:00", "task": "agent", "model": "m", "status": "error",
             "kind": "quota", "source": "live"},
            {"id": "3", "at": "2026-12-23T02:00:00+00:00", "task": "agent", "model": "m", "status": "miss", "kind": "no_recording",
             "source": "replay_miss"}]
    out = usage.summary(rows, date(2026, 12, 23), date(2026, 12, 23), "Asia/Kolkata")
    assert out[0]["day"] == "2026-12-23" and out[0]["calls"] == 3
    assert out[0]["errors"] == {"quota": 1, "no_recording": 1}
    assert out[0]["replay_misses"] == 1 and out[0]["latency_ms_p50"] == 100.0
    page = usage.calls(rows, date(2026, 12, 23), date(2026, 12, 23), "UTC", status="error")
    assert page["total"] == 1 and page["rows"][0]["service"] == "assistant"
