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
