"""The service's configuration folder (services/assistant/config, or ASSISTANT_CONFIG_DIR), loaded once at start and
validated: unknown keys are errors, so a sampling parameter other than temperature and seed cannot reach a model
request (CLAUDE.md rule 6). `version` is a hash of the files, reported by /health."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

FILES = ("host.yaml", "llm.yaml", "runtime.yaml", "tools.yaml", "ratios.yaml", "prompts/agent.md")


class ConfigError(RuntimeError):
    """The configuration folder cannot be used; the message names the file and the problem."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class HostConfig(_Strict):
    base_url: str
    identity_path: str = "/api/auth/session"
    identity_timeout_s: float = Field(5, gt=0, le=60)
    cors_origins: list[str] = []
    case_id_pattern: str

    @field_validator("case_id_pattern")
    @classmethod
    def _compiles(cls, v: str) -> str:
        try:
            re.compile(v)
        except re.error as e:
            raise ValueError(f"case_id_pattern is not a valid pattern: {e}") from e
        return v


class RetryConfig(_Strict):
    server_attempts: int = Field(3, ge=1, le=10)
    server_backoff_s: list[float] = [2, 4]
    backoff_jitter: float = Field(0.2, ge=0, le=1)
    rate_limit_attempts: int = Field(3, ge=1, le=10)
    rate_limit_wait_s: float = Field(60, ge=0)
    max_wait_s: float = Field(90, ge=0)
    breaker_failures: int = Field(5, ge=1)
    breaker_cooldown_s: float = Field(120, ge=0)


class LlmConfig(_Strict):
    provider: Literal["openai", "azure"]
    base_url: str
    api_key_env: str
    deployment: str | None = None
    model: str
    temperature: float = Field(0, ge=0, le=2)
    seed: int | None = 1
    timeout_s: float = Field(60, gt=0, le=600)
    retry: RetryConfig = RetryConfig()

    @model_validator(mode="after")
    def _azure_needs_deployment(self) -> "LlmConfig":
        if self.provider == "azure" and not (self.deployment or "").strip():
            raise ValueError("provider azure needs `deployment`: the name the model was deployed under")
        return self


class Limits(_Strict):
    max_rounds: int = Field(4, ge=1, le=10)
    max_tool_calls: int = Field(5, ge=1, le=10)
    max_model_calls: int = Field(6, ge=2, le=20)
    # Input plus output tokens of all the model calls of one question. When the next call that may still ask for
    # tools would go past it, the tools are turned off and the model answers from the results it has; that final
    # call is always made, so a question is never left without an answer.
    max_tokens_per_question: int = Field(10000, ge=2000, le=200000)
    history_turns: int = Field(6, ge=0, le=20)
    max_question_chars: int = Field(2000, ge=10, le=20000)
    max_result_chars: int = Field(6000, ge=500)
    max_string_chars: int = Field(120, ge=20)
    max_name_chars: int = Field(60, ge=10)
    max_card_documents: int = Field(30, ge=5)
    tool_timeout_s: float = Field(10, gt=0)
    turn_timeout_s: float = Field(90, gt=0)
    turns_per_user_per_minute: int = Field(6, ge=1)
    turns_per_user_per_day: int = Field(200, ge=1)

    @model_validator(mode="after")
    def _enough_calls(self) -> "Limits":
        if self.max_model_calls < self.max_rounds + 1:
            raise ValueError("max_model_calls must leave room for the rounds and one final call")
        return self


class Messages(_Strict):
    other_case: str
    failed: str
    refused: str
    missing_case: str
    too_many: str
    not_open: str
    low_warning: str
    timeout: str


class Notes(_Strict):
    """The note texts of a medium-confidence answer (plan 5.8); `missing` takes {missing}."""
    other_source: str
    from_question: str
    no_data: str
    missing: str
    second_method: str
    not_approved: str
    limit: str
    cut_short: str
    not_party_statement: str
    other_same_type: str
    repeats_earlier: str

    @field_validator("missing")
    @classmethod
    def _names_the_figures(cls, v: str) -> str:
        if "{missing}" not in v:
            raise ValueError("the missing note must contain {missing}")
        return v


class TraceConfig(_Strict):
    """What the trace of a question keeps (GET /chat/trace/{message_id}, `assistant.cli trace`). The steps are always
    kept; `keep_messages` adds the messages each model call was sent, so a wrong answer can be traced to the
    instructions, a tool's description or a tool's result."""
    keep_messages: bool = True
    max_message_chars: int = Field(20000, ge=500)


class RuntimeConfig(_Strict):
    limits: Limits
    messages: Messages
    notes: Notes
    trace: TraceConfig = TraceConfig()


class ToolSpec(_Strict):
    name: str
    permission: str
    engine_routes: list[str]
    description: str
    input_schema: dict[str, Any]

    @field_validator("input_schema")
    @classmethod
    def _object(cls, v: dict) -> dict:
        if v.get("type") != "object" or v.get("additionalProperties") is not False:
            raise ValueError("input_schema must be an object with additionalProperties: false")
        return v


class ToolsConfig(_Strict):
    tools: list[ToolSpec]

    @model_validator(mode="after")
    def _unique(self) -> "ToolsConfig":
        names = [t.name for t in self.tools]
        if len(names) != len(set(names)):
            raise ValueError("tool names must be unique")
        return self


class RatioMethod(_Strict):
    id: str
    expression: str
    formula: str


class RatioEntry(_Strict):
    key: str
    label: str
    unit: Literal["x", "%", "days"]
    names: list[str] = []
    expression: str
    formula: str
    methods: list[RatioMethod] = []


def _plain(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum())


class RatiosConfig(_Strict):
    ratios: list[RatioEntry] = []
    # Other words for a ratio the engine works out (a spread row or a policy norm, by its key); the figure is
    # always the engine's, these only help find it.
    also_called: dict[str, list[str]] = {}

    @model_validator(mode="after")
    def _one_meaning_per_name(self) -> "RatiosConfig":
        seen: dict[str, str] = {}
        for owner, names in [(e.key, [e.key, e.label, *e.names]) for e in self.ratios] + list(self.also_called.items()):
            for n in names:
                if seen.setdefault(_plain(n), owner) != owner:
                    raise ValueError(f"{n!r} names both {seen[_plain(n)]} and {owner}")
        return self


@dataclass(frozen=True)
class Config:
    host: HostConfig
    llm: LlmConfig
    runtime: RuntimeConfig
    tools: ToolsConfig
    ratios: RatiosConfig
    prompt: str
    version: str
    folder: Path


def _read(folder: Path, name: str) -> str:
    path = folder / name
    if not path.is_file():
        raise ConfigError(f"{name}: missing in {folder}")
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        raise ConfigError(f"{name}: empty")
    return text


def _yaml(folder: Path, name: str) -> dict:
    try:
        data = yaml.safe_load(_read(folder, name))
    except yaml.YAMLError as e:
        raise ConfigError(f"{name}: not valid YAML ({e.__class__.__name__})") from e
    if not isinstance(data, dict):
        raise ConfigError(f"{name}: must hold a mapping")
    return data


def _model(cls: type[BaseModel], folder: Path, name: str) -> Any:
    try:
        return cls.model_validate(_yaml(folder, name))
    except ValidationError as e:
        problems = "; ".join(f"{'.'.join(str(p) for p in err['loc']) or '(file)'}: {err['msg']}" for err in e.errors())
        raise ConfigError(f"{name}: {problems}") from e


def load(folder: str | Path) -> Config:
    """The configuration in `folder`; ConfigError names the first file that cannot be used."""
    folder = Path(folder)
    if not folder.is_dir():
        raise ConfigError(f"configuration folder not found: {folder}")
    digest = hashlib.sha256()
    for name in FILES:
        digest.update(name.encode())
        digest.update(_read(folder, name).encode())
    return Config(
        host=_model(HostConfig, folder, "host.yaml"),
        llm=_model(LlmConfig, folder, "llm.yaml"),
        runtime=_model(RuntimeConfig, folder, "runtime.yaml"),
        tools=_model(ToolsConfig, folder, "tools.yaml"),
        ratios=_model(RatiosConfig, folder, "ratios.yaml"),
        prompt=_read(folder, "prompts/agent.md").strip(),
        version=digest.hexdigest()[:12],
        folder=folder,
    )


def default_folder() -> Path:
    return Path(os.environ.get("ASSISTANT_CONFIG_DIR") or Path(__file__).resolve().parent.parent / "config")


@dataclass(frozen=True)
class Settings:
    """What the environment sets (plan 5.1): port, engine URL, model mode, folders, browser origins."""

    port: int
    engine_url: str
    model_mode: str
    config_dir: Path
    data_dir: Path
    cors_origins: list[str]


MODES = ("replay", "record", "live")


def settings(cfg: Config | None = None) -> Settings:
    mode = os.environ.get("ASSISTANT_MODEL_MODE", "replay").strip().lower()
    if mode not in MODES:
        raise ConfigError(f"ASSISTANT_MODEL_MODE must be one of {', '.join(MODES)}, not {mode!r}")
    data_root = os.environ.get("CREDITIQ_DATA_ROOT") or str(Path(__file__).resolve().parents[3] / "workflow" / "data")
    origins = os.environ.get("ASSISTANT_CORS_ORIGINS")
    return Settings(
        port=int(os.environ.get("ASSISTANT_PORT", "8020")),
        engine_url=(os.environ.get("ASSISTANT_ENGINE_URL") or (cfg.host.base_url if cfg else "http://127.0.0.1:8010")).rstrip("/"),
        model_mode=mode,
        config_dir=default_folder(),
        data_dir=Path(os.environ.get("ASSISTANT_DATA_DIR") or Path(data_root) / "assistant"),
        cors_origins=[o.strip() for o in origins.split(",") if o.strip()] if origins else list(cfg.host.cors_origins if cfg else []),
    )
