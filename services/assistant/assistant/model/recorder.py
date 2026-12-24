"""Record and replay (plan 5.11; CLAUDE.md rule 6). `replay` answers only from recordings and never calls the model
(no recording: model_unavailable, "no recorded answer"); `record` uses a recording when there is one, else calls
the model once and stores its answer; `live` always calls and stores nothing. A safety-filter refusal is stored too
(as REFUSAL), so a blocked question replays as the same refusal. Each attempt and each replay hit or miss becomes one
model call log row."""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any

from ulid import ULID

from ..config import LlmConfig
from . import ModelError, ModelReply, body, parse, request_hash

REFUSAL = "recorded_refusal"     # the key a stored refusal is kept under; no model response has it


class Recorder:
    def __init__(self, cfg: LlmConfig, mode: str, store: Any, provider: Any | None, case_ref: str | None):
        self.cfg, self.mode, self.store, self.provider, self.case_ref = cfg, mode, store, provider, case_ref
        self.rows: list[dict] = []
        self.hashes: list[str] = []

    def _row(self, **kw: Any) -> None:
        self.rows.append({"id": str(ULID()), "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                          "task": "agent", "case_ref": self.case_ref, "provider": self.cfg.provider,
                          "model": self.cfg.model, "mode": self.mode, **kw})

    async def complete(self, messages: list, tools: list, tool_choice: str, deadline: float) -> ModelReply:
        h = request_hash(self.cfg.provider, self.cfg.model, self.cfg.temperature, self.cfg.seed, messages, tools, tool_choice)
        self.hashes.append(h)
        key = h[:16]
        if self.mode in ("replay", "record"):
            recorded = self.store.recording(h)
            if recorded is not None and REFUSAL in recorded:
                kind = str(recorded[REFUSAL].get("kind") or "content_filter")
                self._row(source="replay_hit", request_key=key, attempt=1, status="error", error_code=kind, kind=kind)
                raise ModelError("model_refused", kind, "the model declined to answer")
            if recorded is not None:
                self._row(source="replay_hit", request_key=key, attempt=1, status="ok")
                return parse(recorded)
            if self.mode == "replay":
                self._row(source="replay_miss", request_key=key, attempt=1, status="miss", error_code="no_recording",
                          kind="no_recording")
                raise ModelError("model_unavailable", "no_recording", "no recorded answer for this question")
        if self.provider is None:
            raise ModelError("model_unavailable", "not_configured", "no model is configured")
        request = body(self.provider.request_model, self.cfg.temperature, self.cfg.seed, messages, tools, tool_choice)
        try:
            response = await self.provider.send(
                request, deadline, lambda row: self._row(source="live", request_key=key, **row))
        except ModelError as e:
            # A refusal is the filter's verdict on this request, so it repeats; outages and limits pass, so they are
            # never stored.
            if e.code == "model_refused" and self.mode == "record":
                self.store.record(h, {REFUSAL: {"kind": e.kind}}, self.cfg.model)
            raise
        reply = parse(response)
        if self.mode == "record":
            self.store.record(h, response, self.cfg.model)
        return reply


def provider_for(cfg: LlmConfig, http: Any) -> Any:
    """The adapter llm.yaml names, with its key from the environment (never from a file in the config folder)."""
    from .azure import AzureChat
    from .openai_chat import OpenAIChat
    key = os.environ.get(cfg.api_key_env)
    return (AzureChat if cfg.provider == "azure" else OpenAIChat)(cfg, http, key)


def deadline_in(seconds: float) -> float:
    return time.monotonic() + seconds
