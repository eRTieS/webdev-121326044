from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel

from src.routes.auth import get_current_user
from src.routes.events import http_error, with_sofia_zone
from src.services.errors import ServiceError
from src.services.event_management import EventManagementService
from src.services.events import EventsService
from src.services.factories import get_event_management_service, get_events_service

router = APIRouter(prefix="/api/rooms", tags=["rooms"])


class CreateRoomRequest(BaseModel):
    name: str
    default_seats: int
    default_equipment: int = 0


class RoomDefaultsRequest(BaseModel):
    default_seats: int
    default_equipment: int
    name: str | None = None


@router.get("")
def list_rooms(
    current_user: dict[str, Any] = Depends(get_current_user),
    management: EventManagementService = Depends(get_event_management_service),
):
    try:
        return management.list_rooms(current_user)
    except ServiceError as e:
        raise http_error(e)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_room(
    body: CreateRoomRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    management: EventManagementService = Depends(get_event_management_service),
):
    try:
        return management.create_room(current_user, body.model_dump())
    except ServiceError as e:
        raise http_error(e)


@router.get("/free")
def get_free_rooms(
    start_time: datetime = Query(),
    duration_minutes: int = Query(),
    exclude_event_id: int | None = Query(default=None),
    current_user: dict[str, Any] = Depends(get_current_user),
    events_service: EventsService = Depends(get_events_service),
):
    start = with_sofia_zone({"start_time": start_time})["start_time"]
    try:
        return events_service.find_free_rooms(current_user, start, duration_minutes, exclude_event_id)
    except ServiceError as e:
        raise http_error(e)


@router.patch("/{room_id}")
def update_room_defaults(
    room_id: int,
    body: RoomDefaultsRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    management: EventManagementService = Depends(get_event_management_service),
):
    try:
        return management.update_room_defaults(current_user, room_id, body.model_dump(exclude_none=True))
    except ServiceError as e:
        raise http_error(e)


@router.delete("/{room_id}")
def delete_room(
    room_id: int,
    current_user: dict[str, Any] = Depends(get_current_user),
    management: EventManagementService = Depends(get_event_management_service),
):
    try:
        return management.delete_room(current_user, room_id)
    except ServiceError as e:
        raise http_error(e)
