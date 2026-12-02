import secrets
import time
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest
from test_app import by_label, project_page
from test_server_access import ISSUER, identity

import server_ui
from organization import empty_project
from server_access import AccessRegistry

APP = Path(__file__).resolve().parents[1] / "app.py"


class VerifiedUser(dict):
    @property
    def is_logged_in(self):
        return bool(self)


def setup_server(tmp_path, monkeypatch, subject):
    config = tmp_path / "server.toml"
    config.write_text(f'issuer = "{ISSUER}"\nadmin_subjects = ["admin"]\n')
    monkeypatch.setenv("RELIABILITY_MODE", "server")
    monkeypatch.setenv("RELIABILITY_SERVER_CONFIG", str(config))
    monkeypatch.setenv("RELIABILITY_PROJECTS_DIR", str(tmp_path / "server"))
    user = (
        VerifiedUser(
            iss=ISSUER,
            sub=subject,
            name=subject,
            email="engineer@example.test",
            iat=time.time() - 5,
            exp=time.time() + 3600,
        )
        if subject
        else VerifiedUser()
    )
    monkeypatch.setattr(st, "user", user)
    # Exercise the app's authorization boundary after a verified OIDC callback.
    # Live provider redirects/credentials are a separate deployment acceptance test.
    monkeypatch.setattr(server_ui, "validate_auth_configuration", lambda: None)
    return AccessRegistry(tmp_path / "server"), user


def test_unsigned_user_cannot_initialize_or_read_projects(tmp_path, monkeypatch):
    access, _ = setup_server(tmp_path, monkeypatch, None)
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not app.exception
    assert [button.label for button in app.button] == ["Sign in"]
    assert not list(access.root.glob("*/project.sqlite3"))
    assert "project_doc" not in app.session_state


def test_pending_identity_sees_no_project_data(tmp_path, monkeypatch):
    access, _ = setup_server(tmp_path, monkeypatch, "pending")
    admin = identity("admin")
    access.register(admin)
    access.create(admin, empty_project("Confidential design"))
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not app.exception
    assert any("awaiting administrator approval" in message.value for message in app.info)
    assert "project_doc" not in app.session_state


def test_identity_change_clears_cached_project_and_export(tmp_path, monkeypatch):
    access, user = setup_server(tmp_path, monkeypatch, "admin")
    admin = identity("admin")
    access.register(admin)
    access.create(admin, empty_project("Administrator project"))
    engineer = identity("engineer")
    access.register(engineer)
    access.approve(admin, engineer.key, True)
    access.create(engineer, empty_project("Engineer project"))
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not app.exception
    app.session_state.project_export = b"sensitive cached bytes"
    user["sub"] = "engineer"
    app.run()
    assert not app.exception
    assert app.session_state.project_doc["name"] == "Engineer project"
    assert "project_export" not in app.session_state


def test_revoked_session_clears_project_on_next_rerun(tmp_path, monkeypatch):
    access, _ = setup_server(tmp_path, monkeypatch, "engineer")
    admin, engineer = identity("admin"), identity("engineer")
    access.register(admin)
    access.register(engineer)
    access.approve(admin, engineer.key, True)
    path = access.create(admin, empty_project("Shared design"))
    access.set_member(admin, path, engineer.key, "editor")
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not app.exception
    assert app.session_state.project_doc["name"] == "Shared design"
    access.set_member(admin, path, engineer.key, None)
    app.session_state.project_export = b"previous export"
    app.run()
    assert not app.exception
    assert app.session_state.project_doc["name"] == "My first project"
    assert "project_export" not in app.session_state


def test_administrator_approves_account_and_grants_project_access_in_ui(tmp_path, monkeypatch):
    access, _ = setup_server(tmp_path, monkeypatch, "admin")
    admin, engineer = identity("admin"), identity("engineer")
    access.register(admin)
    access.register(engineer)
    path = access.create(admin, empty_project("Shared after approval"))
    legacy = access.root / "legacy"
    from projects import ProjectStore

    ProjectStore(legacy).save(empty_project("Legacy"), 0)
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    project_page(app, "Project Settings")
    assert not app.exception
    by_label(app.selectbox, "Account").set_value(engineer.key)
    by_label(app.button, "Save account access").click().run()
    assert not app.exception
    by_label(app.selectbox, "Approved account").set_value(engineer.key)
    by_label(app.selectbox, "Access").set_value("Editor")
    by_label(app.button, "Update access").click().run()
    assert not app.exception
    assert (engineer.key, "editor") in access.members(admin, path)
    by_label(app.button, "Assign project to me").click().run()
    assert not app.exception
    assert (admin.key, "owner") in access.members(admin, legacy)


def test_editor_does_not_see_access_management(tmp_path, monkeypatch):
    access, _ = setup_server(tmp_path, monkeypatch, "engineer")
    admin, engineer = identity("admin"), identity("engineer")
    access.register(admin)
    access.register(engineer)
    access.approve(admin, engineer.key, True)
    path = access.create(admin, empty_project("Shared"))
    access.set_member(admin, path, engineer.key, "editor")
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    project_page(app, "Project Settings")
    assert not app.exception
    assert "Update access" not in [button.label for button in app.button]
    assert "Save account access" not in [button.label for button in app.button]


def test_missing_server_configuration_stops_before_projects_open(tmp_path, monkeypatch):
    monkeypatch.setenv("RELIABILITY_MODE", "server")
    monkeypatch.delenv("RELIABILITY_SERVER_CONFIG", raising=False)
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not app.exception
    assert any("setup is incomplete" in error.value for error in app.error)
    assert "project_doc" not in app.session_state


def test_local_mode_rejects_network_binding(monkeypatch):
    monkeypatch.setenv("RELIABILITY_MODE", "local")
    original = st.get_option

    def option(key):
        if key == "server.address":
            return "0.0.0.0"  # noqa: S104 - test that unrestricted binding is rejected
        return original(key)

    monkeypatch.setattr(st, "get_option", option)
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not app.exception
    assert any("restricted to loopback" in error.value for error in app.error)
    assert "project_doc" not in app.session_state


def test_expired_identity_clears_state_and_offers_fresh_sign_in(tmp_path, monkeypatch):
    _, user = setup_server(tmp_path, monkeypatch, "admin")
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not app.exception
    user["iat"] = time.time() - 7200
    app.session_state.project_export = b"cached"
    app.run()
    assert any("expired" in error.value for error in app.error)
    assert "project_doc" not in app.session_state
    assert "project_export" not in app.session_state
    called = []
    monkeypatch.setattr(st, "logout", lambda: called.append("logout"))
    by_label(app.button, "Sign out and try again").click().run()
    assert called == ["logout"]


def test_unsigned_callback_cannot_bypass_authentication(tmp_path, monkeypatch):
    access, _ = setup_server(tmp_path, monkeypatch, None)
    with pytest.raises(PermissionError, match="Sign in"):
        server_ui.project_store(access.root / "any-project")


def test_sign_in_control_uses_configured_oidc_flow(tmp_path, monkeypatch):
    setup_server(tmp_path, monkeypatch, None)
    called = []
    monkeypatch.setattr(st, "login", lambda: called.append("login"))
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    by_label(app.button, "Sign in").click().run()
    assert called == ["login"]


@pytest.mark.parametrize(
    "change", [None, "missing", "short_cookie", "http_callback", "http_provider"]
)
def test_auth_configuration_requires_complete_https_credentials(tmp_path, monkeypatch, change):
    config = tmp_path / "server.toml"
    config.write_text(f'issuer = "{ISSUER}"\nadmin_subjects = []\n')
    monkeypatch.setenv("RELIABILITY_SERVER_CONFIG", str(config))
    auth: dict[str, str] = {
        "redirect_uri": "https://app.example.test/oauth2callback",
        "cookie_secret": "test-only-" * 5,
        "client_id": "test-client",
        "client_secret": "test-only",
        "server_metadata_url": "https://identity.example.test/.well-known/openid-configuration",
    }
    if change == "missing":
        del auth["client_secret"]
    elif change == "short_cookie":
        auth["cookie_secret"] = secrets.token_urlsafe(2)
    elif change == "http_callback":
        auth["redirect_uri"] = "http://app.example.test/oauth2callback"
    elif change == "http_provider":
        auth["server_metadata_url"] = "http://identity.example.test/config"
    monkeypatch.setattr(st, "secrets", {"auth": auth})
    if change is None:
        server_ui.validate_auth_configuration()
    else:
        with pytest.raises(ValueError):
            server_ui.validate_auth_configuration()


def test_cannot_remove_only_owner_through_ui(tmp_path, monkeypatch):
    setup_server(tmp_path, monkeypatch, "admin")
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    project_page(app, "Project Settings")
    by_label(app.selectbox, "Access").set_value("Remove access")
    by_label(app.button, "Update access").click().run()
    assert not app.exception
    assert any("at least one owner" in error.value for error in app.error)
