"""Every engine read, with the user's own token (plan 5.2, 5.6). Reads are cached for one turn, so the case card and
the tools see the same answer and the engine is asked once. A 401 ends the turn (NotSignedIn); every other answer is
returned with its status for the caller to map: 200 ok, 403 not permitted, 404 not on this case, 409 not open yet,
0 for no answer (connection error or timeout), 5xx for an engine failure. The token is never logged."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

NO_ANSWER = 0


class NotSignedIn(Exception):
    """The engine refused the user's token."""


@dataclass(frozen=True)
class Read:
    status: int
    body: Any = None

    @property
    def ok(self) -> bool:
        return self.status == 200

    @property
    def detail(self) -> str | None:
        return self.body.get("detail") if isinstance(self.body, dict) and isinstance(self.body.get("detail"), str) else None


def case_path(case_id: str, rest: str = "") -> str:
    return f"/api/cases/{quote(case_id, safe='')}{rest}"


GET_RETRIES = 1          # one more try after no answer (a timeout or a dropped connection)


class EngineClient:
    """One user's reads for one turn."""

    def __init__(self, http: httpx.AsyncClient, base_url: str, token: str, timeout_s: float):
        self._http, self._base, self._token, self._timeout = http, base_url.rstrip("/"), token, timeout_s
        self._cache: dict[str, asyncio.Task] = {}

    async def get(self, path: str) -> Read:
        task = self._cache.get(path)
        if task is None:
            task = asyncio.ensure_future(self._get(path))
            self._cache[path] = task
        return await asyncio.shield(task)

    async def _get(self, path: str) -> Read:
        # Reads only, so one more try is safe: on a busy machine one checklist read ran past the timeout and the
        # answer was "the case data could not be read just now".
        for attempt in range(1 + GET_RETRIES):
            try:
                resp = await self._http.get(self._base + path, headers={"Authorization": f"Bearer {self._token}"},
                                            timeout=self._timeout)
                break
            except (httpx.TimeoutException, httpx.TransportError):
                if attempt == GET_RETRIES:
                    return Read(NO_ANSWER)
        if resp.status_code == 401:
            raise NotSignedIn()
        try:
            body = resp.json()
        except ValueError:
            body = None
        return Read(resp.status_code, body)
