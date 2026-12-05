import os

import pytest
from fastapi.testclient import TestClient

from src import env_files
from src.main import app
from src.services.auth import AuthService
from src.services.account_admin import AccountAdminService
from src.services.event_management import EventManagementService
from src.services.events import EventsService
from src.services.factories import (
    get_account_admin_service,
    get_auth_service,
    get_event_management_service,
    get_events_service,
)


def test_factories():
    events_svc = get_events_service()
    assert isinstance(events_svc, EventsService)
    assert callable(events_svc.model_client)

    auth_svc = get_auth_service()
    assert isinstance(auth_svc, AuthService)

    management_svc = get_event_management_service()
    assert isinstance(management_svc, EventManagementService)

    assert isinstance(get_account_admin_service(), AccountAdminService)


def test_google_signin_factory_builds_the_service(monkeypatch):
    from src.services.factories import get_google_signin_service
    from src.services.google_signin import GoogleSignInService

    monkeypatch.setenv("SESSION_SECRET", "test-secret")
    service = get_google_signin_service()
    assert isinstance(service, GoogleSignInService)
    assert service.auth_service.users_repo is service.users_repo


@pytest.mark.parametrize("name", ["DATABASE_URL", "SESSION_SECRET"])
def test_app_does_not_start_without_a_required_variable(monkeypatch, name):
    monkeypatch.setenv("DATABASE_URL", "postgresql:///unused")
    monkeypatch.setenv(name, "")
    with pytest.raises(RuntimeError, match=name):
        with TestClient(app):
            pass


def test_app_does_not_start_with_a_blank_required_variable(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "   ")
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        with TestClient(app):
            pass


def test_app_starts_with_only_the_required_variables(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql:///unused")
    for name in ("GEMINI_API_KEY", "MODEL_NAME", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "PUBLIC_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    with TestClient(app) as client:
        assert client.get("/").status_code == 200


@pytest.mark.parametrize("has_local, expected_direct", [(True, ""), (False, "postgresql://remote/direct")])
def test_env_local_overrides_env_for_both_database_urls(monkeypatch, tmp_path, has_local, expected_direct):
    for name in ("DATABASE_URL", "DATABASE_URL_UNPOOLED"):
        # setenv first, so monkeypatch also removes what the loader adds
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    monkeypatch.setattr(env_files, "REPO_ROOT", tmp_path)
    (tmp_path / ".env").write_text(
        "DATABASE_URL=postgresql://remote/pooled\nDATABASE_URL_UNPOOLED=postgresql://remote/direct\n"
    )
    if has_local:
        (tmp_path / ".env.local").write_text("DATABASE_URL=postgresql:///local\n")
    env_files.load_env_files()
    assert os.environ["DATABASE_URL"] == ("postgresql:///local" if has_local else "postgresql://remote/pooled")
    assert os.environ["DATABASE_URL_UNPOOLED"] == expected_direct
