from typing import Any

from fastapi import APIRouter, Depends

from src.routes.auth import get_current_user
from src.services.event_management import EventManagementService
from src.services.events import EventsService
from src.services.factories import get_event_management_service, get_events_service

router = APIRouter(prefix="/api/notifications", tags=["notifications"])
announcements_router = APIRouter(prefix="/api/announcements", tags=["announcements"])


@router.get("")
def get_notifications(
    current_user: dict[str, Any] = Depends(get_current_user),
    management: EventManagementService = Depends(get_event_management_service),
):
    return management.get_user_notifications(current_user)


@announcements_router.get("")
def get_announcements(
    current_user: dict[str, Any] = Depends(get_current_user),
    events_service: EventsService = Depends(get_events_service),
):
    return events_service.get_announcements(current_user)
