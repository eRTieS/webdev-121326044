from src.clients.google_oauth import GoogleOAuthClient
from src.clients.gemini import extract_search_filters
from src.data.db import ping
from src.data.events import EventsRepository
from src.data.rooms import RoomsRepository
from src.data.users import UsersRepository
from src.services.account_admin import AccountAdminService
from src.services.auth import AuthService
from src.services.event_management import EventManagementService
from src.services.events import EventsService
from src.services.google_signin import GoogleSignInService
from src.services.health import HealthService


def get_events_service() -> EventsService:
    return EventsService(EventsRepository(), model_client=extract_search_filters)


def get_event_management_service() -> EventManagementService:
    return EventManagementService(EventsRepository(), RoomsRepository())


def get_account_admin_service() -> AccountAdminService:
    return AccountAdminService(UsersRepository(), EventsRepository())


def get_auth_service() -> AuthService:
    return AuthService(UsersRepository())


def get_google_signin_service() -> GoogleSignInService:
    users = UsersRepository()
    return GoogleSignInService(users, AuthService(users), GoogleOAuthClient())


def get_health_service() -> HealthService:
    return HealthService(ping)
