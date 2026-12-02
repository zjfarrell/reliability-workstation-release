"""Streamlit authentication gate and the server's authorized storage adapter."""

import os
from pathlib import Path
from urllib.parse import urlsplit

import streamlit as st

from projects import ProjectStore, project_root
from server_access import (
    AccessDenied,
    AccessRegistry,
    AuthorizedProjectStore,
    IdentityPolicy,
    Principal,
    server_mode,
    verified_identity,
)


def registry() -> AccessRegistry:
    root = os.environ.get("RELIABILITY_PROJECTS_DIR")
    if not root:
        raise ValueError("Server mode requires an explicit RELIABILITY_PROJECTS_DIR.")
    return AccessRegistry(Path(root))


def current_actor() -> Principal:
    if not st.user.is_logged_in:
        raise AccessDenied("Sign in to access projects.")
    return verified_identity(dict(st.user), IdentityPolicy.load())


def project_store(directory):
    if server_mode():
        return AuthorizedProjectStore(registry(), current_actor(), Path(directory))
    return ProjectStore(directory)


def accessible_projects():
    if server_mode():
        return registry().list_projects(current_actor())
    from projects import list_projects

    return list_projects()


def create_project(document):
    if server_mode():
        return registry().create(current_actor(), document)
    path = project_root() / document["id"]
    ProjectStore(path).save(document, 0)
    return path


def import_archive(content):
    if server_mode():
        return registry().import_archive(current_actor(), content)
    from projects import import_project_archive

    return import_project_archive(content)


def validate_auth_configuration() -> None:
    IdentityPolicy.load()
    auth = st.secrets.get("auth", {})
    for key in [
        "redirect_uri",
        "cookie_secret",
        "client_id",
        "client_secret",
        "server_metadata_url",
    ]:
        if not isinstance(auth.get(key), str) or not auth[key].strip():
            raise ValueError("Configure the default OIDC connection in Streamlit's secrets file.")
    if len(auth["cookie_secret"]) < 32:
        raise ValueError("Use a randomly generated cookie secret of at least 32 characters.")
    for key in ["redirect_uri", "server_metadata_url"]:
        parsed = urlsplit(auth[key])
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("Server sign-in requires HTTPS callback and identity-provider URLs.")


def require_session() -> None:
    """Run before project initialization, and independently guard every callback's IO."""
    try:
        enabled = server_mode()
        if not enabled:
            if st.get_option("server.address") not in {"127.0.0.1", "localhost", "::1"}:
                raise ValueError(
                    "Local mode is restricted to loopback. Configure server mode for shared access."
                )
            st.sidebar.caption("Local mode · sign-in is off")
            return
        validate_auth_configuration()
        access = registry()
    except (ValueError, OSError, KeyError) as exc:
        st.error(f"Server setup is incomplete: {exc}")
        st.stop()
    if not st.user.is_logged_in:
        st.session_state.clear()
        st.title("Reliability Workstation")
        st.write("Sign in with your organization account to open your projects.")
        if st.button("Sign in"):
            st.login()
        st.stop()
    try:
        actor = current_actor()
        approved = access.register(actor)
    except AccessDenied as exc:
        st.session_state.clear()
        st.error(str(exc))
        if st.button("Sign out and try again"):
            st.logout()
        st.stop()
    if st.session_state.get("server_identity") != actor.key:
        st.session_state.clear()
        st.session_state.server_identity = actor.key
    st.sidebar.caption(f"Signed in as {actor.name}")
    if st.sidebar.button("Sign out"):
        st.session_state.clear()
        st.logout()
    if not approved:
        st.session_state.clear()
        st.info("Your account is awaiting administrator approval. No projects are available yet.")
        st.code(actor.key, language=None)
        st.stop()
    if "project_path" in st.session_state:
        try:
            access.authorize(actor, Path(st.session_state.project_path))
        except AccessDenied:
            st.session_state.clear()
            st.session_state.server_identity = actor.key
            st.warning("Access to the previous project changed. Choose another available project.")


def render_access_settings() -> None:
    if not server_mode():
        return
    access, actor = registry(), current_actor()
    path = Path(st.session_state.project_path)
    try:
        members = access.members(actor, path)
    except AccessDenied:
        return
    users = access.users(actor)
    labels = {key: f"{name} ({email or key[:12]})" for key, name, email, _ in users}
    with st.expander("Project access"):
        st.caption(
            "Editors can read, edit and export this project. Owners also manage access. Server administrators can access all projects."
        )
        for key, role in members:
            st.write(f"{labels.get(key, key)} · {role.title()}")
        with st.form("project_access_form"):
            selected = st.selectbox(
                "Approved account",
                [key for key, _, _, active in users if active],
                format_func=lambda key: labels[key],
            )
            role = st.selectbox("Access", ["Editor", "Owner", "Remove access"])
            if st.form_submit_button("Update access") and selected:
                try:
                    access.set_member(
                        actor, path, selected, None if role == "Remove access" else role.lower()
                    )
                    st.rerun()
                except (ValueError, AccessDenied) as exc:
                    st.error(str(exc))
    if actor.admin:
        with st.expander("Server administration"):
            st.caption(
                "Approve accounts only after verifying their identity. Email is a label; access uses the identity provider's issuer and subject."
            )
            with st.form("account_access_form"):
                target = st.selectbox(
                    "Account",
                    [key for key, _, _, _ in users if key != actor.key],
                    format_func=lambda key: labels[key],
                )
                active = st.checkbox("Account enabled", value=True)
                if st.form_submit_button("Save account access") and target:
                    access.approve(actor, target, active)
                    st.rerun()
            with access.transaction() as db:
                registered = {row[0] for row in db.execute("SELECT project FROM projects")}
            legacy = [
                p.parent
                for p in access.root.glob("*/project.sqlite3")
                if p.parent.name not in registered
                and not p.is_symlink()
                and not p.parent.is_symlink()
            ]
            if legacy:
                with st.form("adopt_project_form"):
                    selected_path = st.selectbox(
                        "Unassigned existing project", legacy, format_func=lambda p: p.name
                    )
                    if st.form_submit_button("Assign project to me"):
                        access.claim(actor, selected_path)
                        st.rerun()
