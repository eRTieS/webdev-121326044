"""Slice 4 over HTTP: the real account service on fakes, signed in through the real routes."""
import pytest
from fastapi.testclient import TestClient

from src.main import app
from src.routes.auth import COOKIE_NAME, get_auth_service
from src.routes.events import get_event_management_service
from src.routes.admin import get_account_admin_service
from src.services.account_admin import AccountAdminService
from src.services.auth import AuthService, hash_password
from src.services.event_management import EventManagementService
from tests.test_account_admin_service import FakeEvents, FakeUsers
from tests.test_auth_service import FakeUsersRepository
from tests.test_event_management_service import FakeRooms

PASSWORD = "Password123!"
NO_ACCESS = "You don't have access to this page"


class World:
    def __init__(self):
        login_users = FakeUsersRepository()
        self.auth = AuthService(login_users, session_secret="test-secret", default_iterations=1000)
        pwd = hash_password(PASSWORD, iterations=1000)
        for name, role, blocked in [("admin", "admin", False), ("organizer", "organizer", False),
                                    ("student", "user", False), ("blocked", "admin", True)]:
            login_users.create_user(f"{name}@tu-sofia.bg", pwd, role=role, is_blocked=blocked)
        self.events = FakeEvents()
        self.users = FakeUsers(self.events)
        self.rooms = FakeRooms(self.events)
        app.dependency_overrides[get_auth_service] = lambda: self.auth
        app.dependency_overrides[get_account_admin_service] = lambda: AccountAdminService(self.users, self.events)
        app.dependency_overrides[get_event_management_service] = lambda: EventManagementService(self.events, self.rooms)

    def client(self, name=None):
        client = TestClient(app, follow_redirects=False)
        if name:
            resp = client.post("/api/auth/login", json={"email": f"{name}@tu-sofia.bg", "password": PASSWORD})
            assert resp.status_code == 200
            client.cookies.set(COOKIE_NAME, resp.cookies[COOKIE_NAME])
        return client


@pytest.fixture
def world():
    return World()


def test_the_admin_routes_need_a_signed_in_user(world):
    client = world.client()
    assert client.get("/api/admin/users").status_code == 401
    assert client.patch("/api/admin/users/5", json={"role": "admin"}).status_code == 401
    assert client.delete("/api/admin/users/5").status_code == 401
    assert client.get("/api/rooms").status_code == 401


def test_only_admins_use_the_admin_routes(world):
    for name in ("organizer", "student"):
        client = world.client(name)
        assert client.get("/api/admin/users").status_code == 403
        assert client.patch("/api/admin/users/5", json={"role": "admin"}).status_code == 403
        assert client.delete("/api/admin/users/5").status_code == 403
        assert client.get("/api/rooms").status_code == 403
    assert world.users.users[5]["role"] == "user"
    assert world.client("blocked").get("/api/admin/users").status_code == 403


def test_AC_29_the_only_admin_gets_the_message_and_nothing_changes(world):
    del world.users.users[2]
    admin = world.client("admin")
    for resp in (
        admin.patch("/api/admin/users/1", json={"role": "user"}),
        admin.patch("/api/admin/users/1", json={"is_blocked": True}),
        admin.delete("/api/admin/users/1"),
    ):
        assert resp.status_code == 409
        assert resp.json()["detail"] == "At least one admin must remain"
    assert world.users.users[1] == {"id": 1, "email": "admin@x.bg", "role": "admin", "is_blocked": False}


def test_AC_30_blocking_over_http_frees_the_seat_and_tells_the_user(world):
    world.events.add_event(event_id=1, seats=1, equipment=1, title="Lab")
    world.events.register(1, 5, laptop=True)

    resp = world.client("admin").patch("/api/admin/users/5", json={"is_blocked": True})

    assert resp.status_code == 200 and resp.json()["is_blocked"] is True
    assert world.events.users_with_seat(1) == [] and world.events.users_with_laptop(1) == []
    assert world.events.get_user_notifications(5) == [
        "Your reservation for Lab on 1 Mar 2027 at 12:00 was removed because your account was blocked"
    ]


def test_AC_31_deleting_an_organizer_needs_the_confirmation_over_http(world):
    world.events.add_event(event_id=1, organizer_id=3)
    admin = world.client("admin")

    warning = admin.delete("/api/admin/users/3")
    assert warning.status_code == 409 and "active event" in warning.json()["detail"]
    assert 3 in world.users.users

    done = admin.delete("/api/admin/users/3?confirm=true")
    assert done.status_code == 200
    assert 3 not in world.users.users and world.events.events[1]["status"] == "cancelled"
    assert admin.delete("/api/admin/users/3").status_code == 404


def test_AC_32_an_admin_promotes_a_user_and_lists_the_accounts(world):
    admin = world.client("admin")
    assert admin.patch("/api/admin/users/5", json={"role": "admin"}).json()["role"] == "admin"
    listed = admin.get("/api/admin/users").json()
    assert {u["email"] for u in listed} >= {"student@x.bg", "admin@x.bg"}
    assert all("password_hash" not in u for u in listed)
    assert admin.patch("/api/admin/users/5", json={"role": "boss"}).status_code == 422
    assert admin.patch("/api/admin/users/5", json={}).status_code == 422


def test_AC_32_the_admin_page_is_403_for_everyone_who_is_not_an_admin(world):
    """AC-32: the admin page shows 'You don't have access to this page' with status 403."""
    for name in ("organizer", "student"):
        resp = world.client(name).get("/admin")
        assert resp.status_code == 403
        assert NO_ACCESS in resp.text
    assert world.client("admin").get("/admin").status_code == 200


def test_the_admin_page_sends_visitors_to_the_sign_in_page(world):
    resp = world.client().get("/admin")
    assert (resp.status_code, resp.headers["location"]) == (303, "/")
    bad = world.client()
    bad.cookies.set(COOKIE_NAME, "not-a-token")
    assert bad.get("/admin").status_code == 303


def test_an_admin_lists_the_rooms_with_their_defaults(world):
    rooms = world.client("admin").get("/api/rooms")
    assert rooms.status_code == 200
    assert [r["name"] for r in rooms.json()] == ["Room 101", "Lab 202"]
