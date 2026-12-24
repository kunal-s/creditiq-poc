"""Azure OpenAI's v1 API: base_url is <endpoint>/openai/v1 (no api-version), the key goes in an `api-key` header, and
the request's `model` is the deployment's name (as the CAM copilot's Azure path does). `model` in llm.yaml stays the
model id, for the call log and the prices."""

from __future__ import annotations

from .openai_chat import OpenAIChat


class AzureChat(OpenAIChat):
    provider = "azure"

    @property
    def request_model(self) -> str:
        return self.cfg.deployment or self.cfg.model

    def headers(self) -> dict:
        return {"api-key": self.key or "", "Content-Type": "application/json"}
