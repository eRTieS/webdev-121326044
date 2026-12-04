from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient

from src.clients.errors import ModelTimeoutError
from src.main import app
from src.routes.auth import COOKIE_NAME, get_auth_service
from src.routes.events import get_events_service
from src.services.auth import AuthService, hash_password
from src.services.events import EventsService
from tests.test_auth_service import FakeUsersRepository
from tests.test_events_service import FakeEventsRepository


class SpySearchEventsService:
    def __init__(self):
        self.search_calls = []

    def search_events(self, user, q):
        self.search_calls.append((user, q))
        return {
            "events": [
                {
                    "id": 1,
                    "title": "Machine Learning Lab",
                    "description": "Lab description",
                    "room_name": "Room 101",
                    "start_time": datetime.now(timezone.utc).isoformat(),
                    "duration_minutes": 90,
                    "seats": 20,
                    "free_seats": 15,
                    "signed_up": False,
                    "saved": True,
                }
            ],
            "filters": {
                "date_from": "2026-11-20",
                "room": "Room 101",
                "time_of_day": "afternoon",
            },
            "room_names": ["Room 101", "Lab 202"],
            "is_fallback": False,
            "message": None,
        }


def make_client():
    users_repo = FakeUsersRepository()
    auth_service = AuthService(users_repo, session_secret="test-secret", default_iterations=1000)
    app.dependency_overrides[get_auth_service] = lambda: auth_service
    client = TestClient(app)

    # Register standard active user and blocked user
    reg = client.post("/api/auth/register", json={"email": "active@tu-sofia.bg", "password": "Password123!"})
    client.cookies.set(COOKIE_NAME, reg.cookies[COOKIE_NAME])

    pwd_hash = hash_password("BlockedPass123!", iterations=1000)
    users_repo.create_user("blocked@tu-sofia.bg", pwd_hash, role="user", is_blocked=True)

    return client, users_repo, auth_service


def test_search_unauthenticated_returns_401_service_not_called():
    client, _, _ = make_client()
    spy_service = SpySearchEventsService()
    app.dependency_overrides[get_events_service] = lambda: spy_service

    # Clear session cookies to be unauthenticated
    client.cookies.clear()
    resp = client.get("/api/events/search?q=machine%20learning")
    assert resp.status_code == 401
    assert resp.json()["detail"] == "Not authenticated"
    assert len(spy_service.search_calls) == 0


def test_search_blocked_user_returns_200():
    client, _, _ = make_client()
    spy_service = SpySearchEventsService()
    app.dependency_overrides[get_events_service] = lambda: spy_service

    # Sign in as blocked user
    login_resp = client.post("/api/auth/login", json={"email": "blocked@tu-sofia.bg", "password": "BlockedPass123!"})
    assert login_resp.status_code == 200
    client.cookies.set(COOKIE_NAME, login_resp.cookies[COOKIE_NAME])

    resp = client.get("/api/events/search?q=machine%20learning")
    assert resp.status_code == 200
    assert len(spy_service.search_calls) == 1
    assert spy_service.search_calls[0][1] == "machine learning"


def test_search_q_validation_empty_and_length():
    client, _, _ = make_client()
    spy_service = SpySearchEventsService()
    app.dependency_overrides[get_events_service] = lambda: spy_service

    # Empty q -> 422
    resp_empty = client.get("/api/events/search?q=")
    assert resp_empty.status_code == 422

    # q of only spaces -> 422
    resp_spaces = client.get("/api/events/search?q=%20%20%20")
    assert resp_spaces.status_code == 422

    # 201 characters -> 422
    resp_201 = client.get("/api/events/search?q=" + ("a" * 201))
    assert resp_201.status_code == 422

    # 200 characters -> 200
    resp_200 = client.get("/api/events/search?q=" + ("a" * 200))
    assert resp_200.status_code == 200


def test_search_response_shape_with_fake_service():
    client, _, _ = make_client()
    spy_service = SpySearchEventsService()
    app.dependency_overrides[get_events_service] = lambda: spy_service

    resp = client.get("/api/events/search?q=machine%20learning")
    assert resp.status_code == 200
    data = resp.json()
    assert "events" in data
    assert "filters" in data
    assert "room_names" in data
    assert "is_fallback" in data
    assert "message" in data

    assert data["filters"] == {
        "date_from": "2026-11-20",
        "room": "Room 101",
        "time_of_day": "afternoon",
    }
    assert data["room_names"] == ["Room 101", "Lab 202"]
    assert data["is_fallback"] is False
    assert data["message"] is None

    # Verify event shape matches upcoming event response
    event = data["events"][0]
    assert event["id"] == 1
    assert event["title"] == "Machine Learning Lab"
    assert event["room_name"] == "Room 101"
    assert event["seats"] == 20
    assert event["free_seats"] == 15
    assert event["signed_up"] is False
    assert event["saved"] is True


def test_search_fallback_response_with_model_error():
    client, _, _ = make_client()
    events_repo = FakeEventsRepository()

    def failing_model_client(prompt):
        raise ModelTimeoutError("timed out")

    real_service = EventsService(events_repo, model_client=failing_model_client)
    app.dependency_overrides[get_events_service] = lambda: real_service

    resp = client.get("/api/events/search?q=Upcoming%20Lab")
    assert resp.status_code == 200
    data = resp.json()

    assert data["is_fallback"] is True
    assert data["message"] == "Smart search isn't available right now, showing keyword results"
    assert data["filters"] == {}
    assert len(data["events"]) == 1
    assert data["events"][0]["title"] == "Upcoming Lab"
