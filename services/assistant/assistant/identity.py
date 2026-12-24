"""Who is asking: the engine's own session route, called with the bearer token the request carries
(host.yaml `identity_path`). The answer gives the user's id, role and permissions; the token is kept only for this
request and passed on to the engine's reads."""

from __future__ import annotations

from dataclasses import dataclass, field

import httpx


class Unauthenticated(Exception):
    """No token, or the engine refused it."""


class IdentityUnavailable(Exception):
    """The engine did not answer the session read."""


@dataclass(frozen=True)
class Principal:
    id: str
    role: str
    permissions: frozenset[str]
    token: str = field(repr=False)     # never printed, logged or stored

    def can(self, permission: str) -> bool:
        return permission in self.permissions


def bearer(header: str | None) -> str | None:
    if not header:
        return None
    scheme, _, token = header.partition(" ")
    token = token.strip()
    return token if scheme.lower() == "bearer" and token else None


async def resolve(http: httpx.AsyncClient, engine_url: str, path: str, token: str | None, timeout_s: float) -> Principal:
    if not token:
        raise Unauthenticated()
    try:
        resp = await http.get(engine_url.rstrip("/") + path, headers={"Authorization": f"Bearer {token}"}, timeout=timeout_s)
    except (httpx.TimeoutException, httpx.TransportError) as e:
        raise IdentityUnavailable() from e
    if resp.status_code in (401, 403):
        raise Unauthenticated()
    if resp.status_code != 200:
        raise IdentityUnavailable()
    try:
        body = resp.json()
        user_id, role = str(body["id"]), str(body.get("role") or "")
        perms = frozenset(str(p) for p in body.get("permissions") or [])
    except (ValueError, KeyError, TypeError) as e:
        raise IdentityUnavailable() from e
    return Principal(user_id, role, perms, token)
