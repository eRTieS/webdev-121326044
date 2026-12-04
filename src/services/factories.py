from src.clients.gemini import extract_search_filters
from src.data.events import EventsRepository
from src.data.users import UsersRepository
from src.services.auth import AuthService
from src.services.events import EventsService


def get_events_service() -> EventsService:
    return EventsService(EventsRepository(), model_client=extract_search_filters)


def get_auth_service() -> AuthService:
    return AuthService(UsersRepository())
