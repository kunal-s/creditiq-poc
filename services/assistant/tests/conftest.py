from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from assistant import config
from assistant.api import create_app
from assistant.config import Settings
from assistant.model.openai_chat import reset_breakers
from assistant.store import Store

from .fakes import TOKEN, FakeEngine, ScriptedModel

CONFIG = Path(__file__).resolve().parents[1] / "config"


@pytest.fixture(scope="session")
def cfg():
    return config.load(CONFIG)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ("ASSISTANT_MODEL_MODE", "ASSISTANT_PORT", "ASSISTANT_ENGINE_URL", "ASSISTANT_DATA_DIR",
                 "ASSISTANT_CORS_ORIGINS", "ASSISTANT_CONFIG_DIR", "AZURE_OPENAI_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    reset_breakers()


@pytest.fixture
def engine():
    return FakeEngine()


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "assistant")


class Harness:
    """A running app over the fake engine, with a scripted model."""

    def __init__(self, cfg, engine, store, mode="live"):
        self.cfg, self.engine, self.store, self.mode = cfg, engine, store, mode
        self.model = ScriptedModel([])
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(engine.handler))
        settings = Settings(port=0, engine_url="http://engine.test", model_mode=mode, config_dir=CONFIG,
                            data_dir=store.folder, cors_origins=["http://localhost:4173"])
        self.app = create_app(cfg, settings, http=self.http, store=store, provider=self.model)
        self.client = TestClient(self.app)
        self.client.__enter__()

    def script(self, *steps):
        self.model.steps = list(steps)

    def ask(self, question, *, case_id=None, chat_id=None, token=TOKEN):
        from .fakes import CASE
        body = {"case_id": case_id or CASE, "question": question}
        if chat_id:
            body["chat_id"] = chat_id
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return self.client.post("/chat", json=body, headers=headers)

    def close(self):
        self.client.__exit__(None, None, None)


@pytest.fixture
def harness(cfg, engine, store):
    h = Harness(cfg, engine, store)
    yield h
    h.close()
