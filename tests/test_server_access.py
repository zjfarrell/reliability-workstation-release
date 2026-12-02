import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from threading import Barrier

import pytest

from organization import empty_project
from projects import ProjectStore, SaveConflict
from server_access import (
    AccessDenied,
    AccessRegistry,
    AuthorizedProjectStore,
    IdentityPolicy,
    verified_identity,
)

ISSUER = "https://identity.example.test/company"


def identity(subject, *, email="engineer@example.test"):
    return verified_identity(
        {
            "iss": ISSUER,
            "sub": subject,
            "iat": time.time() - 5,
            "exp": time.time() + 3600,
            "name": subject,
            "email": email,
        },
        IdentityPolicy(ISSUER, frozenset({"admin"})),
    )


@pytest.fixture
def team(tmp_path):
    access = AccessRegistry(tmp_path / "server")
    admin, owner, editor, outsider = [
        identity(name) for name in ["admin", "owner", "editor", "outsider"]
    ]
    assert access.register(admin)
    for actor in [owner, editor, outsider]:
        assert not access.register(actor)
        access.approve(admin, actor.key, True)
    path = access.create(owner, empty_project("Private design"))
    access.set_member(owner, path, editor.key, "editor")
    return access, admin, owner, editor, outsider, path


@pytest.mark.parametrize(
    "claim,value",
    [
        ("iss", "https://other.example.test"),
        ("sub", ""),
        ("iat", float("nan")),
        ("exp", float("inf")),
        ("iat", True),
        ("exp", None),
        pytest.param("iat", time.time() + 3600, id="iat-future"),
        ("exp", 1),
    ],
)
def test_invalid_identity_claims_fail_closed(claim, value):
    claims = {"iss": ISSUER, "sub": "engineer", "iat": time.time() - 5, "exp": time.time() + 3600}
    claims[claim] = value
    with pytest.raises(AccessDenied):
        verified_identity(claims, IdentityPolicy(ISSUER, frozenset({"admin"})))


def test_session_age_is_limited_even_when_provider_token_lives_longer():
    with pytest.raises(AccessDenied, match="expired"):
        verified_identity(
            {
                "iss": ISSUER,
                "sub": "engineer",
                "iat": time.time() - 3700,
                "exp": time.time() + 86400,
            },
            IdentityPolicy(ISSUER, frozenset({"admin"})),
        )


def test_same_email_does_not_confer_access_and_unknown_accounts_wait(team):
    access, _, _, _, outsider, path = team
    assert access.list_projects(outsider)[0] == []
    with pytest.raises(AccessDenied):
        AuthorizedProjectStore(access, outsider, path).load()
    pending = identity("pending")
    assert not access.register(pending)
    with pytest.raises(AccessDenied):
        access.create(pending, empty_project("No approval"))


@pytest.mark.parametrize(
    "operation",
    ["read", "save", "history", "runs", "run", "reports", "report", "save_report", "export"],
)
def test_revocation_blocks_every_operation_on_an_already_open_store(team, operation):
    access, _, owner, editor, _, path = team
    store = AuthorizedProjectStore(access, editor, path)
    document, version, _ = store.load()
    access.set_member(owner, path, editor.key, None)
    actions = {
        "read": store.load,
        "save": lambda: store.save(document, version),
        "history": store.history,
        "runs": store.runs,
        "run": lambda: store.get_run("unknown"),
        "reports": store.reports,
        "report": lambda: store.get_report("unknown"),
        "save_report": lambda: store.save_report("Report", [], b"html", b"pdf"),
        "export": store.export,
    }
    with pytest.raises(AccessDenied):
        actions[operation]()


def test_disabled_and_expired_accounts_cannot_use_open_store(team):
    access, admin, _, editor, _, path = team
    store = AuthorizedProjectStore(access, editor, path)
    access.approve(admin, editor.key, False)
    with pytest.raises(AccessDenied):
        store.export()
    access.approve(admin, editor.key, True)
    store.actor = replace(editor, expires_at=0)
    with pytest.raises(AccessDenied, match="expired"):
        store.load()


def test_only_owner_can_grant_access_and_last_owner_cannot_be_removed(team):
    access, _, owner, editor, outsider, path = team
    with pytest.raises(AccessDenied):
        access.set_member(editor, path, outsider.key, "owner")
    with pytest.raises(ValueError, match="at least one owner"):
        access.set_member(owner, path, owner.key, None)
    access.set_member(owner, path, editor.key, "owner")
    access.set_member(owner, path, owner.key, None)
    with pytest.raises(AccessDenied):
        AuthorizedProjectStore(access, owner, path)


def test_path_traversal_and_symlinks_are_rejected(team, tmp_path):
    access, admin, _, _, _, _ = team
    outside = tmp_path / "elsewhere"
    ProjectStore(outside).save(empty_project("Outside"), 0)
    alias = access.root / "alias"
    alias.symlink_to(outside, target_is_directory=True)
    for path in [outside, alias, access.root / ".." / "elsewhere"]:
        with pytest.raises(AccessDenied):
            access.claim(admin, path)


def test_existing_projects_are_not_implicitly_exposed(team):
    access, admin, owner, _, _, _ = team
    legacy = access.root / "legacy"
    ProjectStore(legacy).save(empty_project("Legacy confidential"), 0)
    assert "Legacy confidential" not in [p["name"] for p in access.list_projects(admin)[0]]
    with pytest.raises(AccessDenied):
        access.claim(owner, legacy)
    access.claim(admin, legacy)
    with pytest.raises(ValueError, match="already assigned"):
        access.claim(admin, legacy)
    assert AuthorizedProjectStore(access, admin, legacy).load()[0]["name"] == "Legacy confidential"


def test_project_audit_is_committed_atomically_with_mutation(team):
    access, _, _, editor, _, path = team
    store = AuthorizedProjectStore(access, editor, path)
    document, version, _ = store.load()
    document["name"] = "Signed change"
    store.save(document, version)
    with ProjectStore(path).connection() as db:
        assert db.execute(
            "SELECT actor,action,detail FROM audit ORDER BY sequence DESC LIMIT 1"
        ).fetchone() == (editor.key, "project.saved", "2")
        db.execute(
            "CREATE TRIGGER fail_audit BEFORE INSERT ON audit BEGIN SELECT RAISE(ABORT, 'audit full'); END"
        )
    document["name"] = "Must roll back"
    with pytest.raises(sqlite3.IntegrityError, match="audit full"):
        store.save(document, version + 1)
    assert store.load()[0]["name"] == "Signed change"


def test_import_creates_new_access_boundary_and_rejects_executable_schema(team):
    access, _, owner, _, outsider, path = team
    archive = AuthorizedProjectStore(access, owner, path).export()
    imported = access.import_archive(outsider, archive)
    assert imported != path
    assert AuthorizedProjectStore(access, outsider, imported).load()[0]["name"] == "Private design"
    with pytest.raises(AccessDenied):
        AuthorizedProjectStore(access, outsider, path)
    with ProjectStore(path).connection() as db:
        db.execute("CREATE VIEW unexpected AS SELECT * FROM versions")
    with pytest.raises(ValueError, match="triggers or views"):
        access.import_archive(owner, ProjectStore(path).export())


def test_concurrent_authorized_writers_keep_compare_and_swap(team):
    access, _, owner, editor, _, path = team
    original, version, _ = AuthorizedProjectStore(access, owner, path).load()
    barrier = Barrier(2)

    def update(actor):
        doc = deepcopy(original)
        doc["name"] = actor.subject
        barrier.wait(timeout=10)
        try:
            AuthorizedProjectStore(access, actor, path).save(doc, version)
            return actor.key
        except SaveConflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(update, [owner, editor]))
    assert sum(value is not None for value in outcomes) == 1
    with ProjectStore(path).connection() as db:
        assert (
            db.execute("SELECT actor FROM audit ORDER BY sequence DESC LIMIT 1").fetchone()[0]
            in outcomes
        )


def test_server_configuration_rejects_ambiguous_modes(monkeypatch):
    from server_access import server_mode

    monkeypatch.setenv("RELIABILITY_MODE", "production-typo")
    with pytest.raises(ValueError):
        server_mode()


def test_missing_registered_database_is_not_silently_recreated(team):
    access, _, owner, _, _, path = team
    (path / "project.sqlite3").unlink()
    with pytest.raises(FileNotFoundError, match="missing"):
        AuthorizedProjectStore(access, owner, path).load()
    assert not (path / "project.sqlite3").exists()
    projects, errors = access.list_projects(owner)
    assert not projects and errors
    assert not (path / "project.sqlite3").exists()


def test_server_refuses_storage_readable_by_other_host_accounts(tmp_path):
    root = tmp_path / "public"
    root.mkdir(mode=0o755)
    root.chmod(0o755)
    with pytest.raises(ValueError, match="private"):
        AccessRegistry(root)
    assert not (root / "access.sqlite3").exists()
