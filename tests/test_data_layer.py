"""Data-layer tests against a real PostgreSQL database.

They run only when TEST_DATABASE_URL is set, and they wipe that database before
every test, so it must never point at the development or the deployed database.
"""
import os
import threading
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from src.data.db import get_cursor, ping, transaction
from src.data.events import EventsRepository
from src.data.migrate import migrate
from src.data.rooms import RoomsRepository
from src.data.seed import seed
from src.data.users import UsersRepository
from src.services.auth import verify_password

TEST_DB = os.environ.get("TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL is not set")


def event_id(title):
    with get_cursor(TEST_DB) as cur:
        cur.execute("SELECT id FROM events WHERE title = %s;", (title,))
        return cur.fetchone()["id"]


def test_migrations_run_once(passwords):
    assert migrate(TEST_DB) == []


def test_seed_gives_each_demo_account_a_working_random_password(passwords):
    repo = UsersRepository(TEST_DB)
    assert set(passwords) == {"admin@example.com", "organizer@example.com", "student@example.com", "blocked@example.com"}
    for email, password in passwords.items():
        assert verify_password(password, repo.get_user_by_email(email)["password_hash"])
    assert repo.get_user_by_email("blocked@example.com")["is_blocked"] is True


def test_seed_can_run_again(passwords):
    seed(TEST_DB, iterations=1000)
    assert len(EventsRepository(TEST_DB).get_upcoming_published_events()) == 1


def test_data_layer_users_repository(passwords):
    repo = UsersRepository(TEST_DB)

    organizer = repo.get_user_by_email("organizer@example.com")
    assert organizer["role"] == "organizer"
    assert repo.get_user_by_id(organizer["id"])["email"] == "organizer@example.com"
    assert repo.get_user_by_email("nonexistent@example.com") is None
    assert repo.get_user_by_id(999999) is None

    created = repo.create_user("New@Example.com", "hash_dummy")
    assert created["email"] == "new@example.com"


def test_unknown_role_is_refused_by_the_database(passwords):
    with pytest.raises(psycopg.errors.CheckViolation):
        UsersRepository(TEST_DB).create_user("x@example.com", "hash_dummy", role="superuser")


def test_upcoming_events_are_published_and_not_started(passwords):
    upcoming = EventsRepository(TEST_DB).get_upcoming_published_events()
    assert len(upcoming) == 1
    assert upcoming[0]["title"] == "Advanced Python Lab"
    assert upcoming[0]["room_name"] == "Room 101"
    assert upcoming[0]["free_seats"] == 19


def test_get_event(passwords):
    repo = EventsRepository(TEST_DB)
    event = repo.get_event(event_id("Draft Robotics Workshop"))
    assert event["title"] == "Draft Robotics Workshop"
    assert event["status"] == "draft"
    assert event["start_time"] > datetime.now(timezone.utc)
    assert repo.get_event(999999) is None


def test_registration_is_created_once_and_only_while_seats_are_free(passwords):
    repo = EventsRepository(TEST_DB)
    users = UsersRepository(TEST_DB)
    lab = event_id("Advanced Python Lab")
    admin = users.get_user_by_email("admin@example.com")["id"]
    student = users.get_user_by_email("student@example.com")["id"]

    result, row = repo.create_registration_if_seat_free(admin, lab)
    assert result == "created"
    assert repo.get_registration(admin, lab)["id"] == row["id"]

    assert repo.create_registration_if_seat_free(admin, lab)[0] == "duplicate"

    with get_cursor(TEST_DB) as cur:
        cur.execute("UPDATE events SET seats = 2 WHERE id = %s;", (lab,))
    organizer = users.get_user_by_email("organizer@example.com")["id"]
    assert repo.create_registration_if_seat_free(organizer, lab) == ("full", None)
    assert repo.get_registration(student, lab) is not None
    assert repo.get_registration(organizer, lab) is None

    assert repo.create_registration_if_seat_free(admin, 999999) == ("missing", None)


def test_saving_an_event_twice_keeps_one_row(passwords):
    repo = EventsRepository(TEST_DB)
    student = UsersRepository(TEST_DB).get_user_by_email("student@example.com")["id"]
    lab = event_id("Advanced Python Lab")

    assert repo.get_saved_event(student, lab) is None
    first = repo.create_saved_event(student, lab)
    second = repo.create_saved_event(student, lab)
    assert first["id"] == second["id"]


def test_deleting_an_organizer_keeps_their_events(passwords):
    lab = event_id("Advanced Python Lab")
    with get_cursor(TEST_DB) as cur:
        cur.execute("DELETE FROM users WHERE email = 'organizer@example.com';")
        cur.execute("SELECT organizer_id FROM events WHERE id = %s;", (lab,))
        assert cur.fetchone()["organizer_id"] is None


def test_laptop_is_booked_while_one_is_free(passwords):
    repo = EventsRepository(TEST_DB)
    admin = UsersRepository(TEST_DB).get_user_by_email("admin@example.com")["id"]
    lab = event_id("Advanced Python Lab")

    with get_cursor(TEST_DB) as cur:
        cur.execute("UPDATE events SET equipment_count = 5 WHERE id = %s;", (lab,))

    result, row = repo.create_registration_if_seat_free(admin, lab, book_equipment=True)
    assert result == "created_with_equipment"
    assert row is not None
    assert repo.get_equipment_booking(admin, lab) is not None


def test_none_left_gives_created_without_equipment(passwords):
    repo = EventsRepository(TEST_DB)
    users = UsersRepository(TEST_DB)
    admin = users.get_user_by_email("admin@example.com")["id"]
    organizer = users.get_user_by_email("organizer@example.com")["id"]
    lab = event_id("Advanced Python Lab")

    with get_cursor(TEST_DB) as cur:
        cur.execute("UPDATE events SET equipment_count = 1 WHERE id = %s;", (lab,))

    res1, _ = repo.create_registration_if_seat_free(admin, lab, book_equipment=True)
    assert res1 == "created_with_equipment"
    assert repo.get_equipment_booking(admin, lab) is not None

    res2, row2 = repo.create_registration_if_seat_free(organizer, lab, book_equipment=True)
    assert res2 == "created_without_equipment"
    assert row2 is not None
    assert repo.get_registration(organizer, lab) is not None
    assert repo.get_equipment_booking(organizer, lab) is None


def test_cancel_removes_both_rows_and_reports_was_full(passwords):
    repo = EventsRepository(TEST_DB)
    users = UsersRepository(TEST_DB)
    student = users.get_user_by_email("student@example.com")["id"]
    lab = event_id("Advanced Python Lab")

    with get_cursor(TEST_DB) as cur:
        cur.execute("UPDATE events SET seats = 1, equipment_count = 1 WHERE id = %s;", (lab,))
        cur.execute(
            "INSERT INTO equipment_bookings (user_id, event_id) VALUES (%s, %s);",
            (student, lab),
        )

    assert repo.get_registration(student, lab) is not None
    assert repo.get_equipment_booking(student, lab) is not None

    result, was_full = repo.cancel_registration(student, lab)
    assert result == "cancelled"
    assert was_full is True
    assert repo.get_registration(student, lab) is None
    assert repo.get_equipment_booking(student, lab) is None

    # Cancelling again returns missing
    res_missing, was_full_missing = repo.cancel_registration(student, lab)
    assert res_missing == "missing"
    assert was_full_missing is False

    # Cancelling an event that was not full reports was_full = False
    admin = users.get_user_by_email("admin@example.com")["id"]
    with get_cursor(TEST_DB) as cur:
        cur.execute("UPDATE events SET seats = 10 WHERE id = %s;", (lab,))
    repo.create_registration_if_seat_free(admin, lab)
    res_not_full, was_full_not_full = repo.cancel_registration(admin, lab)
    assert res_not_full == "cancelled"
    assert was_full_not_full is False


def test_deleting_a_saved_row(passwords):
    repo = EventsRepository(TEST_DB)
    users = UsersRepository(TEST_DB)
    student = users.get_user_by_email("student@example.com")["id"]
    admin = users.get_user_by_email("admin@example.com")["id"]
    lab = event_id("Advanced Python Lab")

    repo.create_saved_event(student, lab)
    repo.create_saved_event(admin, lab)
    assert repo.get_saved_event(student, lab) is not None
    assert set(repo.get_saver_ids(lab)) == {student, admin}

    assert repo.delete_saved_event(student, lab) is True
    assert repo.get_saved_event(student, lab) is None
    assert repo.delete_saved_event(student, lab) is False

    notifs = repo.create_notifications([admin], lab, "Seat opened up")
    assert len(notifs) == 1
    assert notifs[0]["user_id"] == admin
    assert notifs[0]["message"] == "Seat opened up"


def test_upcoming_events_signed_up_and_saved_flags(passwords):
    repo = EventsRepository(TEST_DB)
    users = UsersRepository(TEST_DB)
    student = users.get_user_by_email("student@example.com")["id"]
    admin = users.get_user_by_email("admin@example.com")["id"]
    lab = event_id("Advanced Python Lab")

    # In seed, student is registered for lab, admin has not registered or saved.
    # Admin saves lab.
    repo.create_saved_event(admin, lab)

    student_events = repo.get_upcoming_published_events(student)
    assert len(student_events) == 1
    assert student_events[0]["signed_up"] is True
    assert student_events[0]["saved"] is False

    admin_events = repo.get_upcoming_published_events(admin)
    assert len(admin_events) == 1
    assert admin_events[0]["signed_up"] is False
    assert admin_events[0]["saved"] is True


def test_upcoming_events_free_equipment_and_no_multiplication(passwords):
    repo = EventsRepository(TEST_DB)
    users = UsersRepository(TEST_DB)
    admin = users.get_user_by_email("admin@example.com")["id"]
    student = users.get_user_by_email("student@example.com")["id"]
    organizer = users.get_user_by_email("organizer@example.com")["id"]
    lab = event_id("Advanced Python Lab")

    # In seed: 20 seats, 10 equipment. Student is registered (no equipment booked).
    upcoming = repo.get_upcoming_published_events()
    assert upcoming[0]["free_seats"] == 19
    assert upcoming[0]["free_equipment"] == 10

    # Add 2 more registrations (total 3: student, admin, organizer)
    repo.create_registration_if_seat_free(admin, lab, book_equipment=False)
    repo.create_registration_if_seat_free(organizer, lab, book_equipment=False)

    # Add 2 equipment bookings (student and admin)
    with get_cursor(TEST_DB) as cur:
        cur.execute(
            """
            INSERT INTO equipment_bookings (user_id, event_id)
            VALUES (%s, %s), (%s, %s);
            """,
            (student, lab, admin, lab),
        )

    # 3 registrations and 2 equipment bookings on the same event.
    # A query that joins registrations with equipment_bookings would produce 3 * 2 = 6 joined rows.
    # With isolated subqueries:
    # 20 seats - 3 registrations = 17 free seats
    # 10 equipment - 2 equipment bookings = 8 free equipment
    upcoming2 = repo.get_upcoming_published_events()
    assert len(upcoming2) == 1
    assert upcoming2[0]["free_seats"] == 20 - 3  # 17
    assert upcoming2[0]["free_equipment"] == 10 - 2  # 8


def test_get_event_with_details(passwords):
    repo = EventsRepository(TEST_DB)
    lab = event_id("Advanced Python Lab")
    users = UsersRepository(TEST_DB)
    organizer = users.get_user_by_email("organizer@example.com")["id"]

    # In seed: student is registered, no equipment booking
    details = repo.get_event_with_details(lab)
    assert details is not None
    assert details["title"] == "Advanced Python Lab"
    assert details["room_name"] == "Room 101"
    assert details["organizer_id"] == organizer
    assert details["status"] == "published"
    assert details["seats"] == 20
    assert details["equipment_count"] == 10
    assert details["free_seats"] == 19
    assert details["free_equipment"] == 10
    assert details["start_time"] is not None
    assert details["duration_minutes"] == 90
    assert details["reservation_open"] is not None
    assert details["reservation_close"] is not None

    # Unknown event returns None
    assert repo.get_event_with_details(999999) is None

    # Draft event returns details including organizer_id and room_name
    robotics = event_id("Draft Robotics Workshop")
    draft_details = repo.get_event_with_details(robotics)
    assert draft_details is not None
    assert draft_details["title"] == "Draft Robotics Workshop"
    assert draft_details["status"] == "draft"
    assert draft_details["organizer_id"] == organizer
    assert draft_details["room_name"] == "Lab 202"
    assert draft_details["free_seats"] == 15
    assert draft_details["free_equipment"] == 15


def test_get_user_reservations(passwords):
    repo = EventsRepository(TEST_DB)
    users = UsersRepository(TEST_DB)
    student = users.get_user_by_email("student@example.com")["id"]
    admin = users.get_user_by_email("admin@example.com")["id"]
    lab = event_id("Advanced Python Lab")

    # In seed: student has 1 registration for lab with has_equipment = False
    res = repo.get_user_reservations(student)
    assert len(res) == 1
    assert res[0]["event_id"] == lab
    assert res[0]["title"] == "Advanced Python Lab"
    assert res[0]["room_name"] == "Room 101"
    assert res[0]["duration_minutes"] == 90
    assert res[0]["has_equipment"] is False

    # Admin signs up with equipment
    repo.create_registration_if_seat_free(admin, lab, book_equipment=True)
    admin_res = repo.get_user_reservations(admin)
    assert len(admin_res) == 1
    assert admin_res[0]["event_id"] == lab
    assert admin_res[0]["has_equipment"] is True

    # User with no reservations
    organizer = users.get_user_by_email("organizer@example.com")["id"]
    assert repo.get_user_reservations(organizer) == []


def test_get_free_rooms(passwords):
    repo = EventsRepository(TEST_DB)
    users = UsersRepository(TEST_DB)
    organizer = users.get_user_by_email("organizer@example.com")["id"]

    # Get the start times of the seeded events
    with get_cursor(TEST_DB) as cur:
        cur.execute("SELECT id, start_time, duration_minutes, room_id FROM events WHERE title = 'Advanced Python Lab';")
        lab = cur.fetchone()
        cur.execute("SELECT id, start_time, duration_minutes, room_id FROM events WHERE title = 'Draft Robotics Workshop';")
        robotics = cur.fetchone()

    lab_start = lab["start_time"]
    lab_end = lab_start + timedelta(minutes=lab["duration_minutes"])

    # The event being edited does not block its own room
    own = repo.get_free_rooms(lab_start + timedelta(minutes=10), lab_start + timedelta(minutes=30), exclude_event_id=lab["id"])
    assert "Room 101" in [r["name"] for r in own]

    # 1. During the lab, Room 101 (published) and Lab 202 (draft) both overlap and block
    free = repo.get_free_rooms(lab_start + timedelta(minutes=10), lab_start + timedelta(minutes=30))
    free_names = [r["name"] for r in free]
    assert "Room 101" not in free_names
    assert "Lab 202" not in free_names

    # 2. After Room 101 ends, but while Lab 202 (120 mins) is still running:
    # Overlap is half-open, so Room 101 (ends at lab_end) is FREE for a window starting exactly at lab_end
    free_after_lab = repo.get_free_rooms(lab_end, lab_end + timedelta(minutes=20))
    free_after_names = [r["name"] for r in free_after_lab]
    assert "Room 101" in free_after_names
    assert "Lab 202" not in free_after_names

    # 3. Before the lab starts: requested window ends exactly at lab_start
    free_before = repo.get_free_rooms(lab_start - timedelta(minutes=60), lab_start)
    assert {r["name"] for r in free_before} == {"Room 101", "Lab 202"}

    # 4. Cancelled events do not block rooms:
    future_start = lab_start + timedelta(days=7)
    with get_cursor(TEST_DB) as cur:
        cur.execute(
            """
            INSERT INTO events (title, room_id, organizer_id, start_time, duration_minutes, seats, status)
            VALUES ('Cancelled Event', %s, %s, %s, 60, 10, 'cancelled');
            """,
            (lab["room_id"], organizer, future_start),
        )
    free_during_cancelled = repo.get_free_rooms(future_start, future_start + timedelta(minutes=60))
    assert "Room 101" in [r["name"] for r in free_during_cancelled]


def test_get_room_names(passwords):
    repo = EventsRepository(TEST_DB)
    rooms = repo.get_room_names()
    assert rooms == ["Lab 202", "Room 101"]




# ---- Slice 3 primitives: transactions, room locking, overlap, capacity ----


def room_ids():
    with get_cursor(TEST_DB) as cur:
        cur.execute("SELECT id, name FROM rooms;")
        by_name = {row["name"]: row["id"] for row in cur.fetchall()}
    return by_name["Room 101"], by_name["Lab 202"]


def user_id(email):
    return UsersRepository(TEST_DB).get_user_by_email(email)["id"]


def base_time():
    return datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=30)


def new_event(room_id, title, start, duration=60, seats=10, equipment=5, status="published"):
    with transaction(TEST_DB):
        return EventsRepository(TEST_DB).insert_event(
            user_id("organizer@example.com"), room_id, title, None, start,
            duration, seats, equipment, None, None, status,
        )


def count_events(title):
    with get_cursor(TEST_DB) as cur:
        cur.execute("SELECT COUNT(*) AS n FROM events WHERE title = %s;", (title,))
        return cur.fetchone()["n"]


def test_lock_primitives_refuse_to_run_outside_a_transaction(passwords):
    room_101, _ = room_ids()
    with pytest.raises(RuntimeError, match="lock_event_for_update called outside a transaction"):
        EventsRepository(TEST_DB).lock_event_for_update(1)
    with pytest.raises(RuntimeError, match="lock_rooms_for_update called outside a transaction"):
        RoomsRepository(TEST_DB).lock_rooms_for_update([room_101])


def test_get_room_and_update_room_defaults(passwords):
    rooms = RoomsRepository(TEST_DB)
    room_101, _ = room_ids()
    room = rooms.get_room(room_101)
    assert room["name"] == "Room 101"
    assert rooms.get_room(999999) is None

    with transaction(TEST_DB):
        rooms.lock_rooms_for_update([room_101])
        updated = rooms.update_room_defaults(room_101, 25, 12)
    assert (updated["default_seats"], updated["default_equipment"]) == (25, 12)
    assert rooms.get_room(room_101)["default_seats"] == 25
    assert rooms.update_room_defaults(999999, 1, 1) is None


def test_insert_lock_and_update_event(passwords):
    repo = EventsRepository(TEST_DB)
    room_101, _ = room_ids()
    created = new_event(room_101, "New Test Lab", base_time(), duration=90, seats=20, equipment=5, status="draft")
    assert created["status"] == "draft"
    assert created["seats"] == 20

    with transaction(TEST_DB):
        locked = repo.lock_event_for_update(created["id"])
        assert locked["title"] == "New Test Lab"
        assert repo.lock_event_for_update(999999) is None
        updated = repo.update_event(created["id"], {"title": "Updated Lab", "seats": 8})
    assert (updated["title"], updated["seats"]) == ("Updated Lab", 8)
    assert repo.get_event(created["id"])["title"] == "Updated Lab"


def test_update_event_refuses_unknown_columns_and_empty_updates(passwords):
    repo = EventsRepository(TEST_DB)
    room_101, _ = room_ids()
    created = new_event(room_101, "Guarded Lab", base_time())
    with transaction(TEST_DB):
        with pytest.raises(ValueError, match="cannot set: id, organizer_id"):
            repo.update_event(created["id"], {"organizer_id": 1, "id": 5})
        with pytest.raises(ValueError, match="cannot set: title = 'x'; --"):
            repo.update_event(created["id"], {"title = 'x'; --": "y"})
        with pytest.raises(ValueError, match="at least one field"):
            repo.update_event(created["id"], {})


def test_check_room_overlap_rules(passwords):
    repo = EventsRepository(TEST_DB)
    room_101, lab_202 = room_ids()
    start = base_time()
    draft = new_event(room_101, "Held by draft", start, duration=120, status="draft")

    # Any overlap with a draft counts, in the same room only
    assert repo.check_room_overlap(room_101, start + timedelta(minutes=60), 120) is True
    assert repo.check_room_overlap(room_101, start - timedelta(minutes=30), 60) is True
    assert repo.check_room_overlap(lab_202, start, 120) is False
    # Touching ends do not overlap (half-open ranges)
    assert repo.check_room_overlap(room_101, start + timedelta(minutes=120), 60) is False
    assert repo.check_room_overlap(room_101, start - timedelta(minutes=60), 60) is False
    # An event does not overlap itself when it is excluded
    assert repo.check_room_overlap(room_101, start, 120, exclude_event_id=draft["id"]) is False

    with transaction(TEST_DB):
        repo.update_event(draft["id"], {"status": "published"})
    assert repo.check_room_overlap(room_101, start, 30) is True

    with transaction(TEST_DB):
        repo.update_event(draft["id"], {"status": "cancelled"})
    assert repo.check_room_overlap(room_101, start, 120) is False


def test_get_organizer_events_lists_all_statuses(passwords):
    repo = EventsRepository(TEST_DB)
    room_101, lab_202 = room_ids()
    start = base_time()
    new_event(room_101, "Mine draft", start, status="draft")
    new_event(lab_202, "Mine cancelled", start, status="cancelled")
    titles = {e["title"]: e["status"] for e in repo.get_organizer_events(user_id("organizer@example.com"))}
    assert titles["Mine draft"] == "draft"
    assert titles["Mine cancelled"] == "cancelled"
    assert titles["Advanced Python Lab"] == "published"
    assert repo.get_organizer_events(user_id("student@example.com")) == []


def test_latest_rows_come_newest_first_with_id_as_tie_break(passwords):
    repo = EventsRepository(TEST_DB)
    room_101, _ = room_ids()
    event = new_event(room_101, "Ordered Lab", base_time(), seats=10, equipment=5)["id"]
    student, admin, organizer, blocked = (
        user_id("student@example.com"),
        user_id("admin@example.com"),
        user_id("organizer@example.com"),
        user_id("blocked@example.com"),
    )
    t0 = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
    # Insert order differs from created_at order; blocked ties with admin and has the higher id
    rows = [(student, t0), (admin, t0 + timedelta(hours=2)), (organizer, t0 + timedelta(hours=1)), (blocked, t0 + timedelta(hours=2))]
    with get_cursor(TEST_DB) as cur:
        for uid, created in rows:
            cur.execute("INSERT INTO registrations (user_id, event_id, created_at) VALUES (%s, %s, %s);", (uid, event, created))
            cur.execute("INSERT INTO equipment_bookings (user_id, event_id, created_at) VALUES (%s, %s, %s);", (uid, event, created))

    expected = [blocked, admin, organizer, student]
    assert [r["user_id"] for r in repo.list_registrations(event)] == expected
    assert [r["user_id"] for r in repo.list_equipment_bookings(event)] == expected
    assert [r["user_id"] for r in repo.get_latest_registrations(event, 2)] == [blocked, admin]
    assert [r["user_id"] for r in repo.get_latest_equipment_bookings(event, 3)] == [blocked, admin, organizer]
    assert repo.get_latest_registrations(event, 0) == []

    # Deleting by id removes exactly the chosen rows
    latest_regs = repo.get_latest_registrations(event, 2)
    repo.delete_registrations_by_ids([r["id"] for r in latest_regs])
    assert [r["user_id"] for r in repo.list_registrations(event)] == [organizer, student]
    assert len(repo.list_equipment_bookings(event)) == 4
    latest_eq = repo.get_latest_equipment_bookings(event, 1)
    repo.delete_equipment_bookings_by_ids([r["id"] for r in latest_eq])
    assert [r["user_id"] for r in repo.list_equipment_bookings(event)] == [admin, organizer, student]
    repo.delete_registrations_by_ids([])
    repo.delete_equipment_bookings_by_ids([])

    # Deleting everything of one event
    repo.delete_registrations_for_event(event)
    repo.delete_equipment_bookings_for_event(event)
    assert repo.list_registrations(event) == []
    assert repo.list_equipment_bookings(event) == []


def test_notifications_are_read_newest_first(passwords):
    repo = EventsRepository(TEST_DB)
    student = user_id("student@example.com")
    lab = event_id("Advanced Python Lab")
    repo.create_notifications([student], lab, "first")
    repo.create_notifications([student], lab, "second")
    assert [n["message"] for n in repo.get_user_notifications(student)] == ["second", "first"]
    assert repo.get_user_notifications(user_id("admin@example.com")) == []


def test_transaction_rolls_back_everything_when_the_block_raises(passwords):
    repo = EventsRepository(TEST_DB)
    room_101, _ = room_ids()
    with pytest.raises(RuntimeError, match="boom"):
        with transaction(TEST_DB):
            repo.insert_event(user_id("organizer@example.com"), room_101, "Rolled back", None, base_time(), 60, 5, 0, None, None, "draft")
            repo.create_notifications([user_id("student@example.com")], None, "never stored")
            raise RuntimeError("boom")
    assert count_events("Rolled back") == 0
    assert repo.get_user_notifications(user_id("student@example.com")) == []


def test_transaction_commits_when_the_block_succeeds(passwords):
    room_101, _ = room_ids()
    new_event(room_101, "Committed", base_time())
    assert count_events("Committed") == 1


def test_nested_transaction_joins_the_outer_one(passwords):
    repo = EventsRepository(TEST_DB)
    room_101, lab_202 = room_ids()
    organizer = user_id("organizer@example.com")
    with transaction(TEST_DB):
        with transaction(TEST_DB):
            repo.insert_event(organizer, room_101, "Inner", None, base_time(), 60, 5, 0, None, None, "draft")
        # The inner block ended, but nothing is committed yet: the outer one is still open
        repo.insert_event(organizer, lab_202, "Outer", None, base_time(), 60, 5, 0, None, None, "draft")
    assert (count_events("Inner"), count_events("Outer")) == (1, 1)

    with pytest.raises(RuntimeError):
        with transaction(TEST_DB):
            with transaction(TEST_DB):
                repo.insert_event(organizer, room_101, "Inner gone", None, base_time() + timedelta(days=1), 60, 5, 0, None, None, "draft")
            raise RuntimeError("outer fails after inner finished")
    assert count_events("Inner gone") == 0


# ---- Concurrency: the pattern the service will follow ----


def run_together(workers, timeout=10):
    """Start every worker at the same moment and fail if any is still running (a deadlock)."""
    barrier = threading.Barrier(len(workers))
    results = []

    def run(worker):
        try:
            barrier.wait(timeout=5)
            results.append(worker())
        except Exception as e:  # the assertion below shows what went wrong
            results.append(("error", repr(e)))

    threads = [threading.Thread(target=run, args=(w,)) for w in workers]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=timeout)
    assert not any(t.is_alive() for t in threads), "a worker is still running: deadlock?"
    return results


def move_event(event_id, target_room, new_start=None):
    """Lock order of the service: the event row first, then the rooms in ascending id."""
    events, rooms = EventsRepository(TEST_DB), RoomsRepository(TEST_DB)
    with transaction(TEST_DB):
        event = events.lock_event_for_update(event_id)
        rooms.lock_rooms_for_update([event["room_id"], target_room])
        start = new_start or event["start_time"]
        if events.check_room_overlap(target_room, start, event["duration_minutes"], exclude_event_id=event_id):
            return "overlap"
        events.update_event(event_id, {"room_id": target_room, "start_time": start})
        return "moved"


def test_concurrent_overlapping_creates_exactly_one_wins(passwords):
    """lock_rooms_for_update + check_room_overlap + insert_event in one transaction is
    the pattern the service will follow: locking the room serialises the two creates."""
    room_101, _ = room_ids()
    start = base_time()
    organizer = user_id("organizer@example.com")

    def create():
        events, rooms = EventsRepository(TEST_DB), RoomsRepository(TEST_DB)
        with transaction(TEST_DB):
            rooms.lock_rooms_for_update([room_101])
            if events.check_room_overlap(room_101, start, 60):
                return "overlap"
            events.insert_event(organizer, room_101, "Concurrent Lab", None, start, 60, 10, 5, None, None, "published")
            return "created"

    results = run_together([create, create])
    assert sorted(results) == ["created", "overlap"]
    assert count_events("Concurrent Lab") == 1


def test_concurrent_moves_into_the_same_occupied_slot_exactly_one_wins(passwords):
    room_101, lab_202 = room_ids()
    start = base_time()
    first = new_event(room_101, "Mover one", start)["id"]
    second = new_event(room_101, "Mover two", start + timedelta(hours=3))["id"]
    target_start = start + timedelta(days=1)

    results = run_together([
        lambda: move_event(first, lab_202, target_start),
        lambda: move_event(second, lab_202, target_start),
    ])
    assert sorted(results) == ["moved", "overlap"]


def test_concurrent_opposite_room_moves_both_succeed_without_deadlock(passwords):
    room_101, lab_202 = room_ids()
    start = base_time()
    in_101 = new_event(room_101, "Goes to 202", start)["id"]
    in_202 = new_event(lab_202, "Goes to 101", start + timedelta(hours=3))["id"]

    results = run_together([
        lambda: move_event(in_101, lab_202),
        lambda: move_event(in_202, room_101),
    ])
    assert results == ["moved", "moved"]
    events = EventsRepository(TEST_DB)
    assert events.get_event_with_details(in_101)["room_id"] == lab_202
    assert events.get_event_with_details(in_202)["room_id"] == room_101


# ---- Slice 4: accounts ----


def test_list_users_has_no_password_hash_and_counts_active_events(passwords):
    users = {u["email"]: u for u in UsersRepository(TEST_DB).list_users()}
    assert set(users) == {"admin@example.com", "organizer@example.com", "student@example.com", "blocked@example.com"}
    assert all("password_hash" not in u for u in users.values())
    assert users["blocked@example.com"]["is_blocked"] is True
    assert users["admin@example.com"]["has_google"] is False
    assert users["organizer@example.com"]["active_events"] == 2  # the lab and the draft workshop; the old Linux lab has ended
    assert users["student@example.com"]["active_events"] == 0

    room_101, _ = room_ids()
    new_event(room_101, "Cancelled one", base_time(), status="cancelled")
    new_event(room_101, "Finished one", base_time() - timedelta(days=90), status="published")  # started and ended long ago
    assert {u["email"]: u["active_events"] for u in UsersRepository(TEST_DB).list_users()}["organizer@example.com"] == 2
    ended = EventsRepository(TEST_DB).list_active_events_of_organizer(user_id("organizer@example.com"))
    assert len(ended) == 2


def test_user_locks_need_a_transaction_and_return_the_rows(passwords):
    users = UsersRepository(TEST_DB)
    with pytest.raises(RuntimeError, match="lock_admins_for_update called outside a transaction"):
        users.lock_admins_for_update()
    with pytest.raises(RuntimeError, match="lock_user_for_update called outside a transaction"):
        users.lock_user_for_update(1)
    with transaction(TEST_DB):
        assert [a["email"] for a in users.lock_admins_for_update()] == ["admin@example.com"]
        assert users.lock_user_for_update(user_id("student@example.com"))["role"] == "user"
        assert users.lock_user_for_update(999999) is None


def test_update_user_changes_role_and_blocked_and_refuses_other_columns(passwords):
    users = UsersRepository(TEST_DB)
    student = user_id("student@example.com")
    updated = users.update_user(student, {"role": "organizer", "is_blocked": True})
    assert (updated["role"], updated["is_blocked"]) == ("organizer", True)
    assert "password_hash" not in updated
    assert users.get_user_by_id(student)["role"] == "organizer"
    with pytest.raises(ValueError, match="cannot set: password_hash"):
        users.update_user(student, {"password_hash": "x"})
    with pytest.raises(ValueError, match="at least one field"):
        users.update_user(student, {})
    with pytest.raises(psycopg.errors.CheckViolation):
        users.update_user(student, {"role": "superuser"})


def test_delete_user_removes_the_account_and_keeps_the_organizers_events(passwords):
    users = UsersRepository(TEST_DB)
    organizer = user_id("organizer@example.com")
    assert users.delete_user(organizer) is True
    assert users.delete_user(organizer) is False
    assert users.get_user_by_id(organizer) is None
    assert EventsRepository(TEST_DB).get_event(event_id("Advanced Python Lab")) is not None


def test_a_users_registrations_and_organizers_active_events_are_listed(passwords):
    repo = EventsRepository(TEST_DB)
    student, admin = user_id("student@example.com"), user_id("admin@example.com")
    lab = event_id("Advanced Python Lab")
    room_101, lab_202 = room_ids()
    other = new_event(lab_202, "Second lab", base_time())["id"]
    with get_cursor(TEST_DB) as cur:
        cur.execute("INSERT INTO registrations (user_id, event_id) VALUES (%s, %s);", (student, other))
        cur.execute("INSERT INTO equipment_bookings (user_id, event_id) VALUES (%s, %s);", (student, other))

    assert [r["event_id"] for r in repo.list_user_registrations(student)] == sorted([lab, other])
    assert [b["event_id"] for b in repo.list_user_equipment_bookings(student)] == [other]
    assert repo.list_user_registrations(admin) == []

    organizer = user_id("organizer@example.com")
    ids = [e["id"] for e in repo.list_active_events_of_organizer(organizer)]
    assert ids == sorted(ids) and lab in ids and other in ids and len(ids) == 3
    new_event(room_101, "Done", base_time() + timedelta(days=3), status="cancelled")
    assert len(repo.list_active_events_of_organizer(organizer)) == 3


def test_list_rooms_gives_every_room_with_its_defaults(passwords):
    rooms = RoomsRepository(TEST_DB).list_rooms()
    assert [r["name"] for r in rooms] == ["Lab 202", "Room 101"]
    assert all(r["default_seats"] >= 0 for r in rooms)


# ---- Slice 5: watchers, "reservation is open", announcements, deleting events ----


def test_equipment_watchers_are_added_once_removed_and_popped_oldest_first(passwords):
    repo = EventsRepository(TEST_DB)
    lab = event_id("Advanced Python Lab")
    student, admin = user_id("student@example.com"), user_id("admin@example.com")
    repo.add_equipment_watcher(admin, lab)
    repo.add_equipment_watcher(student, lab)
    repo.add_equipment_watcher(admin, lab)  # asking twice keeps one row
    assert repo.remove_equipment_watcher(user_id("organizer@example.com"), lab) is False
    assert repo.pop_equipment_watchers(lab) == [admin, student]
    assert repo.pop_equipment_watchers(lab) == []  # taken off the list, so told once
    repo.add_equipment_watcher(student, lab)
    assert repo.remove_equipment_watcher(student, lab) is True
    assert repo.pop_equipment_watchers(lab) == []


def test_saved_events_not_announced_need_a_transaction_and_are_marked_once(passwords):
    repo = EventsRepository(TEST_DB)
    student = user_id("student@example.com")
    lab = event_id("Advanced Python Lab")
    with pytest.raises(RuntimeError, match="lock_saved_events_not_announced called outside a transaction"):
        repo.lock_saved_events_not_announced(student)
    repo.create_saved_event(student, lab)

    with transaction(TEST_DB):
        rows = repo.lock_saved_events_not_announced(student)
        assert [(r["event_id"], r["title"], r["status"]) for r in rows] == [(lab, "Advanced Python Lab", "published")]
        assert rows[0]["reservation_open"] is not None and rows[0]["start_time"] is not None
        repo.mark_open_notified([r["saved_id"] for r in rows])
        repo.mark_open_notified([])
    with transaction(TEST_DB):
        assert repo.lock_saved_events_not_announced(student) == []


def test_two_page_loads_at_once_send_the_open_message_once(passwords):
    """A second load waits for the first one's lock, then finds the row already marked."""
    from src.services.event_management import EventManagementService

    events, rooms = EventsRepository(TEST_DB), RoomsRepository(TEST_DB)
    student = user_id("student@example.com")
    lab = event_id("Advanced Python Lab")
    events.create_saved_event(student, lab)
    with get_cursor(TEST_DB) as cur:
        cur.execute("UPDATE events SET reservation_open = NOW() - interval '1 minute' WHERE id = %s;", (lab,))

    def load():
        return len(EventManagementService(EventsRepository(TEST_DB), RoomsRepository(TEST_DB)).get_user_notifications({"id": student}))

    results = run_together([load, load, load])
    assert sorted(results) == [1, 1, 1]
    assert len(events.get_user_notifications(student)) == 1


def test_announcements_are_published_events_that_have_not_started_newest_first(passwords):
    repo = EventsRepository(TEST_DB)
    room_101, lab_202 = room_ids()
    start = base_time()
    first = new_event(room_101, "Announce A", start)["id"]
    second = new_event(lab_202, "Announce B", start)["id"]
    draft = new_event(room_101, "Announce draft", start + timedelta(days=1), status="draft")["id"]
    now = datetime.now(timezone.utc)
    with transaction(TEST_DB):
        repo.update_event(first, {"published_at": now - timedelta(minutes=10)})
        repo.update_event(second, {"published_at": now - timedelta(minutes=5)})

    titles = [a["title"] for a in repo.get_announcements(now) if a["title"].startswith("Announce")]
    assert titles == ["Announce B", "Announce A"]  # the seeded lab has no published_at and is left out of the check
    assert all(a["room_name"] for a in repo.get_announcements(now))

    with transaction(TEST_DB):
        repo.update_event(first, {"start_time": now - timedelta(minutes=1)})
    assert "Announce A" not in [a["title"] for a in repo.get_announcements(now)]
    assert draft  # created, but never announced


def test_deleting_an_event_keeps_its_notifications_and_removes_the_rest(passwords):
    repo = EventsRepository(TEST_DB)
    student = user_id("student@example.com")
    lab = event_id("Advanced Python Lab")
    repo.add_equipment_watcher(student, lab)
    repo.create_saved_event(user_id("admin@example.com"), lab)
    repo.create_notifications([student], lab, "The event Advanced Python Lab on 1 Mar 2027 at 12:00 has been deleted")

    assert repo.delete_event(lab) is True
    assert repo.delete_event(lab) is False

    assert repo.get_event(lab) is None
    assert repo.list_registrations(lab) == []
    notes = repo.get_user_notifications(student)
    assert [(n["event_id"], n["message"]) for n in notes] == [
        (None, "The event Advanced Python Lab on 1 Mar 2027 at 12:00 has been deleted"),
    ]
    with get_cursor(TEST_DB) as cur:
        cur.execute("SELECT COUNT(*) AS n FROM equipment_watchers;")
        assert cur.fetchone()["n"] == 0


def test_list_all_events_has_the_room_and_the_organizer(passwords):
    events = EventsRepository(TEST_DB).list_all_events()
    lab = next(e for e in events if e["title"] == "Advanced Python Lab")
    assert (lab["room_name"], lab["organizer_email"]) == ("Room 101", "organizer@example.com")
    UsersRepository(TEST_DB).delete_user(user_id("organizer@example.com"))
    assert all(e["organizer_email"] is None for e in EventsRepository(TEST_DB).list_all_events())


def test_get_event_returns_the_organizer(passwords):
    lab = event_id("Advanced Python Lab")
    assert EventsRepository(TEST_DB).get_event(lab)["organizer_id"] == user_id("organizer@example.com")


def test_rooms_are_created_renamed_and_deleted(passwords):
    rooms = RoomsRepository(TEST_DB)
    room = rooms.create_room("Lab 303", 8, 2)
    assert rooms.get_room(room["id"]) == room
    assert rooms.create_room("Lab 303", 1, 1) is None
    assert rooms.update_room_defaults(room["id"], 9, 1)["name"] == "Lab 303"
    assert rooms.update_room_defaults(room["id"], 9, 1, "Lab 304")["name"] == "Lab 304"
    assert rooms.update_room_defaults(room["id"], 9, 1, "Room 101") == "name_taken"
    assert rooms.room_has_events(room["id"]) is False
    assert rooms.room_has_events(room_ids()[0]) is True
    rooms.delete_room(room["id"])
    assert rooms.get_room(room["id"]) is None


def test_ping_answers_for_a_live_database_and_raises_for_an_unreachable_one(passwords):
    assert ping(TEST_DB) is None
    with pytest.raises(psycopg.OperationalError):
        ping("postgresql://nobody@127.0.0.1:1/nothing", timeout_seconds=2)
