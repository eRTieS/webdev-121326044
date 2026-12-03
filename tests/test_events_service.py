from datetime import date, datetime, timedelta, timezone

import pytest
from src.services.errors import ConflictError, ForbiddenError, NotFoundError
from src.services.events import BlockedUserError, EventsService, utc_now

NOW = datetime(2026, 11, 10, 12, 0, tzinfo=timezone.utc)


class FakeEventsRepository:
    def __init__(self):
        self.events = [
            {
                "id": 1,
                "title": "Upcoming Lab",
                "description": "Lab desc",
                "organizer_id": 3,
                "room_id": 1,
                "room_name": "Room 101",
                "status": "published",
                "start_time": NOW + timedelta(days=1),
                "reservation_open": NOW - timedelta(hours=1),
                "reservation_close": NOW + timedelta(hours=23),
                "duration_minutes": 90,
                "seats": 20,
                "free_seats": 19,
                "equipment_count": 5,
                "free_equipment": 5,
            }
        ]
        self.rooms = [
            {"id": 1, "name": "Room 101", "default_seats": 20, "default_equipment": 10},
            {"id": 2, "name": "Lab 202", "default_seats": 15, "default_equipment": 15},
        ]
        self.registrations = []
        self.saved_events = []
        self.equipment_bookings = []
        self.notifications = []
        self.vanish_on_lock = False

    def get_upcoming_published_events(self, user_id: int | None = None):
        return [
            {
                **e,
                "signed_up": any(r["user_id"] == user_id and r["event_id"] == e["id"] for r in self.registrations),
                "saved": any(s["user_id"] == user_id and s["event_id"] == e["id"] for s in self.saved_events),
            }
            for e in self.events
        ]

    def get_event(self, event_id: int):
        return next((e for e in self.events if e["id"] == event_id), None)

    def get_registration(self, user_id: int, event_id: int):
        return next(
            (r for r in self.registrations if r["user_id"] == user_id and r["event_id"] == event_id),
            None,
        )

    def get_equipment_booking(self, user_id: int, event_id: int):
        return next(
            (b for b in self.equipment_bookings if b["user_id"] == user_id and b["event_id"] == event_id),
            None,
        )

    def create_registration_if_seat_free(self, user_id: int, event_id: int, book_equipment: bool = False):
        event = None if self.vanish_on_lock else self.get_event(event_id)
        if event is None:
            return "missing", None
        for r in self.registrations:
            if r["user_id"] == user_id and r["event_id"] == event_id:
                return "duplicate", r
        if sum(1 for r in self.registrations if r["event_id"] == event_id) >= event["seats"]:
            return "full", None
        record = {"id": len(self.registrations) + 1, "user_id": user_id, "event_id": event_id}
        self.registrations.append(record)

        if not book_equipment:
            return "created", record

        equipment_taken = sum(1 for b in self.equipment_bookings if b["event_id"] == event_id)
        if equipment_taken < event.get("equipment_count", 0):
            booking = {"id": len(self.equipment_bookings) + 1, "user_id": user_id, "event_id": event_id}
            self.equipment_bookings.append(booking)
            return "created_with_equipment", record
        return "created_without_equipment", record

    def cancel_registration(self, user_id: int, event_id: int):
        event = None if self.vanish_on_lock else self.get_event(event_id)
        if event is None:
            return "missing", False
        reg = self.get_registration(user_id, event_id)
        if reg is None:
            return "missing", False
        was_full = sum(1 for r in self.registrations if r["event_id"] == event_id) >= event["seats"]
        self.equipment_bookings = [
            b for b in self.equipment_bookings if not (b["user_id"] == user_id and b["event_id"] == event_id)
        ]
        self.registrations = [
            r for r in self.registrations if not (r["user_id"] == user_id and r["event_id"] == event_id)
        ]
        return "cancelled", was_full

    def create_saved_event(self, user_id: int, event_id: int):
        for s in self.saved_events:
            if s["user_id"] == user_id and s["event_id"] == event_id:
                return s
        record = {"id": len(self.saved_events) + 1, "user_id": user_id, "event_id": event_id}
        self.saved_events.append(record)
        return record

    def delete_saved_event(self, user_id: int, event_id: int):
        prev_len = len(self.saved_events)
        self.saved_events = [
            s for s in self.saved_events if not (s["user_id"] == user_id and s["event_id"] == event_id)
        ]
        return len(self.saved_events) < prev_len

    def get_saver_ids(self, event_id: int):
        return [s["user_id"] for s in self.saved_events if s["event_id"] == event_id]

    def create_notifications(self, user_ids: list[int], event_id: int, message: str):
        created = []
        for uid in user_ids:
            notif = {"id": len(self.notifications) + 1, "user_id": uid, "event_id": event_id, "message": message}
            self.notifications.append(notif)
            created.append(notif)
        return created

    def get_event_with_details(self, event_id: int):
        return next((e for e in self.events if e["id"] == event_id), None)

    def get_user_reservations(self, user_id: int):
        res = []
        for r in self.registrations:
            if r["user_id"] == user_id:
                ev = self.get_event(r["event_id"])
                has_equip = any(
                    b["user_id"] == user_id and b["event_id"] == r["event_id"]
                    for b in self.equipment_bookings
                )
                res.append({
                    "registration_id": r["id"],
                    "event_id": r["event_id"],
                    "title": ev["title"],
                    "room_name": ev.get("room_name", "Room 101"),
                    "start_time": ev["start_time"],
                    "duration_minutes": ev["duration_minutes"],
                    "has_equipment": has_equip,
                })
        return res

    def get_free_rooms(self, start_time: datetime, end_time: datetime):
        blocked_room_ids = set()
        for e in self.events:
            if e.get("status") in ("published", "draft"):
                e_start = e["start_time"]
                e_end = e_start + timedelta(minutes=e["duration_minutes"])
                if e_start < end_time and e_end > start_time:
                    blocked_room_ids.add(e["room_id"])
        return [r for r in self.rooms if r["id"] not in blocked_room_ids]


ACTIVE = {"id": 1, "email": "active@example.com", "role": "user", "is_blocked": False}
BLOCKED = {"id": 2, "email": "blocked@example.com", "role": "user", "is_blocked": True}
ORGANIZER = {"id": 3, "email": "org@example.com", "role": "organizer", "is_blocked": False}
BLOCKED_ORGANIZER = {"id": 4, "email": "blocked_org@example.com", "role": "organizer", "is_blocked": True}
ADMIN = {"id": 5, "email": "admin@example.com", "role": "admin", "is_blocked": False}


def make_service(repo=None):
    return EventsService(repo or FakeEventsRepository(), now=lambda: NOW)


def test_utc_now_is_timezone_aware():
    assert utc_now().tzinfo is not None


def test_events_service_get_upcoming_events():
    service = make_service()

    events = service.get_upcoming_events(ACTIVE)
    assert len(events) == 1
    assert events[0]["title"] == "Upcoming Lab"

    events_blocked = service.get_upcoming_events(BLOCKED)
    assert len(events_blocked) == 1


def test_events_service_sign_up_and_blocked():
    repo = FakeEventsRepository()
    service = make_service(repo)

    reg = service.sign_up(ACTIVE, event_id=1)
    assert reg["user_id"] == 1
    assert reg["event_id"] == 1

    with pytest.raises(BlockedUserError, match="Your account is blocked"):
        service.sign_up(BLOCKED, event_id=1)
    assert len(repo.registrations) == 1


def test_events_service_save_event_and_blocked():
    repo = FakeEventsRepository()
    service = make_service(repo)

    saved = service.save_event(ACTIVE, event_id=1)
    assert saved["user_id"] == 1
    assert saved["event_id"] == 1

    with pytest.raises(BlockedUserError, match="Your account is blocked"):
        service.save_event(BLOCKED, event_id=1)
    assert len(repo.saved_events) == 1


def test_saving_an_event_twice_keeps_one_saved_row():
    repo = FakeEventsRepository()
    service = make_service(repo)

    first = service.save_event(ACTIVE, event_id=1)
    second = service.save_event(ACTIVE, event_id=1)
    assert first == second
    assert len(repo.saved_events) == 1


def test_saving_an_event_you_are_signed_up_for_is_refused():
    repo = FakeEventsRepository()
    service = make_service(repo)
    service.sign_up(ACTIVE, event_id=1)

    with pytest.raises(ConflictError, match="You are already signed up for this event"):
        service.save_event(ACTIVE, event_id=1)
    assert repo.saved_events == []


def test_sign_up_and_save_refuse_unknown_and_unpublished_events():
    repo = FakeEventsRepository()
    repo.events.append({**repo.events[0], "id": 2, "status": "draft"})
    service = make_service(repo)

    for event_id in (99, 2):
        with pytest.raises(NotFoundError, match="Event not found"):
            service.sign_up(ACTIVE, event_id=event_id)
        with pytest.raises(NotFoundError, match="Event not found"):
            service.save_event(ACTIVE, event_id=event_id)
    assert repo.registrations == []
    assert repo.saved_events == []


@pytest.mark.parametrize(
    "change",
    [
        {"start_time": NOW - timedelta(minutes=1)},
        {"reservation_open": NOW + timedelta(minutes=1)},
        {"reservation_close": NOW - timedelta(minutes=1)},
    ],
    ids=["event already started", "reservation not open yet", "reservation already closed"],
)
def test_sign_up_is_refused_outside_the_reservation_window(change):
    repo = FakeEventsRepository()
    repo.events[0].update(change)
    service = make_service(repo)

    with pytest.raises(ConflictError, match="Reservation is not open"):
        service.sign_up(ACTIVE, event_id=1)
    assert repo.registrations == []


def test_sign_up_without_a_reservation_window_is_allowed():
    repo = FakeEventsRepository()
    repo.events[0].update(reservation_open=None, reservation_close=None)

    assert make_service(repo).sign_up(ACTIVE, event_id=1)["event_id"] == 1


def test_signing_up_twice_is_refused():
    repo = FakeEventsRepository()
    service = make_service(repo)
    service.sign_up(ACTIVE, event_id=1)

    with pytest.raises(ConflictError, match="You are already signed up"):
        service.sign_up(ACTIVE, event_id=1)
    assert len(repo.registrations) == 1


def test_sign_up_for_a_full_event_is_refused():
    repo = FakeEventsRepository()
    repo.events[0]["seats"] = 1
    service = make_service(repo)
    service.sign_up(ACTIVE, event_id=1)

    other = {**ACTIVE, "id": 3}
    with pytest.raises(ConflictError, match="This event is full"):
        service.sign_up(other, event_id=1)
    assert len(repo.registrations) == 1


def test_event_deleted_between_check_and_sign_up_is_not_found():
    repo = FakeEventsRepository()
    repo.vanish_on_lock = True

    with pytest.raises(NotFoundError, match="Event not found"):
        make_service(repo).sign_up(ACTIVE, event_id=1)


def test_sign_up_returns_message_for_created():
    repo = FakeEventsRepository()
    service = make_service(repo)
    reg = service.sign_up(ACTIVE, event_id=1)
    assert reg["message"] == "You are signed up"


def test_sign_up_with_equipment_allocates_laptop_and_returns_message():
    repo = FakeEventsRepository()
    service = make_service(repo)
    reg = service.sign_up(ACTIVE, event_id=1, book_equipment=True)
    assert reg["message"] == "You are signed up with a laptop"
    assert repo.get_equipment_booking(ACTIVE["id"], 1) is not None


def test_sign_up_with_equipment_when_none_left_returns_fallback_message():
    repo = FakeEventsRepository()
    repo.events[0]["equipment_count"] = 0
    service = make_service(repo)
    reg = service.sign_up(ACTIVE, event_id=1, book_equipment=True)
    assert reg["message"] == "No equipment left: please bring your own"
    assert repo.get_equipment_booking(ACTIVE["id"], 1) is None


def test_sign_up_deletes_saved_event_for_user():
    repo = FakeEventsRepository()
    service = make_service(repo)
    service.save_event(ACTIVE, event_id=1)
    assert len(repo.saved_events) == 1

    service.sign_up(ACTIVE, event_id=1)
    assert len(repo.saved_events) == 0


def test_cancel_reservation_removes_registration_and_equipment():
    repo = FakeEventsRepository()
    service = make_service(repo)
    service.sign_up(ACTIVE, event_id=1, book_equipment=True)
    assert repo.get_registration(ACTIVE["id"], 1) is not None
    assert repo.get_equipment_booking(ACTIVE["id"], 1) is not None

    res = service.cancel_reservation(ACTIVE, event_id=1)
    assert res == {"message": "Your reservation is cancelled"}
    assert repo.get_registration(ACTIVE["id"], 1) is None
    assert repo.get_equipment_booking(ACTIVE["id"], 1) is None


def test_cancel_reservation_missing_raises_not_found():
    repo = FakeEventsRepository()
    service = make_service(repo)
    with pytest.raises(NotFoundError, match="You have no reservation for this event"):
        service.cancel_reservation(ACTIVE, event_id=1)


def test_cancel_reservation_allows_blocked_user_and_unpublished_event():
    repo = FakeEventsRepository()
    repo.events.append({**repo.events[0], "id": 2, "status": "draft"})
    repo.registrations.append({"id": 1, "user_id": BLOCKED["id"], "event_id": 2})
    service = make_service(repo)

    res = service.cancel_reservation(BLOCKED, event_id=2)
    assert res == {"message": "Your reservation is cancelled"}
    assert repo.get_registration(BLOCKED["id"], 2) is None


def test_cancel_reservation_when_full_notifies_savers_in_sofia_time():
    repo = FakeEventsRepository()
    repo.events[0]["seats"] = 1
    user1 = ACTIVE
    user2 = {**ACTIVE, "id": 2, "email": "user2@example.com"}
    user3 = {**ACTIVE, "id": 3, "email": "user3@example.com"}
    service = make_service(repo)

    service.sign_up(user1, event_id=1)
    service.save_event(user2, event_id=1)
    service.save_event(user3, event_id=1)
    assert len(repo.saved_events) == 2

    service.cancel_reservation(user1, event_id=1)
    assert len(repo.notifications) == 2
    # NOW is 2026-11-10 12:00 UTC. Event start_time is NOW + 1 day = 2026-11-11 12:00 UTC.
    # In Europe/Sofia (UTC+2 in November), this is 11 Nov 2026 at 14:00.
    assert (
        repo.notifications[0]["message"]
        == "Upcoming Lab on 11 Nov 2026 at 14:00: a seat has opened up"
    )
    assert repo.notifications[0]["user_id"] == user2["id"]
    assert repo.notifications[1]["user_id"] == user3["id"]


def test_cancel_reservation_when_not_full_does_not_notify_savers():
    repo = FakeEventsRepository()
    repo.events[0]["seats"] = 5
    user1 = ACTIVE
    user2 = {**ACTIVE, "id": 2, "email": "user2@example.com"}
    service = make_service(repo)

    service.sign_up(user1, event_id=1)
    service.save_event(user2, event_id=1)

    service.cancel_reservation(user1, event_id=1)
    assert repo.notifications == []


def test_blocked_user_cannot_sign_up_with_equipment_or_save_event():
    repo = FakeEventsRepository()
    service = make_service(repo)

    with pytest.raises(BlockedUserError, match="Your account is blocked"):
        service.sign_up(BLOCKED, event_id=1, book_equipment=True)
    assert repo.registrations == []
    assert repo.equipment_bookings == []

    with pytest.raises(BlockedUserError, match="Your account is blocked"):
        service.save_event(BLOCKED, event_id=1)
    assert repo.saved_events == []


def test_user_cannot_cancel_another_users_reservation():
    repo = FakeEventsRepository()
    service = make_service(repo)
    user_a = ACTIVE
    user_b = {**ACTIVE, "id": 2, "email": "user_b@example.com"}

    # User A signs up with a laptop
    service.sign_up(user_a, event_id=1, book_equipment=True)
    assert repo.get_registration(user_a["id"], 1) is not None
    assert repo.get_equipment_booking(user_a["id"], 1) is not None

    # User B tries to cancel on this event
    with pytest.raises(NotFoundError, match="You have no reservation for this event"):
        service.cancel_reservation(user_b, event_id=1)

    # User A's registration and laptop booking stay
    assert repo.get_registration(user_a["id"], 1) is not None
    assert repo.get_equipment_booking(user_a["id"], 1) is not None


def test_get_upcoming_events_reports_signed_up_and_saved_flags():
    repo = FakeEventsRepository()
    service = make_service(repo)
    user_a = ACTIVE
    user_b = {**ACTIVE, "id": 2, "email": "user_b@example.com"}

    service.sign_up(user_a, event_id=1)
    service.save_event(user_b, event_id=1)

    events_a = service.get_upcoming_events(user_a)
    assert events_a[0]["signed_up"] is True
    assert events_a[0]["saved"] is False

    events_b = service.get_upcoming_events(user_b)
    assert events_b[0]["signed_up"] is False
    assert events_b[0]["saved"] is True


def test_get_upcoming_events_python_filters():
    repo = FakeEventsRepository()
    e1 = {
        "id": 1,
        "title": "Python Lab",
        "room_id": 1,
        "room_name": "Room 101",
        "status": "published",
        "start_time": NOW + timedelta(days=1),
        "duration_minutes": 90,
        "seats": 20,
        "free_seats": 10,
        "equipment_count": 5,
        "free_equipment": 3,
    }
    e2 = {
        "id": 2,
        "title": "Robotics",
        "room_id": 2,
        "room_name": "Lab 202",
        "status": "published",
        "start_time": NOW + timedelta(days=3),
        "duration_minutes": 60,
        "seats": 15,
        "free_seats": 5,
        "equipment_count": 0,
        "free_equipment": 0,
    }
    e3 = {
        "id": 3,
        "title": "AI Seminar",
        "room_id": 1,
        "room_name": "Room 101",
        "status": "published",
        "start_time": NOW + timedelta(days=5),
        "duration_minutes": 120,
        "seats": 30,
        "free_seats": 20,
        "equipment_count": 10,
        "free_equipment": 10,
    }
    # Event 4: 21:30 UTC on 2026-11-20 (23:30 in Europe/Sofia, same day)
    e4 = {
        "id": 4,
        "title": "Late Night Lab",
        "room_id": 1,
        "room_name": "Room 101",
        "status": "published",
        "start_time": datetime(2026, 11, 20, 21, 30, tzinfo=timezone.utc),
        "duration_minutes": 60,
        "seats": 20,
        "free_seats": 20,
        "equipment_count": 5,
        "free_equipment": 5,
    }
    # Event 5: 22:30 UTC on 2026-11-20 (00:30 in Europe/Sofia next day, 2026-11-21)
    e5 = {
        "id": 5,
        "title": "Past Midnight Lab",
        "room_id": 2,
        "room_name": "Lab 202",
        "status": "published",
        "start_time": datetime(2026, 11, 20, 22, 30, tzinfo=timezone.utc),
        "duration_minutes": 60,
        "seats": 15,
        "free_seats": 15,
        "equipment_count": 5,
        "free_equipment": 5,
    }
    repo.events = [e1, e2, e3, e4, e5]
    service = make_service(repo)

    # 1. No filters: all 5 events
    all_events = service.get_upcoming_events(ACTIVE)
    assert len(all_events) == 5

    # 2. date_from filter (timezone-aware)
    df_aware = NOW + timedelta(days=2)
    res_df = service.get_upcoming_events(ACTIVE, date_from=df_aware)
    assert [e["id"] for e in res_df] == [2, 3, 4, 5]

    # 3. date_to filter with datetime (timezone-aware)
    dt_aware = NOW + timedelta(days=2)
    res_dt = service.get_upcoming_events(ACTIVE, date_to=dt_aware)
    assert [e["id"] for e in res_dt] == [1]

    # 4. date_to filter with date object proving Europe/Sofia end-of-day rule:
    # 21:30 UTC is 23:30 in Sofia (included); 22:30 UTC is 00:30 next day in Sofia (excluded)
    target_date = date(2026, 11, 20)
    res_date = service.get_upcoming_events(ACTIVE, date_to=target_date)
    res_date_ids = [e["id"] for e in res_date]
    assert 4 in res_date_ids
    assert 5 not in res_date_ids

    # 5. room filter (case-insensitive and trimmed)
    res_room = service.get_upcoming_events(ACTIVE, room=" room 101 ")
    assert [e["id"] for e in res_room] == [1, 3, 4]

    # 6. needs_equipment filter (free_equipment > 0)
    res_equip = service.get_upcoming_events(ACTIVE, needs_equipment=True)
    assert [e["id"] for e in res_equip] == [1, 3, 4, 5]

    # 7. combined filters
    res_comb = service.get_upcoming_events(
        ACTIVE, room="Room 101", date_to=NOW + timedelta(days=2), needs_equipment=True
    )
    assert [e["id"] for e in res_comb] == [1]


def test_get_event_details_published_accessible():
    repo = FakeEventsRepository()
    service = make_service(repo)

    # Published event accessible to normal user
    details = service.get_event_details(ACTIVE, event_id=1)
    assert details["title"] == "Upcoming Lab"

    # Non-existent event raises NotFoundError
    with pytest.raises(NotFoundError, match="Event not found"):
        service.get_event_details(ACTIVE, event_id=999)


def test_get_event_details_unpublished_permissions():
    repo = FakeEventsRepository()
    draft = {
        "id": 2,
        "title": "Draft Lab",
        "organizer_id": 3,
        "room_id": 2,
        "status": "draft",
        "seats": 10,
    }
    repo.events.append(draft)
    service = make_service(repo)

    # Visible to its organizer
    res_org = service.get_event_details(ORGANIZER, event_id=2)
    assert res_org["id"] == 2

    # Visible to admin
    res_admin = service.get_event_details(ADMIN, event_id=2)
    assert res_admin["id"] == 2

    # Refused to regular user
    with pytest.raises(NotFoundError, match="Event not found"):
        service.get_event_details(ACTIVE, event_id=2)

    # Refused to a different organizer
    other_org = {"id": 99, "email": "other@example.com", "role": "organizer", "is_blocked": False}
    with pytest.raises(NotFoundError, match="Event not found"):
        service.get_event_details(other_org, event_id=2)


def test_list_my_reservations():
    repo = FakeEventsRepository()
    service = make_service(repo)

    service.sign_up(ACTIVE, event_id=1, book_equipment=True)
    res = service.list_my_reservations(ACTIVE)
    assert len(res) == 1
    assert res[0]["title"] == "Upcoming Lab"
    assert res[0]["has_equipment"] is True

    # User with no reservations
    assert service.list_my_reservations(ORGANIZER) == []


def test_find_free_rooms_authorization_and_validation():
    repo = FakeEventsRepository()
    service = make_service(repo)
    start = NOW + timedelta(days=2)

    # Refuses regular user with ForbiddenError
    with pytest.raises(ForbiddenError, match="Organizer or admin only"):
        service.find_free_rooms(ACTIVE, start_time=start, duration_minutes=60)

    # Duration <= 0 raises ConflictError
    with pytest.raises(ConflictError, match="Duration must be greater than zero"):
        service.find_free_rooms(ORGANIZER, start_time=start, duration_minutes=0)

    with pytest.raises(ConflictError, match="Duration must be greater than zero"):
        service.find_free_rooms(ORGANIZER, start_time=start, duration_minutes=-30)

    # Organizer succeeds
    rooms_org = service.find_free_rooms(ORGANIZER, start_time=start, duration_minutes=60)
    assert len(rooms_org) == 2

    # Admin succeeds
    rooms_admin = service.find_free_rooms(ADMIN, start_time=start, duration_minutes=60)
    assert len(rooms_admin) == 2

    # Blocked organizer succeeds (no blocked check for find_free_rooms)
    rooms_blocked_org = service.find_free_rooms(
        BLOCKED_ORGANIZER, start_time=start, duration_minutes=60
    )
    assert len(rooms_blocked_org) == 2


def test_find_free_rooms_overlap_and_half_open_boundaries():
    repo = FakeEventsRepository()
    # Event 1 is in Room 101 (room_id=1) from (NOW + 1 day) for 90 minutes
    event1 = repo.events[0]
    event1_start = event1["start_time"]
    event1_end = event1_start + timedelta(minutes=event1["duration_minutes"])
    service = make_service(repo)

    # 1. Window overlaps the event in Room 101: Room 101 is missing, Lab 202 is returned
    overlap_start = event1_start + timedelta(minutes=15)
    rooms_overlapping = service.find_free_rooms(
        ORGANIZER, start_time=overlap_start, duration_minutes=30
    )
    assert [r["name"] for r in rooms_overlapping] == ["Lab 202"]

    # 2. Window starts exactly when that event ends: both rooms are returned
    rooms_adjacent = service.find_free_rooms(
        ORGANIZER, start_time=event1_end, duration_minutes=60
    )
    assert {r["name"] for r in rooms_adjacent} == {"Room 101", "Lab 202"}
