"""Data-layer tests against a real PostgreSQL database.

They run only when TEST_DATABASE_URL is set, and they wipe that database before
every test, so it must never point at the development or the deployed database.
"""
import os
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from src.data.db import get_cursor
from src.data.events import EventsRepository
from src.data.migrate import migrate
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
