from src.services.auth import AuthService
from src.services.events import EventsService
from src.services.factories import get_auth_service, get_events_service


def test_factories():
    events_svc = get_events_service()
    assert isinstance(events_svc, EventsService)
    assert callable(events_svc.model_client)

    auth_svc = get_auth_service()
    assert isinstance(auth_svc, AuthService)
