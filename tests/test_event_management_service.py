"""Rules for creating and changing events (AC-19 to AC-28), tested with in-memory fakes."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from src.services.errors import (
    BlockedUserError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from src.services.event_management import EventManagementService

START = datetime(2027, 3, 1, 10, 0, tzinfo=timezone.utc)  # 12:00 in Sofia
WHEN = "1 Mar 2027 at 12:00"
BUSY = "This room is already booked at that time"

ADMIN = {"id": 1, "role": "admin", "is_blocked": False}
ORGANIZER = {"id": 3, "role": "organizer", "is_blocked": False}
OTHER_ORGANIZER = {"id": 4, "role": "organizer", "is_blocked": False}
STUDENT = {"id": 5, "role": "user", "is_blocked": False}
BLOCKED_ORGANIZER = {"id": 6, "role": "organizer", "is_blocked": True}


class FakeRepo:
    """Events, registrations, equipment bookings and notifications, kept in lists."""

    def __init__(self):
        self.in_transaction = False
        self.transactions = 0
        self.events = {}
        self.registrations = []  # oldest first: the newest is the last
        self.bookings = []
        self.notifications = []  # (user_ids, event_id, message)
        self.saved = []  # {"id", "user_id", "event_id", "open_notified"}
        self.deleted_events = []
        self.next_id = 100

    @contextmanager
    def transaction(self):
        self.in_transaction = True
        self.transactions += 1
        try:
            yield
        finally:
            self.in_transaction = False

    def add_event(self, event_id=1, organizer_id=3, room_id=1, start=START, duration=60,
                  seats=10, equipment=5, status="published", title="Lab"):
        self.events[event_id] = {
            "id": event_id, "organizer_id": organizer_id, "room_id": room_id, "title": title,
            "description": None, "start_time": start, "duration_minutes": duration,
            "seats": seats, "equipment_count": equipment, "status": status,
            "reservation_open": None, "reservation_close": None,
        }

    def register(self, event_id, user_id, laptop=False):
        self.next_id += 1
        self.registrations.append({"id": self.next_id, "event_id": event_id, "user_id": user_id})
        if laptop:
            self.next_id += 1
            self.bookings.append({"id": self.next_id, "event_id": event_id, "user_id": user_id})

    def users_with_seat(self, event_id):
        return [r["user_id"] for r in self.registrations if r["event_id"] == event_id]

    def users_with_laptop(self, event_id):
        return [b["user_id"] for b in self.bookings if b["event_id"] == event_id]

    def told(self):
        return {(tuple(users), message) for users, _, message in self.notifications}

    # ---- the data-layer calls the service makes ----

    def lock_event_for_update(self, event_id):
        assert self.in_transaction, "locking needs a transaction"
        event = self.events.get(event_id)
        return dict(event) if event else None

    def check_room_overlap(self, room_id, start_time, duration_minutes, exclude_event_id=None):
        end = start_time + timedelta(minutes=duration_minutes)
        for e in self.events.values():
            if e["room_id"] != room_id or e["status"] not in ("draft", "published"):
                continue
            if e["id"] == exclude_event_id:
                continue
            e_end = e["start_time"] + timedelta(minutes=e["duration_minutes"])
            if e["start_time"] < end and e_end > start_time:
                return True
        return False

    def insert_event(self, organizer_id, room_id, title, description, start_time,
                     duration_minutes, seats, equipment_count, reservation_open,
                     reservation_close, status):
        assert self.in_transaction
        self.next_id += 1
        self.events[self.next_id] = {
            "id": self.next_id, "organizer_id": organizer_id, "room_id": room_id,
            "title": title, "description": description, "start_time": start_time,
            "duration_minutes": duration_minutes, "seats": seats,
            "equipment_count": equipment_count, "status": status,
            "reservation_open": reservation_open, "reservation_close": reservation_close,
        }
        return dict(self.events[self.next_id])

    def update_event(self, event_id, fields):
        assert self.in_transaction
        self.events[event_id].update(fields)
        return dict(self.events[event_id])

    def get_event_with_details(self, event_id):
        return dict(self.events[event_id])

    def list_registrations(self, event_id):
        return [r for r in reversed(self.registrations) if r["event_id"] == event_id]

    def list_equipment_bookings(self, event_id):
        return [b for b in reversed(self.bookings) if b["event_id"] == event_id]

    def delete_registrations_by_ids(self, ids):
        self.registrations = [r for r in self.registrations if r["id"] not in ids]

    def delete_equipment_bookings_by_ids(self, ids):
        self.bookings = [b for b in self.bookings if b["id"] not in ids]

    def delete_registrations_for_event(self, event_id):
        self.registrations = [r for r in self.registrations if r["event_id"] != event_id]

    def delete_equipment_bookings_for_event(self, event_id):
        self.bookings = [b for b in self.bookings if b["event_id"] != event_id]

    def create_notifications(self, user_ids, event_id, message):
        assert self.in_transaction
        self.notifications.append((list(user_ids), event_id, message))

    def lock_saved_events_not_announced(self, user_id):
        assert self.in_transaction
        return [
            {"saved_id": s["id"], "event_id": s["event_id"], "title": self.events[s["event_id"]]["title"],
             "start_time": self.events[s["event_id"]]["start_time"],
             "status": self.events[s["event_id"]]["status"],
             "reservation_open": self.events[s["event_id"]]["reservation_open"]}
            for s in self.saved if s["user_id"] == user_id and not s["open_notified"]
        ]

    def mark_open_notified(self, saved_ids):
        for s in self.saved:
            if s["id"] in saved_ids:
                s["open_notified"] = True

    def delete_event(self, event_id):
        assert self.in_transaction
        self.deleted_events.append(event_id)
        del self.events[event_id]
        return True

    def get_announcements(self, now):
        shown = [e for e in self.events.values() if e["status"] == "published" and e["start_time"] > now]
        return sorted(shown, key=lambda e: (e.get("published_at") or START, e["id"]), reverse=True)

    def list_all_events(self):
        return [dict(e) for e in self.events.values()]

    def get_organizer_events(self, organizer_id):
        return [dict(e) for e in self.events.values() if e["organizer_id"] == organizer_id]

    def get_user_notifications(self, user_id):
        return [m for users, _, m in self.notifications if user_id in users]


class FakeRooms:
    def __init__(self, repo):
        self.repo = repo
        self.rooms = {
            1: {"id": 1, "name": "Room 101", "default_seats": 20, "default_equipment": 10},
            2: {"id": 2, "name": "Lab 202", "default_seats": 12, "default_equipment": 3},
        }
        self.locked = []

    def lock_rooms_for_update(self, room_ids):
        assert self.repo.in_transaction, "locking needs a transaction"
        self.locked.append(sorted(room_ids))

    def list_rooms(self):
        return [dict(r) for r in self.rooms.values()]

    def get_room(self, room_id):
        room = self.rooms.get(room_id)
        return dict(room) if room else None

    def create_room(self, name, seats, equipment):
        assert self.repo.in_transaction, "creating needs a transaction"
        if any(r["name"] == name for r in self.rooms.values()):
            return None
        room_id = max(self.rooms, default=0) + 1
        self.rooms[room_id] = {"id": room_id, "name": name, "default_seats": seats, "default_equipment": equipment}
        return dict(self.rooms[room_id])

    def update_room_defaults(self, room_id, seats, equipment, name=None):
        room = self.rooms.get(room_id)
        if room is None:
            return None
        if name is not None and any(r["name"] == name and r["id"] != room_id for r in self.rooms.values()):
            return "name_taken"
        room.update(default_seats=seats, default_equipment=equipment)
        if name is not None:
            room["name"] = name
        return dict(room)

    def room_has_events(self, room_id):
        return any(e["room_id"] == room_id for e in self.repo.events.values())

    def delete_room(self, room_id):
        assert [room_id] in self.locked, "deleting needs the room lock"
        del self.rooms[room_id]


@pytest.fixture
def repo():
    return FakeRepo()


@pytest.fixture
def rooms(repo):
    return FakeRooms(repo)


@pytest.fixture
def service(repo, rooms):
    return EventManagementService(repo, rooms)


def new_event_data(**overrides):
    data = {"title": "Python Lab", "description": "FastAPI", "room_id": 1,
            "start_time": START, "duration_minutes": 120}
    data.update(overrides)
    return data


# ---- AC-19 to AC-22: creating ----


def test_AC_19_creating_in_a_booked_slot_is_refused_and_nothing_is_stored(service, repo, rooms):
    """AC-19: creating in a booked slot is refused and nothing is stored."""
    repo.add_event(event_id=1, room_id=1, start=START + timedelta(hours=1), duration=120)  # 11:00-13:00
    before = dict(repo.events)

    with pytest.raises(ConflictError, match=BUSY):
        service.create_event(ORGANIZER, new_event_data(start_time=START))  # 10:00-12:00

    assert repo.events == before
    assert rooms.locked == [[1]]


def test_AC_22_event_numbers_override_room_defaults_and_the_room_keeps_its_own(service, repo, rooms):
    """AC-22: event numbers override room defaults and the room keeps its own."""
    event = service.create_event(ORGANIZER, new_event_data(seats=25, equipment_count=15))

    assert (event["seats"], event["equipment_count"]) == (25, 15)
    assert repo.events[event["id"]]["seats"] == 25
    assert (rooms.rooms[1]["default_seats"], rooms.rooms[1]["default_equipment"]) == (20, 10)


def test_a_new_event_without_numbers_gets_the_rooms_defaults(service):
    event = service.create_event(ORGANIZER, new_event_data())
    assert (event["seats"], event["equipment_count"]) == (20, 10)


def test_AC_27_a_new_event_is_a_draft_that_holds_the_room(service, repo):
    """AC-27: a new event is a draft that holds the room."""
    event = service.create_event(ORGANIZER, new_event_data(title="  Padded  "))

    assert event["status"] == "draft"
    assert event["title"] == "Padded"
    assert event["organizer_id"] == ORGANIZER["id"]
    assert [e["id"] for e in service.get_organizer_events(ORGANIZER)] == [event["id"]]
    assert service.get_organizer_events(OTHER_ORGANIZER) == []
    # Another organizer cannot take the room at that time
    with pytest.raises(ConflictError, match=BUSY):
        service.create_event(OTHER_ORGANIZER, new_event_data(title="Mine"))
    # A cancelled event frees the room again
    service.cancel_event(ORGANIZER, event["id"])
    assert service.create_event(OTHER_ORGANIZER, new_event_data(title="Mine"))["status"] == "draft"


def test_back_to_back_events_in_the_same_room_do_not_overlap(service):
    service.create_event(ORGANIZER, new_event_data(duration_minutes=60))
    later = service.create_event(ORGANIZER, new_event_data(start_time=START + timedelta(hours=1)))
    assert later["status"] == "draft"


def test_the_reservation_window_is_stored(service):
    opens, closes = START - timedelta(days=3), START - timedelta(hours=1)
    event = service.create_event(ORGANIZER, new_event_data(reservation_open=opens, reservation_close=closes))
    assert (event["reservation_open"], event["reservation_close"]) == (opens, closes)


@pytest.mark.parametrize("user", [STUDENT, {"id": 9}])
def test_users_cannot_manage_events(service, user):
    with pytest.raises(ForbiddenError):
        service.create_event(user, new_event_data())
    with pytest.raises(ForbiddenError):
        service.update_event(user, 1, {"title": "x"})
    with pytest.raises(ForbiddenError):
        service.publish_event(user, 1)
    with pytest.raises(ForbiddenError):
        service.cancel_event(user, 1)
    with pytest.raises(ForbiddenError):
        service.get_organizer_events(user)


def test_blocked_organizers_are_refused_on_every_write(service, repo):
    repo.add_event(organizer_id=BLOCKED_ORGANIZER["id"])
    for call in (
        lambda: service.create_event(BLOCKED_ORGANIZER, new_event_data()),
        lambda: service.update_event(BLOCKED_ORGANIZER, 1, {"title": "x"}),
        lambda: service.publish_event(BLOCKED_ORGANIZER, 1),
        lambda: service.cancel_event(BLOCKED_ORGANIZER, 1),
        lambda: service.update_room_defaults({**ADMIN, "is_blocked": True}, 1, {"default_seats": 1, "default_equipment": 1}),
    ):
        with pytest.raises(BlockedUserError):
            call()


@pytest.mark.parametrize("overrides, message", [
    ({"title": ""}, "Title is required"),
    ({"title": "   "}, "Title is required"),
    ({"title": None}, "Title is required"),
    ({"title": "x" * 256}, "at most"),
    ({"start_time": datetime(2027, 3, 1, 10, 0)}, "time zone"),
    ({"start_time": "2027-03-01"}, "time zone"),
    ({"duration_minutes": 0}, "Duration must be greater than zero"),
    ({"duration_minutes": -5}, "Duration must be greater than zero"),
    ({"duration_minutes": True}, "Duration must be greater than zero"),
    ({"duration_minutes": 1.5}, "Duration must be greater than zero"),
    ({"seats": -1}, "Seats must be zero or more"),
    ({"seats": "10"}, "Seats must be zero or more"),
    ({"equipment_count": -1}, "Equipment must be zero or more"),
    ({"reservation_open": datetime(2027, 2, 1)}, "time zone"),
    ({"reservation_close": datetime(2027, 2, 1)}, "time zone"),
    ({"reservation_open": START - timedelta(hours=1), "reservation_close": START - timedelta(hours=2)}, "open before it closes"),
    ({"reservation_open": START + timedelta(hours=1)}, "open before the event starts"),
    ({"reservation_close": START + timedelta(hours=1)}, "close before the event starts"),
])
def test_bad_input_is_a_validation_error_and_stores_nothing(service, repo, overrides, message):
    with pytest.raises(ValidationError, match=message):
        service.create_event(ORGANIZER, new_event_data(**overrides))
    assert repo.events == {}


def test_creating_in_an_unknown_room_is_not_found(service, repo):
    with pytest.raises(NotFoundError, match="Room not found"):
        service.create_event(ORGANIZER, new_event_data(room_id=99))
    assert repo.events == {}


# ---- AC-23: rooms ----


def test_AC_23_only_an_admin_changes_a_rooms_defaults(service, rooms):
    """AC-23: only an admin changes a rooms defaults."""
    numbers = {"default_seats": 30, "default_equipment": 15}
    for user in (ORGANIZER, STUDENT):
        with pytest.raises(ForbiddenError):
            service.update_room_defaults(user, 1, numbers)
    assert rooms.rooms[1]["default_seats"] == 20

    room = service.update_room_defaults(ADMIN, 1, numbers)
    assert (room["default_seats"], room["default_equipment"]) == (30, 15)
    assert rooms.rooms[1]["default_seats"] == 30


def test_room_defaults_are_validated_and_the_room_must_exist(service, rooms):
    with pytest.raises(ValidationError, match="Seats must be zero or more"):
        service.update_room_defaults(ADMIN, 1, {"default_seats": -1, "default_equipment": 1})
    with pytest.raises(ValidationError, match="Equipment must be zero or more"):
        service.update_room_defaults(ADMIN, 1, {"default_seats": 1})
    with pytest.raises(NotFoundError, match="Room not found"):
        service.update_room_defaults(ADMIN, 99, {"default_seats": 1, "default_equipment": 1})
    assert rooms.rooms[1]["default_seats"] == 20


def test_changing_room_defaults_does_not_touch_existing_events(service, repo):
    repo.add_event(seats=10)
    service.update_room_defaults(ADMIN, 1, {"default_seats": 5, "default_equipment": 0})
    assert repo.events[1]["seats"] == 10


# ---- AC-20, AC-21, AC-28: editing, overlaps and ownership ----


def test_AC_20_moving_to_a_booked_time_is_refused_and_the_time_stays(service, repo):
    """AC-20: moving to a booked time is refused and the time stays."""
    repo.add_event(event_id=1, room_id=1, start=START)
    repo.add_event(event_id=2, room_id=1, start=START + timedelta(hours=3))

    with pytest.raises(ConflictError, match=BUSY):
        service.update_event(ORGANIZER, 2, {"start_time": START + timedelta(minutes=30)})

    assert repo.events[2]["start_time"] == START + timedelta(hours=3)
    assert repo.notifications == []


def test_AC_21_moving_to_a_booked_room_is_refused_and_the_room_stays(service, repo, rooms):
    """AC-21: moving to a booked room is refused and the room stays."""
    repo.add_event(event_id=1, room_id=1, start=START)
    repo.add_event(event_id=2, room_id=2, start=START)

    with pytest.raises(ConflictError, match=BUSY):
        service.update_event(ORGANIZER, 2, {"room_id": 1})

    assert repo.events[2]["room_id"] == 2
    assert rooms.locked == [[1, 2]]  # both rooms, lowest id first


def test_an_event_can_move_within_its_own_slot_and_extend(service, repo):
    repo.add_event(event_id=1, start=START, duration=60)
    event = service.update_event(ORGANIZER, 1, {"duration_minutes": 120})
    assert event["duration_minutes"] == 120


def test_AC_28_an_organizer_cannot_change_or_cancel_another_organizers_event(service, repo):
    """AC-28: an organizer cannot change or cancel another organizers event."""
    repo.add_event(event_id=1, organizer_id=3)
    new_time = START + timedelta(days=1)

    with pytest.raises(ForbiddenError):
        service.update_event(OTHER_ORGANIZER, 1, {"start_time": new_time})
    with pytest.raises(ForbiddenError):
        service.cancel_event(OTHER_ORGANIZER, 1)
    with pytest.raises(ForbiddenError):
        service.publish_event(OTHER_ORGANIZER, 1)
    assert repo.events[1]["start_time"] == START
    assert repo.events[1]["status"] == "published"

    changed = service.update_event(ADMIN, 1, {"start_time": new_time})
    assert changed["start_time"] == new_time
    assert repo.events[1]["start_time"] == new_time


def test_editing_an_unknown_event_is_not_found(service):
    for call in (
        lambda: service.update_event(ORGANIZER, 99, {"title": "x"}),
        lambda: service.publish_event(ORGANIZER, 99),
        lambda: service.cancel_event(ORGANIZER, 99),
    ):
        with pytest.raises(NotFoundError, match="Event not found"):
            call()


def test_editing_into_an_unknown_room_is_not_found(service, repo):
    repo.add_event()
    with pytest.raises(NotFoundError, match="Room not found"):
        service.update_event(ORGANIZER, 1, {"room_id": 99})
    assert repo.events[1]["room_id"] == 1


@pytest.mark.parametrize("data, message", [
    ({"title": " "}, "Title is required"),
    ({"start_time": datetime(2027, 3, 2)}, "time zone"),
    ({"duration_minutes": 0}, "Duration must be greater than zero"),
    ({"seats": -1}, "Seats must be zero or more"),
    ({"equipment_count": -1}, "Equipment must be zero or more"),
    ({"reservation_close": START + timedelta(hours=1)}, "close before the event starts"),
])
def test_bad_edits_are_validation_errors_and_change_nothing(service, repo, data, message):
    repo.add_event()
    before = dict(repo.events[1])
    with pytest.raises(ValidationError, match=message):
        service.update_event(ORGANIZER, 1, data)
    assert repo.events[1] == before


def test_a_cancelled_event_cannot_be_edited(service, repo):
    repo.add_event(status="cancelled")
    with pytest.raises(ConflictError, match="cancelled event can't be changed"):
        service.update_event(ORGANIZER, 1, {"title": "x"})


def test_an_edit_that_changes_nothing_stores_and_tells_nobody(service, repo):
    repo.add_event(title="Lab", seats=10)
    repo.register(1, 101)
    event = service.update_event(ORGANIZER, 1, {"title": "Lab", "seats": 10})
    assert event["title"] == "Lab"
    assert repo.notifications == []


def test_reservation_dates_can_be_set_and_cleared(service, repo):
    repo.add_event()
    opens = START - timedelta(days=2)
    service.update_event(ORGANIZER, 1, {"reservation_open": opens})
    assert repo.events[1]["reservation_open"] == opens
    service.update_event(ORGANIZER, 1, {"reservation_open": None})
    assert repo.events[1]["reservation_open"] is None


# ---- AC-24 to AC-26: lowering numbers ----


def test_AC_24_lowering_seats_removes_the_two_latest_registrations_and_tells_them(service, repo):
    """AC-24: lowering seats removes the two latest registrations and tells them."""
    repo.add_event(seats=10, equipment=5)
    for user in range(101, 111):  # 101 is the oldest, 110 the newest
        repo.register(1, user, laptop=user in (101, 109, 110))

    event = service.update_event(ORGANIZER, 1, {"seats": 8})

    assert event["seats"] == 8
    assert repo.users_with_seat(1) == list(range(101, 109))
    assert repo.users_with_laptop(1) == [101]  # the removed users' laptops go with their seats
    assert repo.told() == {
        ((110, 109), f"Your reservation for Lab on {WHEN} was removed because capacity was reduced"),
    }


def test_AC_25_lowering_equipment_removes_the_two_latest_bookings_and_keeps_the_seats(service, repo):
    """AC-25: lowering equipment removes the two latest bookings and keeps the seats."""
    repo.add_event(seats=10, equipment=5)
    for user in range(101, 106):
        repo.register(1, user, laptop=True)

    event = service.update_event(ORGANIZER, 1, {"equipment_count": 3})

    assert event["equipment_count"] == 3
    assert repo.users_with_laptop(1) == [101, 102, 103]
    assert repo.users_with_seat(1) == [101, 102, 103, 104, 105]
    assert repo.told() == {
        ((105, 104), f"Your equipment booking for Lab on {WHEN} was removed because equipment count was reduced"),
    }


def test_AC_26_moving_to_a_smaller_room_applies_its_defaults_and_removes_the_overflow(service, repo):
    """AC-26: moving to a smaller room applies its defaults and removes the overflow."""
    repo.add_event(room_id=1, seats=20, equipment=10)
    for user in range(101, 116):  # 15 registrations
        repo.register(1, user, laptop=user in (101, 102, 103, 104, 105))

    event = service.update_event(ORGANIZER, 1, {"room_id": 2})

    assert (event["room_id"], event["seats"], event["equipment_count"]) == (2, 12, 3)
    assert repo.users_with_seat(1) == list(range(101, 113))  # 113, 114 and 115 are removed
    assert repo.users_with_laptop(1) == [101, 102, 103]  # 104 and 105 keep their seats, lose the laptop
    assert repo.told() == {
        ((115, 114, 113), f"Your reservation for Lab on {WHEN} was removed because capacity was reduced"),
        ((105, 104), f"Your equipment booking for Lab on {WHEN} was removed because equipment count was reduced"),
        (tuple(range(112, 105, -1)) + (103, 102, 101),
         f"The room for Lab on {WHEN} has been changed to Lab 202"),
    }


def test_numbers_sent_with_a_room_change_win_over_the_new_rooms_defaults(service, repo):
    repo.add_event(room_id=1, seats=20, equipment=10)
    for user in range(101, 116):
        repo.register(1, user)

    event = service.update_event(ORGANIZER, 1, {"room_id": 2, "seats": 15, "equipment_count": 4})

    assert (event["seats"], event["equipment_count"]) == (15, 4)
    assert len(repo.users_with_seat(1)) == 15
    assert {m for _, m in repo.told()} == {f"The room for Lab on {WHEN} has been changed to Lab 202"}


def test_a_laptop_only_loser_is_told_about_the_laptop_even_when_the_time_changes(service, repo):
    repo.add_event(seats=10, equipment=2)
    for user in (101, 102, 103):
        repo.register(1, user, laptop=True)

    service.update_event(ORGANIZER, 1, {"equipment_count": 2, "start_time": START + timedelta(days=1)})

    new_when = "2 Mar 2027 at 12:00"
    assert repo.told() == {
        ((103,), f"Your equipment booking for Lab on {new_when} was removed because equipment count was reduced"),
        ((102, 101), f"The start time for Lab has been changed to {new_when}"),
    }


# ---- notifications for other changes ----


def test_a_time_change_tells_every_registered_user_once(service, repo):
    repo.add_event()
    repo.register(1, 101)
    repo.register(1, 102)
    service.update_event(ADMIN, 1, {"start_time": START + timedelta(days=1)})
    assert repo.told() == {((102, 101), "The start time for Lab has been changed to 2 Mar 2027 at 12:00")}
    assert all(event_id == 1 for _, event_id, _ in repo.notifications)


@pytest.mark.parametrize("data", [{"title": "New name"}, {"description": "New text"}, {"duration_minutes": 90}])
def test_other_changes_tell_registered_users_the_event_was_updated(service, repo, data):
    repo.add_event(title="Lab")
    repo.register(1, 101)
    service.update_event(ORGANIZER, 1, data)
    title = data.get("title", "Lab")
    assert repo.told() == {((101,), f"The event {title} on {WHEN} has been updated")}


def test_changes_to_numbers_or_the_window_alone_tell_nobody_extra(service, repo):
    repo.add_event(seats=10)
    repo.register(1, 101)
    service.update_event(ORGANIZER, 1, {"seats": 12, "reservation_close": START - timedelta(hours=1)})
    assert repo.notifications == []


def test_editing_an_event_nobody_joined_writes_no_notification(service, repo):
    repo.add_event()
    service.update_event(ORGANIZER, 1, {"start_time": START + timedelta(days=1)})
    assert repo.notifications == []


# ---- publishing and cancelling ----


def test_publishing_follows_draft_to_published_only(service, repo):
    repo.add_event(event_id=1, status="draft")
    assert service.publish_event(ORGANIZER, 1)["status"] == "published"
    with pytest.raises(ConflictError, match="already published"):
        service.publish_event(ORGANIZER, 1)
    repo.add_event(event_id=2, status="cancelled")
    with pytest.raises(ConflictError, match="cancelled event can't be published"):
        service.publish_event(ORGANIZER, 2)


def test_an_admin_can_publish_any_event(service, repo):
    repo.add_event(status="draft", organizer_id=3)
    assert service.publish_event(ADMIN, 1)["status"] == "published"


def test_cancelling_tells_everyone_once_and_frees_seats_and_laptops(service, repo):
    repo.add_event()
    repo.register(1, 101, laptop=True)
    repo.register(1, 102)
    repo.add_event(event_id=2, room_id=2)
    repo.register(2, 103, laptop=True)

    event = service.cancel_event(ORGANIZER, 1)

    assert event["status"] == "cancelled"
    assert repo.users_with_seat(1) == [] and repo.users_with_laptop(1) == []
    assert repo.users_with_seat(2) == [103] and repo.users_with_laptop(2) == [103]
    assert repo.told() == {((102, 101), f"The event Lab on {WHEN} has been cancelled")}


def test_cancelling_an_event_nobody_joined_and_cancelling_twice(service, repo):
    repo.add_event()
    service.cancel_event(ORGANIZER, 1)
    assert repo.notifications == []
    with pytest.raises(ConflictError, match="already cancelled"):
        service.cancel_event(ORGANIZER, 1)


# ---- reading ----


def test_users_read_only_their_own_notifications(service, repo):
    repo.add_event()
    repo.register(1, 101)
    service.cancel_event(ORGANIZER, 1)
    assert service.get_user_notifications({"id": 101}) == [f"The event Lab on {WHEN} has been cancelled"]
    assert service.get_user_notifications({"id": 102}) == []


def test_every_change_runs_in_one_transaction(service, repo):
    repo.add_event(event_id=1, status="draft")
    service.publish_event(ORGANIZER, 1)
    service.update_event(ORGANIZER, 1, {"title": "x"})
    service.cancel_event(ORGANIZER, 1)
    service.create_event(ORGANIZER, new_event_data(start_time=START + timedelta(days=5)))
    service.update_room_defaults(ADMIN, 1, {"default_seats": 1, "default_equipment": 1})
    assert repo.transactions == 5


def test_only_an_admin_lists_the_rooms_with_their_defaults(service):
    assert [r["name"] for r in service.list_rooms(ADMIN)] == ["Room 101", "Lab 202"]
    with pytest.raises(ForbiddenError):
        service.list_rooms(ORGANIZER)
    with pytest.raises(BlockedUserError):
        service.list_rooms({**ADMIN, "is_blocked": True})


# ---- Slice 5: bell, deletion, announcements ----

SAVED_NOW = START - timedelta(days=3)


class Clock:
    def __init__(self, now=SAVED_NOW):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def timed(repo, rooms, clock):
    return EventManagementService(repo, rooms, now=clock)


def save(repo, user_id, event_id, saved_id=None):
    repo.next_id += 1
    repo.saved.append({"id": saved_id or repo.next_id, "user_id": user_id, "event_id": event_id, "open_notified": False})


def test_AC_33_a_time_change_by_an_admin_gives_each_registered_user_one_notification(service, repo):
    """AC-33: an admin's time change gives each registered user one notification about the new time."""
    repo.add_event(organizer_id=3)
    repo.register(1, 101)

    service.update_event(ADMIN, 1, {"start_time": START + timedelta(days=1)})

    assert repo.notifications == [([101], 1, "The start time for Lab has been changed to 2 Mar 2027 at 12:00")]
    assert service.get_user_notifications({"id": 101}) == ["The start time for Lab has been changed to 2 Mar 2027 at 12:00"]


def test_AC_34_deleting_an_event_keeps_the_notification_with_its_title_and_time(service, repo):
    """AC-34: after an admin deletes the event, the user's notification still names its title and time."""
    repo.add_event(title="Python Lab")
    repo.register(1, 101, laptop=True)

    assert service.delete_event(ADMIN, 1) == {"message": "Event deleted"}

    assert 1 not in repo.events and repo.deleted_events == [1]
    assert service.get_user_notifications({"id": 101}) == ["The event Python Lab on 1 Mar 2027 at 12:00 has been deleted"]


def test_only_an_admin_deletes_an_event_and_it_must_exist(service, repo):
    repo.add_event(organizer_id=3)
    for who in (ORGANIZER, STUDENT):
        with pytest.raises(ForbiddenError, match="Only an admin"):
            service.delete_event(who, 1)
    with pytest.raises(BlockedUserError):
        service.delete_event({**ADMIN, "is_blocked": True}, 1)
    with pytest.raises(NotFoundError):
        service.delete_event(ADMIN, 99)
    assert 1 in repo.events


def test_deleting_an_event_nobody_joined_writes_no_notification(service, repo):
    repo.add_event()
    service.delete_event(ADMIN, 1)
    assert repo.notifications == []


def test_AC_36_a_saved_event_whose_reservation_opened_is_announced_once(timed, repo, clock):
    """AC-36: 'Reservation is open' appears once for a saved event whose reservation has opened."""
    repo.add_event(title="Lab")
    repo.events[1]["reservation_open"] = clock.now + timedelta(days=1)
    save(repo, 101, 1)
    me = {"id": 101}

    assert timed.get_user_notifications(me) == []  # not open yet

    repo.events[1]["reservation_open"] = clock.now - timedelta(minutes=1)
    first = timed.get_user_notifications(me)
    second = timed.get_user_notifications(me)  # another page load

    assert first == ["Reservation is open for Lab on 1 Mar 2027 at 12:00"]
    assert second == first
    assert len(repo.notifications) == 1 and repo.notifications[0][:2] == ([101], 1)
    assert repo.saved[0]["open_notified"] is True


def test_the_reservation_open_message_goes_only_to_the_user_who_saved_it(timed, repo, clock):
    repo.add_event()
    repo.events[1]["reservation_open"] = clock.now - timedelta(minutes=1)
    save(repo, 101, 1)
    assert timed.get_user_notifications({"id": 102}) == []
    assert len(timed.get_user_notifications({"id": 101})) == 1


@pytest.mark.parametrize("change", [
    {"status": "cancelled"},
    {"status": "draft"},
    {"reservation_open": None},
])
def test_no_open_message_for_a_cancelled_draft_or_windowless_event(timed, repo, clock, change):
    repo.add_event()
    repo.events[1]["reservation_open"] = clock.now - timedelta(minutes=1)
    repo.events[1].update(change)
    save(repo, 101, 1)
    assert timed.get_user_notifications({"id": 101}) == []
    assert repo.saved[0]["open_notified"] is False


def test_no_open_message_once_the_event_has_started(timed, repo, clock):
    repo.add_event()
    repo.events[1]["reservation_open"] = clock.now - timedelta(days=2)
    clock.now = START + timedelta(minutes=1)
    save(repo, 101, 1)
    assert timed.get_user_notifications({"id": 101}) == []


def test_each_saved_event_gets_its_own_open_message(timed, repo, clock):
    repo.add_event(event_id=1, title="One")
    repo.add_event(event_id=2, title="Two", room_id=2)
    for event_id in (1, 2):
        repo.events[event_id]["reservation_open"] = clock.now - timedelta(minutes=1)
        save(repo, 101, event_id)
    messages = timed.get_user_notifications({"id": 101})
    assert sorted(messages) == ["Reservation is open for One on 1 Mar 2027 at 12:00", "Reservation is open for Two on 1 Mar 2027 at 12:00"]


def test_AC_38_publishing_records_the_time_so_the_newest_announcement_comes_first(timed, repo, clock):
    """AC-38: the announcement of the event published last is above the earlier one, and drops after it starts."""
    repo.add_event(event_id=1, status="draft", title="A")
    repo.add_event(event_id=2, status="draft", room_id=2, title="B")
    timed.publish_event(ORGANIZER, 1)
    clock.now += timedelta(minutes=5)
    timed.publish_event(ORGANIZER, 2)

    assert repo.events[1]["published_at"] < repo.events[2]["published_at"]
    assert [e["title"] for e in repo.get_announcements(clock.now)] == ["B", "A"]

    repo.events[1]["start_time"] = clock.now - timedelta(minutes=1)
    assert [e["title"] for e in repo.get_announcements(clock.now)] == ["B"]


def test_only_an_admin_lists_every_event(service, repo):
    repo.add_event()
    assert [e["id"] for e in service.list_all_events(ADMIN)] == [1]
    with pytest.raises(ForbiddenError):
        service.list_all_events(ORGANIZER)
    with pytest.raises(BlockedUserError):
        service.list_all_events({**ADMIN, "is_blocked": True})



# ---- rooms: creating, renaming, deleting ----

NEW_ROOM = {"name": "  Lab 303 ", "default_seats": 8, "default_equipment": 2}
TAKEN = "A room with this name already exists"


def test_admin_creates_a_room_with_a_trimmed_name(service, rooms):
    room = service.create_room(ADMIN, NEW_ROOM)
    assert room == {"id": 3, "name": "Lab 303", "default_seats": 8, "default_equipment": 2}
    assert rooms.get_room(3) == room


@pytest.mark.parametrize("user, error", [
    (ORGANIZER, ForbiddenError), (STUDENT, ForbiddenError), ({**ADMIN, "is_blocked": True}, BlockedUserError),
])
def test_only_an_active_admin_creates_or_deletes_rooms(service, rooms, user, error):
    with pytest.raises(error):
        service.create_room(user, NEW_ROOM)
    with pytest.raises(error):
        service.delete_room(user, 2)
    assert sorted(rooms.rooms) == [1, 2]


@pytest.mark.parametrize("change", [
    {"name": "   "}, {"name": None}, {"name": "x" * 101}, {"default_seats": -1}, {"default_equipment": None},
])
def test_a_bad_new_room_is_refused(service, rooms, change):
    with pytest.raises(ValidationError):
        service.create_room(ADMIN, {**NEW_ROOM, **change})
    assert sorted(rooms.rooms) == [1, 2]


def test_a_room_name_is_unique_whatever_the_capitals(service, rooms):
    with pytest.raises(ConflictError, match=TAKEN):
        service.create_room(ADMIN, {**NEW_ROOM, "name": "room 101"})
    with pytest.raises(ConflictError, match=TAKEN):
        service.update_room_defaults(ADMIN, 2, {"name": "ROOM 101", "default_seats": 1, "default_equipment": 1})
    assert sorted(rooms.rooms) == [1, 2] and rooms.get_room(2)["name"] == "Lab 202"


def test_a_name_taken_between_the_check_and_the_write_is_refused(service, rooms, monkeypatch):
    monkeypatch.setattr(rooms, "list_rooms", lambda: [])
    with pytest.raises(ConflictError, match=TAKEN):
        service.create_room(ADMIN, {**NEW_ROOM, "name": "Room 101"})
    with pytest.raises(ConflictError, match=TAKEN):
        service.update_room_defaults(ADMIN, 2, {"name": "Room 101", "default_seats": 1, "default_equipment": 1})


def test_admin_renames_a_room_and_may_change_only_its_capitals(service, rooms):
    numbers = {"default_seats": 4, "default_equipment": 1}
    assert service.update_room_defaults(ADMIN, 1, {**numbers, "name": "ROOM 101"})["name"] == "ROOM 101"
    assert service.update_room_defaults(ADMIN, 1, numbers)["name"] == "ROOM 101"
    with pytest.raises(ValidationError, match="Room name is required"):
        service.update_room_defaults(ADMIN, 1, {**numbers, "name": " "})


def test_admin_deletes_a_room_without_events(service, rooms):
    assert service.delete_room(ADMIN, 2) == {"message": "Room deleted"}
    assert sorted(rooms.rooms) == [1]
    with pytest.raises(NotFoundError, match="Room not found"):
        service.delete_room(ADMIN, 2)


@pytest.mark.parametrize("status", ["draft", "published", "cancelled"])
def test_a_room_with_any_event_is_not_deleted(service, repo, rooms, status):
    repo.add_event(room_id=1, status=status)
    with pytest.raises(ConflictError, match="This room has events and cannot be deleted"):
        service.delete_room(ADMIN, 1)
    assert 1 in rooms.rooms


def test_a_room_deleted_while_an_event_is_being_planned_is_refused(service, repo, rooms, monkeypatch):
    repo.add_event(event_id=1, room_id=1)
    monkeypatch.setattr(rooms, "lock_rooms_for_update", lambda ids: rooms.rooms.pop(2, None))
    with pytest.raises(NotFoundError, match="Room not found"):
        service.create_event(ORGANIZER, new_event_data(room_id=2))
    rooms.rooms[2] = {"id": 2, "name": "Lab 202", "default_seats": 12, "default_equipment": 3}
    with pytest.raises(NotFoundError, match="Room not found"):
        service.update_event(ORGANIZER, 1, {"room_id": 2})
    assert repo.events[1]["room_id"] == 1 and list(repo.events) == [1]
