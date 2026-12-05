"""Creating, changing, publishing and cancelling events, and managing rooms.

Every rule is here: who may act, the room overlap check, what happens to registrations
and equipment bookings when seats or equipment go down, and who is told about it. The
data layer only offers a transaction, row locks and small queries.

Lock order, always: the event row first, then the rooms in ascending id (the rooms
repository sorts the ids it is given).
"""
from datetime import datetime
from typing import Any, Callable

from src.services.errors import (
    BlockedUserError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from src.services.events import format_sofia_time, utc_now

ROOM_BUSY = "This room is already booked at that time"
TITLE_MAX = 255
ROOM_NAME_MAX = 100
ROOM_NAME_TAKEN = "A room with this name already exists"
ROOM_HAS_EVENTS = "This room has events and cannot be deleted"


def cancel_locked_event(events_repo: Any, event: dict[str, Any]) -> None:
    """Cancel an event whose row the caller has locked: tell everyone registered once, release
    their seats and laptops, and free the room by the status. Used when an organizer or an admin
    cancels, and when an account is blocked or deleted."""
    event_id = event["id"]
    registered = [r["user_id"] for r in events_repo.list_registrations(event_id)]
    if registered:
        when = format_sofia_time(event["start_time"])
        events_repo.create_notifications(
            registered, event_id, f"The event {event['title']} on {when} has been cancelled"
        )
    events_repo.delete_registrations_for_event(event_id)
    events_repo.delete_equipment_bookings_for_event(event_id)
    events_repo.update_event(event_id, {"status": "cancelled"})


class EventManagementService:
    def __init__(
        self, events_repo: Any, rooms_repo: Any, now: Callable[[], datetime] = utc_now
    ):
        self.events_repo = events_repo
        self.rooms_repo = rooms_repo
        self.now = now

    # ---- reading ----

    def get_organizer_events(self, user: dict[str, Any]) -> list[dict[str, Any]]:
        self._require_event_manager(user)
        return self.events_repo.get_organizer_events(user["id"])

    def get_user_notifications(self, user: dict[str, Any]) -> list[dict[str, Any]]:
        """The user's notifications, newest first. Loading them first sends the "Reservation is
        open" message for saved events whose reservation has opened since, once."""
        with self.events_repo.transaction():
            self._announce_opened_reservations(user)
            return self.events_repo.get_user_notifications(user["id"])

    def _announce_opened_reservations(self, user: dict[str, Any]) -> None:
        now = self.now()
        sent = []
        for row in self.events_repo.lock_saved_events_not_announced(user["id"]):
            opens = row["reservation_open"]
            if row["status"] != "published" or row["start_time"] <= now:
                continue
            if opens is None or opens > now:
                continue
            when = format_sofia_time(row["start_time"])
            self.events_repo.create_notifications(
                [user["id"]], row["event_id"], f"Reservation is open for {row['title']} on {when}"
            )
            sent.append(row["saved_id"])
        self.events_repo.mark_open_notified(sent)

    def list_all_events(self, user: dict[str, Any]) -> list[dict[str, Any]]:
        self._refuse_blocked(user)
        if user.get("role") != "admin":
            raise ForbiddenError("Only an admin can see every event")
        return self.events_repo.list_all_events()

    def delete_event(self, user: dict[str, Any], event_id: int) -> dict[str, str]:
        """Delete an event for good (admin only). Everyone registered is told first; the message
        carries the title and the time, because the event will be gone."""
        self._refuse_blocked(user)
        if user.get("role") != "admin":
            raise ForbiddenError("Only an admin can delete an event")
        with self.events_repo.transaction():
            event = self.events_repo.lock_event_for_update(event_id)
            if event is None:
                raise NotFoundError("Event not found")
            registered = [r["user_id"] for r in self.events_repo.list_registrations(event_id)]
            when = format_sofia_time(event["start_time"])
            self._notify(registered, event_id, f"The event {event['title']} on {when} has been deleted")
            self.events_repo.delete_event(event_id)
        return {"message": "Event deleted"}

    # ---- rooms ----

    def list_rooms(self, user: dict[str, Any]) -> list[dict[str, Any]]:
        self._refuse_blocked(user)
        if user.get("role") != "admin":
            raise ForbiddenError("Only an admin can see the room defaults")
        return self.rooms_repo.list_rooms()

    def create_room(self, user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
        self._require_room_admin(user, "Only an admin can create a room")
        name = self._room_name(data.get("name"))
        seats = self._count(data.get("default_seats"), "Seats")
        equipment = self._count(data.get("default_equipment"), "Equipment")
        with self.events_repo.transaction():
            self._refuse_taken_name(name)
            room = self.rooms_repo.create_room(name, seats, equipment)
            if room is None:  # somebody else created it between the check and the insert
                raise ConflictError(ROOM_NAME_TAKEN)
        return room

    def update_room_defaults(
        self, user: dict[str, Any], room_id: int, data: dict[str, Any]
    ) -> dict[str, Any]:
        """Edit a room: its default numbers and, if sent, its name. Existing events keep their numbers."""
        self._require_room_admin(user, "Only an admin can change a room's defaults")
        seats = self._count(data.get("default_seats"), "Seats")
        equipment = self._count(data.get("default_equipment"), "Equipment")
        name = self._room_name(data["name"]) if "name" in data else None
        with self.events_repo.transaction():
            self.rooms_repo.lock_rooms_for_update([room_id])
            if name is not None:
                self._refuse_taken_name(name, own_id=room_id)
            room = self.rooms_repo.update_room_defaults(room_id, seats, equipment, name)
            if room == "name_taken":
                raise ConflictError(ROOM_NAME_TAKEN)
        if room is None:
            raise NotFoundError("Room not found")
        return room

    def delete_room(self, user: dict[str, Any], room_id: int) -> dict[str, str]:
        """Only a room no event points to can go, past and cancelled events included."""
        self._require_room_admin(user, "Only an admin can delete a room")
        with self.events_repo.transaction():
            self.rooms_repo.lock_rooms_for_update([room_id])
            if self.rooms_repo.get_room(room_id) is None:
                raise NotFoundError("Room not found")
            if self.rooms_repo.room_has_events(room_id):
                raise ConflictError(ROOM_HAS_EVENTS)
            self.rooms_repo.delete_room(room_id)
        return {"message": "Room deleted"}

    # ---- creating ----

    def create_event(self, user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
        self._require_event_manager(user)
        title = self._title(data.get("title"))
        start = self._aware(data.get("start_time"), "Start time")
        duration = self._duration(data.get("duration_minutes"))
        opens = self._optional_time(data.get("reservation_open"), "Reservation opening")
        closes = self._optional_time(data.get("reservation_close"), "Reservation closing")
        self._window(opens, closes, start)
        room = self.rooms_repo.get_room(data.get("room_id"))
        if room is None:
            raise NotFoundError("Room not found")
        # Seats and equipment are the room's defaults unless the organizer says otherwise;
        # the room itself is never changed.
        seats = self._count(data.get("seats", room["default_seats"]), "Seats")
        equipment = self._count(data.get("equipment_count", room["default_equipment"]), "Equipment")

        with self.events_repo.transaction():
            self.rooms_repo.lock_rooms_for_update([room["id"]])
            self._refuse_deleted_room(room["id"])
            if self.events_repo.check_room_overlap(room["id"], start, duration):
                raise ConflictError(ROOM_BUSY)
            created = self.events_repo.insert_event(
                user["id"], room["id"], title, data.get("description"), start,
                duration, seats, equipment, opens, closes, "draft",
            )
            return self.events_repo.get_event_with_details(created["id"])

    # ---- publishing and cancelling ----

    def publish_event(self, user: dict[str, Any], event_id: int) -> dict[str, Any]:
        self._require_event_manager(user)
        with self.events_repo.transaction():
            event = self._lock_own_event(user, event_id)
            if event["status"] == "cancelled":
                raise ConflictError("A cancelled event can't be published")
            if event["status"] == "published":
                raise ConflictError("This event is already published")
            self.events_repo.update_event(event_id, {"status": "published", "published_at": self.now()})
            return self.events_repo.get_event_with_details(event_id)

    def cancel_event(self, user: dict[str, Any], event_id: int) -> dict[str, Any]:
        self._require_event_manager(user)
        with self.events_repo.transaction():
            event = self._lock_own_event(user, event_id)
            if event["status"] == "cancelled":
                raise ConflictError("This event is already cancelled")
            # The room is freed by the status; the seats and laptops by deleting the rows.
            cancel_locked_event(self.events_repo, event)
            return self.events_repo.get_event_with_details(event_id)

    # ---- editing ----

    def update_event(
        self, user: dict[str, Any], event_id: int, data: dict[str, Any]
    ) -> dict[str, Any]:
        """Change the fields in `data` (only those the caller sent).

        Notifications, one per affected user at most:
        - a user whose seat is removed is told so;
        - a user who keeps the seat but loses the laptop is told about the laptop only,
          even if the time or room changed in the same edit;
        - every other registered user is told about a room change (the message also gives
          the new time), else a time change, else a change of title, description or length.
        Changes to seats, equipment or the reservation window alone tell nobody extra.
        """
        self._require_event_manager(user)
        with self.events_repo.transaction():
            event = self._lock_own_event(user, event_id)
            if event["status"] == "cancelled":
                raise ConflictError("A cancelled event can't be changed")

            title = self._title(data["title"]) if "title" in data else event["title"]
            description = data["description"] if "description" in data else event["description"]
            start = self._aware(data["start_time"], "Start time") if "start_time" in data else event["start_time"]
            duration = self._duration(data["duration_minutes"]) if "duration_minutes" in data else event["duration_minutes"]
            opens = self._optional_time(data["reservation_open"], "Reservation opening") if "reservation_open" in data else event["reservation_open"]
            closes = self._optional_time(data["reservation_close"], "Reservation closing") if "reservation_close" in data else event["reservation_close"]
            self._window(opens, closes, start)

            room_id = event["room_id"]
            seats, equipment = event["seats"], event["equipment_count"]
            new_room = None
            if "room_id" in data and data["room_id"] != event["room_id"]:
                new_room = self.rooms_repo.get_room(data["room_id"])
                if new_room is None:
                    raise NotFoundError("Room not found")
                room_id = new_room["id"]
                # A new room brings its defaults; numbers sent in the same request win.
                seats, equipment = new_room["default_seats"], new_room["default_equipment"]
            if "seats" in data:
                seats = self._count(data["seats"], "Seats")
            if "equipment_count" in data:
                equipment = self._count(data["equipment_count"], "Equipment")

            schedule_changed = (room_id, start, duration) != (
                event["room_id"], event["start_time"], event["duration_minutes"],
            )
            if schedule_changed:
                self.rooms_repo.lock_rooms_for_update([event["room_id"], room_id])
                self._refuse_deleted_room(room_id)
                if self.events_repo.check_room_overlap(room_id, start, duration, exclude_event_id=event_id):
                    raise ConflictError(ROOM_BUSY)

            wanted = {
                "title": title, "description": description, "room_id": room_id,
                "start_time": start, "duration_minutes": duration, "seats": seats,
                "equipment_count": equipment, "reservation_open": opens,
                "reservation_close": closes,
            }
            changes = {k: v for k, v in wanted.items() if v != event[k]}
            if not changes:
                return self.events_repo.get_event_with_details(event_id)

            seat_losers, laptop_losers, laptop_ids = self._trim_capacity(event_id, seats, equipment)
            self.events_repo.update_event(event_id, changes)

            when = format_sofia_time(start)
            self._notify(
                seat_losers, event_id,
                f"Your reservation for {title} on {when} was removed because capacity was reduced",
            )
            self._notify(
                laptop_losers, event_id,
                f"Your equipment booking for {title} on {when} was removed because equipment count was reduced",
            )
            told = set(seat_losers) | set(laptop_losers)
            others = [
                r["user_id"] for r in self.events_repo.list_registrations(event_id)
                if r["user_id"] not in told
            ]
            if new_room is not None:
                note = f"The room for {title} on {when} has been changed to {new_room['name']}"
            elif "start_time" in changes:
                note = f"The start time for {title} has been changed to {when}"
            elif {"title", "description", "duration_minutes"} & set(changes):
                note = f"The event {title} on {when} has been updated"
            else:
                note = None
            if note is not None:
                self._notify(others, event_id, note)
            return self.events_repo.get_event_with_details(event_id)

    def _trim_capacity(
        self, event_id: int, seats: int, equipment: int
    ) -> tuple[list[int], list[int], list[int]]:
        """Remove the latest registrations (with their laptops) beyond `seats`, then the
        latest laptop bookings beyond `equipment`. Returns the users who lost a seat, the
        users who lost only a laptop, and the laptop booking ids removed."""
        registrations = self.events_repo.list_registrations(event_id)  # newest first
        bookings = self.events_repo.list_equipment_bookings(event_id)  # newest first
        excess = max(len(registrations) - seats, 0)
        seat_losers = [r["user_id"] for r in registrations[:excess]]
        kept_bookings = [b for b in bookings if b["user_id"] not in seat_losers]
        extra = max(len(kept_bookings) - equipment, 0)
        laptop_only = kept_bookings[:extra]
        booking_ids = [b["id"] for b in bookings if b["user_id"] in seat_losers]
        booking_ids += [b["id"] for b in laptop_only]
        self.events_repo.delete_registrations_by_ids([r["id"] for r in registrations[:excess]])
        self.events_repo.delete_equipment_bookings_by_ids(booking_ids)
        return seat_losers, [b["user_id"] for b in laptop_only], booking_ids

    # ---- checks ----

    def _refuse_blocked(self, user: dict[str, Any]) -> None:
        if user.get("is_blocked"):
            raise BlockedUserError("Your account is blocked")

    def _require_room_admin(self, user: dict[str, Any], message: str) -> None:
        self._refuse_blocked(user)
        if user.get("role") != "admin":
            raise ForbiddenError(message)

    def _room_name(self, value: Any) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValidationError("Room name is required")
        if len(value.strip()) > ROOM_NAME_MAX:
            raise ValidationError(f"Room name can be {ROOM_NAME_MAX} characters at most")
        return value.strip()

    def _refuse_taken_name(self, name: str, own_id: int | None = None) -> None:
        """Names differ by more than capitals, so people and the search can tell rooms apart."""
        for room in self.rooms_repo.list_rooms():
            if room["id"] != own_id and room["name"].casefold() == name.casefold():
                raise ConflictError(ROOM_NAME_TAKEN)

    def _refuse_deleted_room(self, room_id: int) -> None:
        """Called under the room lock: an admin may have deleted the room since it was read."""
        if self.rooms_repo.get_room(room_id) is None:
            raise NotFoundError("Room not found")

    def _require_event_manager(self, user: dict[str, Any]) -> None:
        self._refuse_blocked(user)
        if user.get("role") not in ("organizer", "admin"):
            raise ForbiddenError("Only organizers and admins can manage events")

    def _lock_own_event(self, user: dict[str, Any], event_id: int) -> dict[str, Any]:
        event = self.events_repo.lock_event_for_update(event_id)
        if event is None:
            raise NotFoundError("Event not found")
        if user.get("role") != "admin" and event["organizer_id"] != user["id"]:
            raise ForbiddenError("You can only change your own events")
        return event

    def _notify(self, user_ids: list[int], event_id: int, message: str) -> None:
        if user_ids:
            self.events_repo.create_notifications(user_ids, event_id, message)

    def _title(self, value: Any) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValidationError("Title is required")
        if len(value.strip()) > TITLE_MAX:
            raise ValidationError(f"Title can be {TITLE_MAX} characters at most")
        return value.strip()

    def _count(self, value: Any, label: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValidationError(f"{label} must be zero or more")
        return value

    def _duration(self, value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValidationError("Duration must be greater than zero")
        return value

    def _aware(self, value: Any, label: str) -> datetime:
        if not isinstance(value, datetime) or value.tzinfo is None:
            raise ValidationError(f"{label} must be a date and time with a time zone")
        return value

    def _optional_time(self, value: Any, label: str) -> datetime | None:
        return None if value is None else self._aware(value, label)

    def _window(self, opens: datetime | None, closes: datetime | None, start: datetime) -> None:
        if opens is not None and closes is not None and opens > closes:
            raise ValidationError("Reservation must open before it closes")
        if opens is not None and opens > start:
            raise ValidationError("Reservation must open before the event starts")
        if closes is not None and closes > start:
            raise ValidationError("Reservation must close before the event starts")
