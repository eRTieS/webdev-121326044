"""Slice 7: the health check, unknown paths and errors, over HTTP on fakes."""
import pytest
from fastapi.testclient import TestClient

from src.main import app
from src.routes.auth import get_auth_service
from src.services.auth import AuthService
from src.services.factories import get_google_signin_service, get_health_service
from src.services.health import HealthService
from tests.test_auth_service import FakeUsersRepository


@pytest.fixture
def client():
    return TestClient(app)


def failing_query():
    raise ConnectionError("marker-database-unreachable")


# AC-46
@pytest.mark.parametrize("query, status, body", [
    (lambda: None, 200, {"status": "ok", "db": "ok"}),
    (failing_query, 503, {"status": "error", "db": "down"}),
])
def test_AC_46_health_reports_whether_the_database_answers(client, caplog, query, status, body):
    app.dependency_overrides[get_health_service] = lambda: HealthService(query)
    resp = client.get("/health")
    assert (resp.status_code, resp.json()) == (status, body)
    assert ("marker-database-unreachable" in caplog.text) == (status == 503)


def test_the_health_factory_uses_the_database_ping():
    from src.data.db import ping

    assert get_health_service().check_database is ping


# AC-47
@pytest.mark.parametrize("path", ["/nope", "/api/nope", "/static/nope.js"])
def test_AC_47_an_unknown_path_gets_404_and_one_message(client, path):
    resp = client.get(path)
    assert (resp.status_code, resp.json()) == (404, {"detail": "Page not found"})


def test_a_wrong_method_on_a_known_path_is_still_405(client):
    assert client.delete("/health").status_code == 405


# AC-48
@pytest.mark.parametrize("body", [
    b'{"email": "new@tu-sofia.bg", "password": "marker-password"',  # cut off
    b"\xff\xfe\xfa",  # not text at all
])
def test_AC_48_a_request_that_cannot_be_read_gets_400_and_adds_nothing(client, caplog, body):
    users = FakeUsersRepository()
    app.dependency_overrides[get_auth_service] = lambda: AuthService(users, session_secret="test-secret")
    resp = client.post("/api/auth/register", content=body, headers={"content-type": "application/json"})
    assert (resp.status_code, resp.json()) == (400, {"detail": "The request could not be read."})
    assert users.users == {}
    assert "Unreadable request on POST /api/auth/register" in caplog.text
    assert "marker-password" not in caplog.text


def test_a_readable_request_with_missing_fields_is_still_422(client):
    resp = client.post("/api/auth/register", json={})
    assert resp.status_code == 422 and isinstance(resp.json()["detail"], list)


# AC-49
def test_AC_49_an_unexpected_error_gets_one_sentence_and_the_log_gets_everything(client, caplog):
    class BrokenService:
        def start(self):
            raise RuntimeError("marker-internal-detail")

    app.dependency_overrides[get_google_signin_service] = BrokenService
    resp = client.get("/api/auth/google/login")
    assert (resp.status_code, resp.json()) == (500, {"detail": "Something went wrong. Please try again."})
    for leaked in ("marker-internal-detail", "Traceback", "RuntimeError"):
        assert leaked not in resp.text
        assert leaked in caplog.text
