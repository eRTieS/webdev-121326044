from datetime import date, datetime
from typing import Any, Literal
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from src.routes.auth import get_current_user
from src.services.errors import (
    BlockedUserError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ServiceError,
)
from src.services.events import EventsService
from src.services.factories import get_events_service

router = APIRouter(prefix="/api/events", tags=["events"])

ERROR_STATUS = {
    BlockedUserError: status.HTTP_403_FORBIDDEN,
    ForbiddenError: status.HTTP_403_FORBIDDEN,
    NotFoundError: status.HTTP_404_NOT_FOUND,
    ConflictError: status.HTTP_409_CONFLICT,
}


class UpcomingEventResponse(BaseModel):
    id: int
    title: str
    description: str | None = None
    room_name: str
    start_time: datetime | str
    duration_minutes: int
    seats: int
    free_seats: int
    signed_up: bool
    saved: bool


class SearchResponse(BaseModel):
    events: list[UpcomingEventResponse]
    filters: dict[str, Any]
    room_names: list[str]
    is_fallback: bool
    message: str | None = None


@router.get("/upcoming", response_model=list[UpcomingEventResponse])
def get_upcoming_events(
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    room: str | None = Query(default=None),
    time_of_day: Literal["morning", "afternoon", "evening"] | None = Query(default=None),
    needs_equipment: bool = Query(default=False),
    keywords: list[str] = Query(default=[]),
    current_user: dict[str, Any] = Depends(get_current_user),
    events_service: EventsService = Depends(get_events_service),
):
    try:
        events = events_service.get_upcoming_events(
            current_user,
            date_from=date_from,
            date_to=date_to,
            room=room,
            needs_equipment=needs_equipment,
            time_of_day=time_of_day,
            keywords=keywords if keywords else None,
        )
    except ServiceError as e:
        raise HTTPException(status_code=ERROR_STATUS[type(e)], detail=str(e))
    return [
        UpcomingEventResponse(
            id=e["id"],
            title=e["title"],
            description=e.get("description"),
            room_name=e["room_name"],
            start_time=e["start_time"],
            duration_minutes=e["duration_minutes"],
            seats=e["seats"],
            free_seats=e["free_seats"],
            signed_up=bool(e.get("signed_up", False)),
            saved=bool(e.get("saved", False)),
        )
        for e in events
    ]


@router.get("/search", response_model=SearchResponse)
def search_events(
    q: str = Query(default=""),
    current_user: dict[str, Any] = Depends(get_current_user),
    events_service: EventsService = Depends(get_events_service),
):
    q_clean = q.strip()
    if not q_clean or len(q_clean) > 200:
        raise HTTPException(
            status_code=422,
            detail="Search query must be between 1 and 200 characters",
        )
    try:
        result = events_service.search_events(current_user, q_clean)
    except ServiceError as e:
        raise HTTPException(status_code=ERROR_STATUS[type(e)], detail=str(e))

    return SearchResponse(
        events=[
            UpcomingEventResponse(
                id=e["id"],
                title=e["title"],
                description=e.get("description"),
                room_name=e["room_name"],
                start_time=e["start_time"],
                duration_minutes=e["duration_minutes"],
                seats=e["seats"],
                free_seats=e["free_seats"],
                signed_up=bool(e.get("signed_up", False)),
                saved=bool(e.get("saved", False)),
            )
            for e in result["events"]
        ],
        filters=result["filters"],
        room_names=result["room_names"],
        is_fallback=result["is_fallback"],
        message=result.get("message"),
    )


@router.post("/{event_id}/register", status_code=status.HTTP_201_CREATED)
def register_for_event(
    event_id: int,
    book_equipment: bool = False,
    current_user: dict[str, Any] = Depends(get_current_user),
    events_service: EventsService = Depends(get_events_service),
):
    try:
        registration = events_service.sign_up(
            current_user, event_id, book_equipment=book_equipment
        )
        return {"message": registration["message"], "registration": registration}
    except ServiceError as e:
        raise HTTPException(status_code=ERROR_STATUS[type(e)], detail=str(e))


@router.delete("/{event_id}/register")
def cancel_registration_for_event(
    event_id: int,
    current_user: dict[str, Any] = Depends(get_current_user),
    events_service: EventsService = Depends(get_events_service),
):
    try:
        return events_service.cancel_reservation(current_user, event_id)
    except ServiceError as e:
        raise HTTPException(status_code=ERROR_STATUS[type(e)], detail=str(e))


@router.post("/{event_id}/save")
def save_event(
    event_id: int,
    current_user: dict[str, Any] = Depends(get_current_user),
    events_service: EventsService = Depends(get_events_service),
):
    try:
        saved = events_service.save_event(current_user, event_id)
        return {"message": "Event saved", "saved_event": saved}
    except ServiceError as e:
        raise HTTPException(status_code=ERROR_STATUS[type(e)], detail=str(e))
