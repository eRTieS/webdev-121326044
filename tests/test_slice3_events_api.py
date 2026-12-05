"""Slice 3 over HTTP: the real services on in-memory fakes, signed in through the real routes."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from src.main import app
from src.routes.auth import COOKIE_NAME, get_auth_service
from src.routes.events import get_event_management_service, get_events_service
from src.services.auth import AuthService, hash_password
from src.services.event_management import EventManagementService
from src.services.events import EventsService
from tests.test_auth_service import FakeUsersRepository
from tests.test_event_management_service import START, FakeRepo, FakeRooms

PASSWORD = "Password123!"
BUSY = "This room is already booked at that time"


class World:
    def __init__(self):
        users = FakeUsersRepository()
        self.auth = AuthService(users, session_secret="test-secret", default_iterations=1000)
        pwd = hash_password(PASSWORD, iterations=1000)
        self.ids = {}
        for name, role, blocked in [
            ("admin", "admin", False), ("organizer", "organizer", False),
            ("other", "organizer", False), ("student", "user", False),
            ("blocked", "organizer", True),
        ]:
            self.ids[name] = users.create_user(f"{name}@tu-sofia.bg", pwd, role=role, is_blocked=blocked)["id"]
        self.repo = FakeRepo()
        self.rooms = FakeRooms(self.repo)
        app.dependency_overrides[get_auth_service] = lambda: self.auth
        app.dependency_overrides[get_events_service] = lambda: EventsService(self.repo)
        app.dependency_overrides[get_event_management_service] = lambda: EventManagementService(self.repo, self.rooms)

    def client(self, name=None):
        client = TestClient(app)
        if name:
            resp = client.post("/api/auth/login", json={"email": f"{name}@tu-sofia.bg", "password": PASSWORD})
            assert resp.status_code == 200
            client.cookies.set(COOKIE_NAME, resp.cookies[COOKIE_NAME])
        return client


@pytest.fixture
def world():
    return World()


def event_body(**overrides):
    body = {"title": "Python Lab", "room_id": 1, "start_time": START.isoformat(), "duration_minutes": 120}
    body.update(overrides)
    return body


def test_every_new_route_needs_a_signed_in_user(world):
    client = world.client()
    for method, url in [
        ("post", "/api/events"), ("get", "/api/events/mine"), ("get", "/api/events/1"),
        ("patch", "/api/events/1"), ("post", "/api/events/1/publish"), ("post", "/api/events/1/cancel"),
        ("patch", "/api/rooms/1"), ("get", "/api/rooms/free?start_time=2027-03-01T10:00:00Z&duration_minutes=60"),
        ("get", "/api/notifications"),
    ]:
        assert getattr(client, method)(url).status_code == 401, url


def test_AC_19_a_booked_slot_is_a_409_with_the_message_and_stores_nothing(world):
    """AC-19: a booked slot is a 409 with the message and stores nothing."""
    world.repo.add_event(event_id=1, room_id=1, start=START + timedelta(hours=1), duration=120)
    resp = world.client("organizer").post("/api/events", json=event_body())
    assert resp.status_code == 409
    assert resp.json()["detail"] == BUSY
    assert list(world.repo.events) == [1]


def test_AC_22_a_new_event_keeps_its_own_numbers_and_the_room_its_defaults(world):
    """AC-22: a new event keeps its own numbers and the room its defaults."""
    resp = world.client("organizer").post("/api/events", json=event_body(seats=25, equipment_count=15))
    assert resp.status_code == 201
    assert (resp.json()["seats"], resp.json()["equipment_count"]) == (25, 15)
    assert world.rooms.rooms[1]["default_seats"] == 20


def test_AC_27_a_new_event_is_a_draft_listed_in_the_profile_and_hidden_from_users(world):
    """AC-27: a new event is a draft listed in the profile and hidden from users."""
    organizer = world.client("organizer")
    created = organizer.post("/api/events", json=event_body()).json()
    assert created["status"] == "draft"

    mine = organizer.get("/api/events/mine")
    assert [(e["id"], e["status"]) for e in mine.json()] == [(created["id"], "draft")]
    assert world.client("other").post("/api/events", json=event_body(title="Mine")).status_code == 409
    assert world.client("student").get(f"/api/events/{created['id']}").status_code == 404
    assert world.client("other").get(f"/api/events/{created['id']}").status_code == 404
    assert organizer.get(f"/api/events/{created['id']}").status_code == 200
    assert world.client("admin").get(f"/api/events/{created['id']}").status_code == 200
    assert world.client("student").get("/api/events/mine").status_code == 403


def test_a_time_without_a_zone_is_read_as_sofia_time(world):
    resp = world.client("organizer").post("/api/events", json=event_body(start_time="2027-03-01T12:00:00"))
    assert resp.status_code == 201
    assert world.repo.events[resp.json()["id"]]["start_time"] == START  # 12:00 in Sofia is 10:00 UTC


def test_bad_input_is_a_422_from_the_service_or_from_the_request_model(world):
    organizer = world.client("organizer")
    resp = organizer.post("/api/events", json=event_body(duration_minutes=0))
    assert resp.status_code == 422
    assert resp.json()["detail"] == "Duration must be greater than zero"
    assert organizer.post("/api/events", json={"title": "No room"}).status_code == 422
    assert organizer.post("/api/events", json=event_body(room_id=99)).status_code == 404
    assert world.repo.events == {}


def test_students_and_blocked_organizers_cannot_create_events(world):
    assert world.client("student").post("/api/events", json=event_body()).status_code == 403
    assert world.client("blocked").post("/api/events", json=event_body()).status_code == 403
    assert world.repo.events == {}


def test_AC_20_and_AC_21_moving_into_a_booked_slot_is_a_409_and_changes_nothing(world):
    """AC-20 and AC-21: moving into a booked slot is a 409 and changes nothing."""
    world.repo.add_event(event_id=1, room_id=1, start=START)
    world.repo.add_event(event_id=2, room_id=2, start=START, organizer_id=world.ids["organizer"])
    organizer = world.client("organizer")

    by_room = organizer.patch("/api/events/2", json={"room_id": 1})
    world.repo.add_event(event_id=3, room_id=2, start=START + timedelta(hours=5), organizer_id=world.ids["organizer"])
    by_time = organizer.patch("/api/events/3", json={"start_time": START.isoformat()})

    assert (by_room.status_code, by_room.json()["detail"]) == (409, BUSY)
    assert (by_time.status_code, by_time.json()["detail"]) == (409, BUSY)
    assert world.repo.events[2]["room_id"] == 2
    assert world.repo.events[3]["start_time"] == START + timedelta(hours=5)


def test_AC_23_an_organizer_cannot_change_room_defaults_but_an_admin_can(world):
    """AC-23: an organizer cannot change room defaults but an admin can."""
    body = {"default_seats": 30, "default_equipment": 15}
    assert world.client("organizer").patch("/api/rooms/1", json=body).status_code == 403
    assert world.client("student").patch("/api/rooms/1", json=body).status_code == 403
    assert world.rooms.rooms[1]["default_seats"] == 20

    resp = world.client("admin").patch("/api/rooms/1", json=body)
    assert resp.status_code == 200
    assert resp.json()["default_seats"] == 30
    assert world.client("admin").patch("/api/rooms/99", json=body).status_code == 404
    assert world.client("admin").patch("/api/rooms/1", json={"default_seats": -1, "default_equipment": 0}).status_code == 422


def test_AC_24_lowering_seats_over_http_removes_the_latest_and_they_see_it_in_their_notifications(world):
    """AC-24: lowering seats over http removes the latest and they see it in their notifications."""
    world.repo.add_event(seats=3, equipment=1, organizer_id=world.ids["organizer"])
    for user in (world.ids["admin"], world.ids["other"], world.ids["student"]):
        world.repo.register(1, user)

    resp = world.client("organizer").patch("/api/events/1", json={"seats": 2})

    assert resp.status_code == 200 and resp.json()["seats"] == 2
    assert world.repo.users_with_seat(1) == [world.ids["admin"], world.ids["other"]]
    mine = world.client("student").get("/api/notifications")
    assert [n for n in mine.json()] == [
        "Your reservation for Lab on 1 Mar 2027 at 12:00 was removed because capacity was reduced"
    ]
    assert world.client("admin").get("/api/notifications").json() == []


def test_AC_28_other_organizers_are_refused_and_an_admin_can_change_the_time(world):
    """AC-28: other organizers are refused and an admin can change the time."""
    world.repo.add_event(event_id=1, organizer_id=world.ids["organizer"])
    other = world.client("other")
    new_time = START + timedelta(days=1)

    assert other.patch("/api/events/1", json={"start_time": new_time.isoformat()}).status_code == 403
    assert other.post("/api/events/1/cancel").status_code == 403
    assert other.post("/api/events/1/publish").status_code == 403
    assert world.repo.events[1]["start_time"] == START and world.repo.events[1]["status"] == "published"

    admin = world.client("admin")
    assert admin.patch("/api/events/1", json={"start_time": new_time.isoformat()}).status_code == 200
    assert admin.get("/api/events/1").json()["start_time"].startswith("2027-03-02T10:00:00")


def test_publish_and_cancel_follow_the_status_rules(world):
    organizer = world.client("organizer")
    event_id = organizer.post("/api/events", json=event_body()).json()["id"]

    assert organizer.post(f"/api/events/{event_id}/publish").json()["status"] == "published"
    assert organizer.post(f"/api/events/{event_id}/publish").status_code == 409
    assert organizer.post(f"/api/events/{event_id}/cancel").json()["status"] == "cancelled"
    assert organizer.post(f"/api/events/{event_id}/cancel").status_code == 409
    assert organizer.patch(f"/api/events/{event_id}", json={"title": "x"}).status_code == 409
    assert organizer.post("/api/events/99/publish").status_code == 404


def test_the_status_cannot_be_set_through_a_patch(world):
    world.repo.add_event(status="draft", organizer_id=world.ids["organizer"])
    resp = world.client("organizer").patch("/api/events/1", json={"status": "published"})
    assert resp.status_code == 200  # the unknown field is ignored
    assert world.repo.events[1]["status"] == "draft"


def test_free_rooms_for_organizers_with_a_zone_less_time(world):
    world.repo.add_event(event_id=1, room_id=1, start=START)
    # the fake repository has no room search, so give it one for this test
    world.repo.get_free_rooms = lambda start, end, exclude=None: [{"id": 2, "name": "Lab 202", "start": start, "end": end, "exclude": exclude}]

    resp = world.client("organizer").get("/api/rooms/free?start_time=2027-03-01T12:00:00&duration_minutes=60")
    assert resp.status_code == 200
    assert datetime.fromisoformat(resp.json()[0]["start"]) == START  # Sofia noon is 10:00 UTC
    assert resp.json()[0]["exclude"] is None
    editing = world.client("organizer").get("/api/rooms/free?start_time=2027-03-01T12:00:00&duration_minutes=60&exclude_event_id=7")
    assert editing.json()[0]["exclude"] == 7
    assert world.client("student").get("/api/rooms/free?start_time=2027-03-01T12:00:00&duration_minutes=60").status_code == 403
    assert world.client("organizer").get("/api/rooms/free?start_time=2027-03-01T12:00:00&duration_minutes=0").status_code == 422


def test_admin_creates_renames_and_deletes_a_room_over_http(world):
    admin = world.client("admin")
    body = {"name": "Lab 303", "default_seats": 8}
    created = admin.post("/api/rooms", json=body)
    assert created.status_code == 201 and created.json()["default_equipment"] == 0
    room_id = created.json()["id"]
    assert admin.post("/api/rooms", json=body).status_code == 409
    assert admin.post("/api/rooms", json={"name": "", "default_seats": 1}).status_code == 422
    renamed = admin.patch(f"/api/rooms/{room_id}", json={"name": "Lab 304", "default_seats": 9, "default_equipment": 1})
    assert renamed.status_code == 200 and renamed.json()["name"] == "Lab 304"
    assert admin.delete(f"/api/rooms/{room_id}").json() == {"message": "Room deleted"}
    assert admin.delete(f"/api/rooms/{room_id}").status_code == 404


def test_only_admins_create_and_delete_rooms_over_http(world):
    body = {"name": "Lab 303", "default_seats": 8}
    assert world.client().post("/api/rooms", json=body).status_code == 401
    assert world.client().delete("/api/rooms/1").status_code == 401
    for name in ("organizer", "student"):
        assert world.client(name).post("/api/rooms", json=body).status_code == 403
        assert world.client(name).delete("/api/rooms/1").status_code == 403
