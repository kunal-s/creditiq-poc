"""Bootstrap config for the engine: roles, permissions, the sign-in
directory (config/roles.yaml) and operational settings (config/app.yaml).

Authored YAML, read-only here. The configuration *writer* (publish and
versioning under the data root) is a separate package this module must
never import (CLAUDE.md rule 4).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]


@lru_cache
def load_roles_config() -> dict:
    path = REPO_ROOT / "config" / "roles.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@lru_cache
def load_app_config() -> dict:
    path = REPO_ROOT / "config" / "app.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def feature_enabled(name: str) -> bool:
    """Whether a feature is switched on in config/app.yaml `features:` (on when not named, so a
    deployment that predates the switch keeps what it had)."""
    return bool((load_app_config().get("features") or {}).get(name, True))


def role_label(role_id: str) -> str:
    for role in load_roles_config()["roles"]:
        if role["id"] == role_id:
            return role["label"]
    raise KeyError(f"unknown role id {role_id!r}")


def _administration_for_everyone(roles: dict) -> dict | None:
    """roles.yaml `administration`, when it opens the Administration screen to every role; else None."""
    admin = roles.get("administration") or {}
    access = admin.get("access", "administrator")
    if access not in ("administrator", "everyone"):
        raise ValueError(f"roles.yaml administration.access: {access!r} is not 'administrator' or 'everyone'")
    return admin if access == "everyone" else None


def role_permissions(role_id: str) -> list[str]:
    """What the role may do: its own permissions, and the administering role's too when roles.yaml
    `administration.access` is `everyone`."""
    roles = load_roles_config()
    granted = roles.get("permissions", {})
    out = list(granted.get(role_id, []))
    if admin := _administration_for_everyone(roles):
        out += [p for p in granted.get(admin["role"], []) if p not in out]
    return out


def role_nav_groups(role_id: str) -> list[str]:
    """The menu groups the role sees: its own, with the Administration group before the last one
    (help) when roles.yaml `administration.access` is `everyone`."""
    roles = load_roles_config()
    groups = list(roles["navByRole"].get(role_id, []))
    admin = _administration_for_everyone(roles)
    if admin and admin.get("navGroup") and admin["navGroup"] not in groups:
        groups.insert(max(len(groups) - 1, 0), admin["navGroup"])
    return groups


def find_user(email: str) -> dict | None:
    email = email.strip().lower()
    for user in load_roles_config()["users"]:
        if user["email"].lower() == email:
            return user
    return None


def find_user_by_id(user_id: str) -> dict | None:
    for user in load_roles_config()["users"]:
        if user["id"] == user_id:
            return user
    return None


def option_list(key: str) -> list[dict]:
    """An option list in app.yaml. Lists with a default (products,
    bank_stages) keep their options under `options`."""
    node = load_app_config()[key]
    return node["options"] if isinstance(node, dict) else node


def option_ids(key: str) -> set[str]:
    """Ids of an option list in app.yaml (channels, constitutions, facilities,
    products, case_types, branches, bank_stages)."""
    return {item["id"] for item in option_list(key)}


def option_default(key: str) -> str | None:
    """The configured default of an option list, or None if it has none."""
    node = load_app_config()[key]
    return node.get("default") if isinstance(node, dict) else None


def branch_for_label(label: str | None) -> str | None:
    """The branch id whose label matches a user's branch (case-insensitive)."""
    if not label:
        return None
    needle = label.strip().lower()
    return next((b["id"] for b in option_list("branches") if b["label"].lower() == needle), None)
