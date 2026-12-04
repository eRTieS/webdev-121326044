from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from src.main import app
from src.routes.auth import COOKIE_NAME, get_auth_service
from src.routes.events import get_events_service
from src.services.auth import AuthService
from src.services.events import EventsService
from tests.test_auth_service import FakeUsersRepository


class Slice1EventsRepository:
    def __init__(self):
        now = datetime.now(timezone.utc)
        self.all_events = [
            # 1. Published event starting tomorrow
            {
                "id": 1,
                "title": "Advanced Python Lab",
                "description": "Lab desc",
                "room_name": "Room 101",
                "start_time": now + timedelta(days=1),
                "duration_minutes": 90,
                "seats": 20,
                "free_seats": 19,
                "free_equipment": 10,
                "status": "published",
                "is_future": True,
            },
            # 2. Unpublished (draft) event
            {
                "id": 2,
                "title": "Draft Robotics Workshop",
                "description": "Draft desc",
                "room_name": "Lab 202",
                "start_time": now + timedelta(days=1),
                "duration_minutes": 120,
                "seats": 15,
                "free_seats": 15,
                "free_equipment": 15,
                "status": "draft",
                "is_future": True,
            },
            # 3. Published event whose start time is an hour ago
            {
                "id": 3,
                "title": "Introductory Linux Lab",
                "description": "Past desc",
                "room_name": "Room 101",
                "start_time": now - timedelta(hours=1),
                "duration_minutes": 60,
                "seats": 20,
                "free_seats": 20,
                "free_equipment": 10,
                "status": "published",
                "is_future": False,
            },
        ]
        self.registrations = []
        self.saved_events = []

    def get_upcoming_published_events(self, user_id: int | None = None):
        # Emulates: WHERE status = 'published' AND start_time > NOW()
        return [
            {
                **e,
                "signed_up": any(r["user_id"] == user_id and r["event_id"] == e["id"] for r in self.registrations),
                "saved": any(s["user_id"] == user_id and s["event_id"] == e["id"] for s in self.saved_events),
            }
            for e in self.all_events
            if e["status"] == "published" and e["is_future"]
        ]

    def create_registration(self, user_id: int, event_id: int):
        rec = {"id": len(self.registrations) + 1, "user_id": user_id, "event_id": event_id}
        self.registrations.append(rec)
        return rec

    def create_saved_event(self, user_id: int, event_id: int):
        rec = {"id": len(self.saved_events) + 1, "user_id": user_id, "event_id": event_id}
        self.saved_events.append(rec)
        return rec


def test_AC_4_upcoming_events_shows_only_future_published_with_room_and_seats():
    """[AC-4] The database holds a published event that starts tomorrow, an unpublished event, and a published event whose start time is an hour ago. A signed-in user sees only the first one in the list, with its room, start time and free seats."""
    users_repo = FakeUsersRepository()
    events_repo = Slice1EventsRepository()

    auth_service = AuthService(users_repo, session_secret="test-secret", default_iterations=1000)
    events_service = EventsService(events_repo)

    app.dependency_overrides[get_auth_service] = lambda: auth_service
    app.dependency_overrides[get_events_service] = lambda: events_service

    client = TestClient(app)

    # Register and sign in user
    reg = client.post("/api/auth/register", json={"email": "student@tu-sofia.bg", "password": "StudentPass123!"})
    assert reg.status_code == 201
    cookie_val = reg.cookies[COOKIE_NAME]
    client.cookies.set(COOKIE_NAME, cookie_val)

    # Request upcoming events
    resp = client.get("/api/events/upcoming")
    assert resp.status_code == 200
    events = resp.json()

    # Must see ONLY the first one (published, starts tomorrow)
    assert len(events) == 1
    event = events[0]
    assert event["title"] == "Advanced Python Lab"
    assert event["room_name"] == "Room 101"
    assert event["free_seats"] == 19
    assert "start_time" in event


def test_AC_5_blocked_user_login_sees_message_signup_save_refused_403():
    """[AC-5] A blocked user signs in, sees 'Your account is blocked' and can browse the events list. The Sign up and Save buttons are not shown, a direct request to sign up or save is refused with 403, and no row appears in registrations or saved_events."""
    users_repo = FakeUsersRepository()
    events_repo = Slice1EventsRepository()

    auth_service = AuthService(users_repo, session_secret="test-secret", default_iterations=1000)
    events_service = EventsService(events_repo)

    app.dependency_overrides[get_auth_service] = lambda: auth_service
    app.dependency_overrides[get_events_service] = lambda: events_service

    client = TestClient(app)

    # Register blocked user directly in repository
    from src.services.auth import hash_password
    pwd_hash = hash_password("BlockedPass123!", iterations=1000)
    users_repo.create_user("blocked@tu-sofia.bg", pwd_hash, role="user", is_blocked=True)

    # Sign in
    login_resp = client.post("/api/auth/login", json={"email": "blocked@tu-sofia.bg", "password": "BlockedPass123!"})
    assert login_resp.status_code == 200
    data = login_resp.json()
    assert data["is_blocked"] is True

    cookie_val = login_resp.cookies[COOKIE_NAME]
    client.cookies.set(COOKIE_NAME, cookie_val)

    # Blocked user can browse the events list
    list_resp = client.get("/api/events/upcoming")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    # Direct request to sign up is refused with 403
    signup_resp = client.post("/api/events/1/register")
    assert signup_resp.status_code == 403
    assert signup_resp.json()["detail"] == "Your account is blocked"
    assert len(events_repo.registrations) == 0

    # Direct request to save is refused with 403
    save_resp = client.post("/api/events/1/save")
    assert save_resp.status_code == 403
    assert save_resp.json()["detail"] == "Your account is blocked"
    assert len(events_repo.saved_events) == 0


def test_upcoming_events_query_parameters_and_validation():
    users_repo = FakeUsersRepository()
    events_repo = Slice1EventsRepository()

    auth_service = AuthService(users_repo, session_secret="test-secret", default_iterations=1000)
    events_service = EventsService(events_repo)

    app.dependency_overrides[get_auth_service] = lambda: auth_service
    app.dependency_overrides[get_events_service] = lambda: events_service

    client = TestClient(app)
    reg = client.post("/api/auth/register", json={"email": "filter_user@tu-sofia.bg", "password": "Password123!"})
    client.cookies.set(COOKIE_NAME, reg.cookies[COOKIE_NAME])

    # 1. Unchanged result with no parameters
    resp_no_params = client.get("/api/events/upcoming")
    assert resp_no_params.status_code == 200
    assert len(resp_no_params.json()) == 1

    # 2. 200 with valid filters
    resp_filtered = client.get(
        "/api/events/upcoming?room=Room%20101&time_of_day=afternoon&needs_equipment=false&keywords=Python&keywords=Lab"
    )
    assert resp_filtered.status_code == 200

    # 3. 422 for bad date
    resp_bad_date = client.get("/api/events/upcoming?date_from=not-a-valid-date")
    assert resp_bad_date.status_code == 422

    # 4. 422 for bad time_of_day
    resp_bad_tod = client.get("/api/events/upcoming?time_of_day=midnight")
    assert resp_bad_tod.status_code == 422


class SpyUpcomingEventsService:
    def __init__(self):
        self.calls = []

    def get_upcoming_events(
        self, user, date_from=None, date_to=None, room=None, needs_equipment=False, time_of_day=None, keywords=None
    ):
        self.calls.append({
            "user": user,
            "date_from": date_from,
            "date_to": date_to,
            "room": room,
            "needs_equipment": needs_equipment,
            "time_of_day": time_of_day,
            "keywords": keywords,
        })
        return []


def test_upcoming_events_query_parameters_passed_to_service_correctly():
    users_repo = FakeUsersRepository()
    auth_service = AuthService(users_repo, session_secret="test-secret", default_iterations=1000)
    spy_service = SpyUpcomingEventsService()

    app.dependency_overrides[get_auth_service] = lambda: auth_service
    app.dependency_overrides[get_events_service] = lambda: spy_service

    client = TestClient(app)
    reg = client.post("/api/auth/register", json={"email": "spy_user@tu-sofia.bg", "password": "Password123!"})
    client.cookies.set(COOKIE_NAME, reg.cookies[COOKIE_NAME])

    # 1. With parameters
    client.get(
        "/api/events/upcoming?date_from=2026-11-20&time_of_day=afternoon&keywords=Python&keywords=Lab&room=Room%20101&needs_equipment=true"
    )
    assert len(spy_service.calls) == 1
    call1 = spy_service.calls[0]
    from datetime import date
    assert call1["date_from"] == date(2026, 11, 20)
    assert call1["time_of_day"] == "afternoon"
    assert call1["keywords"] == ["Python", "Lab"]
    assert call1["room"] == "Room 101"
    assert call1["needs_equipment"] is True

    # 2. With no parameters
    client.get("/api/events/upcoming")
    assert len(spy_service.calls) == 2
    call2 = spy_service.calls[1]
    assert call2["date_from"] is None
    assert call2["date_to"] is None
    assert call2["time_of_day"] is None
    assert call2["room"] is None
    assert call2["needs_equipment"] is False
    assert call2["keywords"] is None
