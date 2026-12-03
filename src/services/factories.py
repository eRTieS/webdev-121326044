from src.data.events import EventsRepository
from src.data.users import UsersRepository
from src.services.auth import AuthService
from src.services.events import EventsService


def get_events_service() -> EventsService:
    return EventsService(EventsRepository())


def get_auth_service() -> AuthService:
    return AuthService(UsersRepository())
