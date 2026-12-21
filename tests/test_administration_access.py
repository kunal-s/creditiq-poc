"""Who may use the Administration screen: config/roles.yaml `administration.access` keeps it to the
Administrator or opens it, with its menu, to every role."""

import pytest
import yaml
from fastapi.testclient import TestClient

from engine import config
from tests.conftest import sign_in

ANALYST = "ananya.krishnan@rblbank.com"
RM = "arjun.deshpande@rblbank.com"


def _session(client: TestClient, email: str) -> dict:
    response = client.get("/api/auth/session", headers=sign_in(client, email))
    assert response.status_code == 200, response.text
    return response.json()


def test_kept_to_the_administrator_an_analyst_reads_but_does_not_publish(client: TestClient):
    user = _session(client, ANALYST)
    assert "config.read" in user["permissions"] and "config.publish" not in user["permissions"]
    assert "administration" not in _session(client, RM)["navGroups"]


def test_open_to_everyone_every_role_administers(client: TestClient, administration_access: dict):
    administration_access["access"] = "everyone"
    admin = set(config.load_roles_config()["permissions"]["administrator"])
    for email in (ANALYST, RM):
        user = _session(client, email)
        assert admin <= set(user["permissions"]), email
        assert user["navGroups"][-2:] == ["administration", "help"], email
    response = client.post("/api/admin/settings/preview", headers=sign_in(client, RM), json={})
    assert response.status_code != 403, response.text


def test_an_unknown_access_is_refused(administration_access: dict):
    administration_access["access"] = "all"
    with pytest.raises(ValueError, match="administration.access"):
        config.role_permissions("analyst")


def test_the_file_names_a_role_and_a_menu_that_exist():
    raw = yaml.safe_load((config.REPO_ROOT / "config" / "roles.yaml").read_text())
    admin = raw["administration"]
    assert admin["access"] in ("administrator", "everyone")
    assert admin["role"] in {r["id"] for r in raw["roles"]}
    assert admin["navGroup"] in {g for groups in raw["navByRole"].values() for g in groups}
