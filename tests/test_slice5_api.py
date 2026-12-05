"""Slice 5 over HTTP: laptop watchers, deleting events, announcements and the admin event list."""
from datetime import timedelta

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
from tests.test_events_service import NOW, FakeEventsRepository

PASSWORD = "Password123!"


class World:
    def __init__(self):
        users = FakeUsersRepository()
        self.auth = AuthService(users, session_secret="test-secret", default_iterations=1000)
        pwd = hash_password(PASSWORD, iterations=1000)
        for name, role, blocked in [("admin", "admin", False), ("organizer", "organizer", False),
                                    ("student", "user", False), ("blocked", "user", True)]:
            users.create_user(f"{name}@tu-sofia.bg", pwd, role=role, is_blocked=blocked)
        self.events_repo = FakeEventsRepository()
        self.manage_repo = FakeRepo()
        self.rooms = FakeRooms(self.manage_repo)
        app.dependency_overrides[get_auth_service] = lambda: self.auth
        app.dependency_overrides[get_events_service] = lambda: EventsService(self.events_repo, now=lambda: NOW)
        app.dependency_overrides[get_event_management_service] = lambda: EventManagementService(self.manage_repo, self.rooms)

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


def test_the_new_routes_need_a_signed_in_user(world):
    client = world.client()
    for method, url in [("post", "/api/events/1/notify-equipment"), ("delete", "/api/events/1/notify-equipment"),
                        ("delete", "/api/events/1"), ("get", "/api/announcements"), ("get", "/api/admin/events")]:
        assert getattr(client, method)(url).status_code == 401, url


def test_AC_37_asking_about_laptops_over_http(world):
    student = world.client("student")
    resp = student.post("/api/events/1/notify-equipment")
    assert (resp.status_code, resp.json()["message"]) == (200, "We will tell you when a laptop is free")
    assert world.events_repo.watchers == [(3, 1)]  # the student is the third account

    assert student.post("/api/events/99/notify-equipment").status_code == 404
    assert world.client("blocked").post("/api/events/1/notify-equipment").status_code == 403
    assert student.delete("/api/events/1/notify-equipment").status_code == 200
    assert world.events_repo.watchers == []


def test_AC_34_only_an_admin_deletes_an_event(world):
    world.manage_repo.add_event(event_id=1, organizer_id=2)
    world.manage_repo.register(1, 3)

    assert world.client("organizer").delete("/api/events/1").status_code == 403
    assert world.client("student").delete("/api/events/1").status_code == 403
    assert 1 in world.manage_repo.events

    resp = world.client("admin").delete("/api/events/1")
    assert (resp.status_code, resp.json()["message"]) == (200, "Event deleted")
    assert 1 not in world.manage_repo.events
    mine = world.client("student").get("/api/notifications").json()
    assert mine == ["The event Lab on 1 Mar 2027 at 12:00 has been deleted"]
    assert world.client("admin").delete("/api/events/1").status_code == 404


def test_AC_38_the_announcements_route_lists_published_events_that_have_not_started(world):
    resp = world.client("student").get("/api/announcements")
    assert resp.status_code == 200
    assert [e["title"] for e in resp.json()] == ["Upcoming Lab"]
    assert world.client("blocked").get("/api/announcements").status_code == 200  # blocked people can browse

    world.events_repo.events[0]["start_time"] = NOW - timedelta(minutes=1)
    assert world.client("student").get("/api/announcements").json() == []


def test_the_admin_event_list_is_for_admins(world):
    world.manage_repo.add_event(event_id=1)
    assert [e["id"] for e in world.client("admin").get("/api/admin/events").json()] == [1]
    assert world.client("organizer").get("/api/admin/events").status_code == 403
    assert world.client("student").get("/api/admin/events").status_code == 403


def test_events_in_the_lists_say_how_many_laptops_are_free(world):
    event = world.client("student").get("/api/events/upcoming").json()[0]
    assert event["free_equipment"] == 5
    found = world.client("student").get("/api/events/search?q=lab")
    assert found.status_code == 200
    assert found.json()["events"][0]["free_equipment"] == 5
