import shutil
from pathlib import Path

import pytest
import yaml

from copilot.cli import main
from copilot.config import ConfigError, load_dir

CONFIG = Path(__file__).resolve().parent.parent / "config"


@pytest.fixture
def cfgdir(tmp_path):
    d = tmp_path / "c"
    shutil.copytree(CONFIG, d)
    return d


def edit(d, name, fn):
    p = d / name
    data = yaml.safe_load(p.read_text())
    fn(data)
    p.write_text(yaml.safe_dump(data))


def test_shipped_config_loads_and_hash_is_stable():
    a, b = load_dir(CONFIG), load_dir(CONFIG)
    assert a.hash == b.hash and len(a.hash) == 64
    assert a.use_case("explain_rejections").tools == ["get_rejection_reasons"]


def test_hash_changes_with_prompt(cfgdir):
    before = load_dir(cfgdir).hash
    (cfgdir / "prompts" / "router.md").write_text("changed")
    assert load_dir(cfgdir).hash != before


def test_unknown_tool_refused(cfgdir):
    edit(cfgdir, "registry.yaml", lambda d: d["use_cases"][0]["tools"].append("nope"))
    with pytest.raises(ConfigError, match="unknown tool"):
        load_dir(cfgdir)


def test_read_use_case_cannot_use_act_tool(cfgdir):
    edit(cfgdir, "tools.yaml", lambda d: d["tools"][0].update(kind="act"))
    with pytest.raises(ConfigError, match="read use case cannot use"):
        load_dir(cfgdir)


def test_context_key_must_be_allowed(cfgdir):
    edit(cfgdir, "host.yaml", lambda d: d.update(context_keys=[]))
    with pytest.raises(ConfigError, match="context_keys"):
        load_dir(cfgdir)


def test_missing_prompt_and_extra_field_refused(cfgdir):
    (cfgdir / "prompts" / "explain_rejections.md").unlink()
    with pytest.raises(ConfigError, match="not found in prompts"):
        load_dir(cfgdir)
    edit(cfgdir, "llm.yaml", lambda d: d.update(top_p=0.5))
    with pytest.raises(ConfigError):
        load_dir(cfgdir)


def test_path_placeholder_needs_param(cfgdir):
    edit(cfgdir, "tools.yaml", lambda d: d["tools"][0].update(path="/x/{other}"))
    with pytest.raises(ConfigError, match="placeholders"):
        load_dir(cfgdir)


def test_cli(capsys, cfgdir):
    assert main(["config-validate", str(cfgdir)]) == 0
    assert "9 use cases, 6 tools" in capsys.readouterr().out
    (cfgdir / "llm.yaml").unlink()
    assert main(["config-validate", str(cfgdir)]) == 1


def _use_case(d, uid):
    return next(u for u in d["use_cases"] if u["id"] == uid)


def test_a_use_case_writing_from_the_previous_answer_calls_no_tool_and_is_a_draft(cfgdir):
    cfg = load_dir(cfgdir)
    uc = cfg.use_case("draft_email_from_answer")
    assert uc.from_answer and uc.tools == [] and cfg.act_for("draft_email_from_answer").id == "send_followup_email"
    assert cfg.act_for("draft_followup_email").id == "send_followup_email"
    edit(cfgdir, "registry.yaml", lambda d: _use_case(d, "draft_email_from_answer").update(tools=["get_rejection_reasons"]))
    with pytest.raises(ConfigError, match="calls no tool"):
        load_dir(cfgdir)


def test_every_other_use_case_still_needs_a_tool(cfgdir):
    edit(cfgdir, "registry.yaml", lambda d: _use_case(d, "explain_rejections").update(tools=[]))
    with pytest.raises(ConfigError, match="needs at least one tool"):
        load_dir(cfgdir)


def test_a_use_case_about_a_document_needs_its_context_key_allowed(cfgdir):
    edit(cfgdir, "host.yaml", lambda d: d.update(context_keys=["case_id"]))
    with pytest.raises(ConfigError, match="document_id"):
        load_dir(cfgdir)


def test_one_draft_is_sent_by_one_act_only(cfgdir):
    def twice(d):
        send = _use_case(d, "send_followup_email")
        d["use_cases"].append({**send, "id": "send_again", "act": {**send["act"], "from_draft": "draft_email_from_answer"}})
    edit(cfgdir, "registry.yaml", twice)
    with pytest.raises(ConfigError, match="more than one act use case sends the draft of draft_email_from_answer"):
        load_dir(cfgdir)
