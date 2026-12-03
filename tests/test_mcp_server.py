import importlib.util
import json
from datetime import date, datetime
from pathlib import Path

import pytest
from src.services.auth import AuthenticationError
from src.services.errors import ForbiddenError, NotFoundError

# Because the directory name 'mcp-server' contains a hyphen, standard Python 'import'
# syntax cannot be used. We load server.py dynamically using importlib.util.spec_from_file_location:
SERVER_PATH = Path(__file__).resolve().parent.parent / "mcp-server" / "server.py"
_spec = importlib.util.spec_from_file_location("mcp_server", SERVER_PATH)
mcp_server = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mcp_server)


class FakeAuthService:
    def get_user_from_token(self, token: str):
        if token == "valid-token":
            return {"id": 1, "email": "test@example.com", "role": "user", "is_blocked": False}
        if token == "organizer-token":
            return {"id": 2, "email": "organizer@example.com", "role": "organizer", "is_blocked": False}
        if token == "invalid-token":
            raise AuthenticationError("Invalid or expired session")
        raise AuthenticationError("Unknown token")


class FakeEventsService:
    def __init__(self):
        self.last_call = None

    def get_upcoming_events(self, user, date_from=None, date_to=None, room=None, needs_equipment=False):
        self.last_call = ("get_upcoming_events", user, date_from, date_to, room, needs_equipment)
        return [{"id": 1, "title": "Test Event", "room_name": "Room 101"}]

    def get_event_details(self, user, event_id):
        self.last_call = ("get_event_details", user, event_id)
        if event_id == 999:
            raise NotFoundError("Event not found")
        return {"id": event_id, "title": "Test Event Details", "room_name": "Room 101"}

    def list_my_reservations(self, user):
        self.last_call = ("list_my_reservations", user)
        return [{"registration_id": 10, "event_id": 1, "title": "Reserved Event"}]

    def find_free_rooms(self, user, start_time, duration_minutes):
        self.last_call = ("find_free_rooms", user, start_time, duration_minutes)
        if user.get("role") not in ("organizer", "admin"):
            raise ForbiddenError("Organizer or admin only")
        return [{"id": 1, "name": "Room 101", "default_seats": 20, "default_equipment": 10}]


@pytest.fixture
def fake_services(monkeypatch):
    events_svc = FakeEventsService()
    auth_svc = FakeAuthService()
    monkeypatch.setattr("src.services.factories.get_auth_service", lambda: auth_svc)
    monkeypatch.setattr("src.services.factories.get_events_service", lambda: events_svc)
    return events_svc, auth_svc


def test_tools_list_returns_six_tools_with_long_descriptions():
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    reply = mcp_server.handle(msg)

    tools = reply["result"]["tools"]
    assert len(tools) == 6
    names = {t["name"] for t in tools}
    assert names == {
        "find_lecture",
        "search_lectures",
        "list_upcoming_events",
        "get_event",
        "list_my_reservations",
        "find_free_rooms",
    }
    for t in tools:
        assert isinstance(t["description"], str)
        assert len(t["description"]) > 20, f"Tool {t['name']} description is too short"


def test_exercise_1_tools_work_without_mcp_token(monkeypatch):
    monkeypatch.delenv("MCP_TOKEN", raising=False)

    msg_find = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "find_lecture", "arguments": {"number": 1}},
    }
    reply_find = mcp_server.handle(msg_find)
    assert reply_find["result"]["isError"] is False
    assert "Lecture 1" in reply_find["result"]["content"][0]["text"]

    msg_search = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "search_lectures", "arguments": {"query": "MCP"}},
    }
    reply_search = mcp_server.handle(msg_search)
    assert reply_search["result"]["isError"] is False
    assert len(reply_search["result"]["content"][0]["text"]) > 0


def test_project_tool_without_token_returns_is_error(monkeypatch, fake_services):
    monkeypatch.delenv("MCP_TOKEN", raising=False)

    msg = {
        "jsonrpc": "2.0",
        "id": 4,
        "method": "tools/call",
        "params": {"name": "list_upcoming_events", "arguments": {}},
    }
    reply = mcp_server.handle(msg)
    assert reply["result"]["isError"] is True
    assert "Not authenticated: MCP_TOKEN is missing" in reply["result"]["content"][0]["text"]


def test_project_tool_with_invalid_token_returns_is_error(monkeypatch, fake_services):
    monkeypatch.setenv("MCP_TOKEN", "invalid-token")

    msg = {
        "jsonrpc": "2.0",
        "id": 5,
        "method": "tools/call",
        "params": {"name": "list_upcoming_events", "arguments": {}},
    }
    reply = mcp_server.handle(msg)
    assert reply["result"]["isError"] is True
    assert "Authentication failed: Invalid or expired session" in reply["result"]["content"][0]["text"]


def test_service_refusal_returns_is_error_with_message(monkeypatch, fake_services):
    monkeypatch.setenv("MCP_TOKEN", "valid-token")  # role="user"

    msg = {
        "jsonrpc": "2.0",
        "id": 6,
        "method": "tools/call",
        "params": {
            "name": "find_free_rooms",
            "arguments": {"start_time": "2026-11-20T10:00:00", "duration_minutes": 60},
        },
    }
    reply = mcp_server.handle(msg)
    assert reply["result"]["isError"] is True
    assert reply["result"]["content"][0]["text"] == "Organizer or admin only"


def test_successful_call_returns_data_as_json_text(monkeypatch, fake_services):
    monkeypatch.setenv("MCP_TOKEN", "valid-token")

    msg = {
        "jsonrpc": "2.0",
        "id": 7,
        "method": "tools/call",
        "params": {"name": "list_my_reservations", "arguments": {}},
    }
    reply = mcp_server.handle(msg)
    assert reply["result"]["isError"] is False
    text = reply["result"]["content"][0]["text"]
    data = json.loads(text)
    assert data == [{"registration_id": 10, "event_id": 1, "title": "Reserved Event"}]

    msg_get = {
        "jsonrpc": "2.0",
        "id": 8,
        "method": "tools/call",
        "params": {"name": "get_event", "arguments": {"event_id": 1}},
    }
    reply_get = mcp_server.handle(msg_get)
    assert reply_get["result"]["isError"] is False
    data_get = json.loads(reply_get["result"]["content"][0]["text"])
    assert data_get["title"] == "Test Event Details"


def test_date_only_date_to_reaches_service_as_date(monkeypatch, fake_services):
    events_svc, _ = fake_services
    monkeypatch.setenv("MCP_TOKEN", "valid-token")

    msg = {
        "jsonrpc": "2.0",
        "id": 9,
        "method": "tools/call",
        "params": {
            "name": "list_upcoming_events",
            "arguments": {"date_to": "2026-11-20"},
        },
    }
    reply = mcp_server.handle(msg)
    assert reply["result"]["isError"] is False

    assert events_svc.last_call is not None
    # last_call: ("get_upcoming_events", user, date_from, date_to, room, needs_equipment)
    date_to_received = events_svc.last_call[3]
    assert isinstance(date_to_received, date)
    assert not isinstance(date_to_received, datetime)
    assert date_to_received == date(2026, 11, 20)


def test_start_time_without_timezone_reaches_service_as_europe_sofia(monkeypatch, fake_services):
    events_svc, _ = fake_services
    monkeypatch.setenv("MCP_TOKEN", "organizer-token")

    msg = {
        "jsonrpc": "2.0",
        "id": 10,
        "method": "tools/call",
        "params": {
            "name": "find_free_rooms",
            "arguments": {"start_time": "2026-11-20T10:00:00", "duration_minutes": 60},
        },
    }
    reply = mcp_server.handle(msg)
    assert reply["result"]["isError"] is False

    assert events_svc.last_call is not None
    # last_call: ("find_free_rooms", user, start_time, duration_minutes)
    st = events_svc.last_call[2]
    assert isinstance(st, datetime)
    assert st.tzinfo is not None
    assert str(st.tzinfo) == "Europe/Sofia"
    assert st.year == 2026 and st.month == 11 and st.day == 20 and st.hour == 10 and st.minute == 0


def test_bad_date_is_tool_error(monkeypatch, fake_services):
    monkeypatch.setenv("MCP_TOKEN", "valid-token")

    msg = {
        "jsonrpc": "2.0",
        "id": 11,
        "method": "tools/call",
        "params": {
            "name": "list_upcoming_events",
            "arguments": {"date_from": "not-a-valid-date"},
        },
    }
    reply = mcp_server.handle(msg)
    assert reply["result"]["isError"] is True
    assert "Invalid date/time" in reply["result"]["content"][0]["text"]


def test_get_event_missing_and_non_integer_id(monkeypatch, fake_services):
    monkeypatch.setenv("MCP_TOKEN", "valid-token")

    # Missing event_id
    msg_missing = {
        "jsonrpc": "2.0",
        "id": 12,
        "method": "tools/call",
        "params": {"name": "get_event", "arguments": {}},
    }
    reply_missing = mcp_server.handle(msg_missing)
    assert reply_missing["result"]["isError"] is True
    assert "Missing required argument: event_id" in reply_missing["result"]["content"][0]["text"]

    # Non-integer event_id
    msg_non_int = {
        "jsonrpc": "2.0",
        "id": 13,
        "method": "tools/call",
        "params": {"name": "get_event", "arguments": {"event_id": "not-an-integer"}},
    }
    reply_non_int = mcp_server.handle(msg_non_int)
    assert reply_non_int["result"]["isError"] is True
    assert "Invalid event_id: must be an integer" in reply_non_int["result"]["content"][0]["text"]


def test_find_free_rooms_missing_args_and_non_integer_duration(monkeypatch, fake_services):
    monkeypatch.setenv("MCP_TOKEN", "organizer-token")

    # Missing duration_minutes
    msg_missing = {
        "jsonrpc": "2.0",
        "id": 14,
        "method": "tools/call",
        "params": {
            "name": "find_free_rooms",
            "arguments": {"start_time": "2026-11-20T10:00:00"},
        },
    }
    reply_missing = mcp_server.handle(msg_missing)
    assert reply_missing["result"]["isError"] is True
    assert "Missing required arguments" in reply_missing["result"]["content"][0]["text"]

    # Non-integer duration_minutes
    msg_non_int = {
        "jsonrpc": "2.0",
        "id": 15,
        "method": "tools/call",
        "params": {
            "name": "find_free_rooms",
            "arguments": {"start_time": "2026-11-20T10:00:00", "duration_minutes": "abc"},
        },
    }
    reply_non_int = mcp_server.handle(msg_non_int)
    assert reply_non_int["result"]["isError"] is True
    assert "Invalid duration_minutes: must be an integer" in reply_non_int["result"]["content"][0]["text"]


def test_import_error_path_returns_tool_error_naming_missing_dependency(monkeypatch):
    monkeypatch.setenv("MCP_TOKEN", "valid-token")

    def raise_import_error():
        raise ImportError("Missing project dependency: test_package")

    monkeypatch.setattr(mcp_server, "load_project_dependencies", raise_import_error)

    msg = {
        "jsonrpc": "2.0",
        "id": 16,
        "method": "tools/call",
        "params": {"name": "list_upcoming_events", "arguments": {}},
    }
    reply = mcp_server.handle(msg)
    assert reply["result"]["isError"] is True
    assert "Missing project dependency: test_package" in reply["result"]["content"][0]["text"]


def test_service_raising_runtime_error_gives_internal_error_without_secret(monkeypatch, fake_services):
    events_svc, auth_svc = fake_services
    monkeypatch.setenv("MCP_TOKEN", "valid-token")

    # 1. Tool execution raises RuntimeError("secret detail")
    def raise_secret(*args, **kwargs):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(events_svc, "get_upcoming_events", raise_secret)

    msg = {
        "jsonrpc": "2.0",
        "id": 17,
        "method": "tools/call",
        "params": {"name": "list_upcoming_events", "arguments": {}},
    }
    reply = mcp_server.handle(msg)
    assert reply["result"]["isError"] is True
    text = reply["result"]["content"][0]["text"]
    assert text == "Internal error"
    assert "secret detail" not in text

    # 2. Auth step raises unexpected RuntimeError("secret auth detail")
    def raise_auth_secret(*args, **kwargs):
        raise RuntimeError("secret auth detail")

    monkeypatch.setattr(auth_svc, "get_user_from_token", raise_auth_secret)

    msg_auth = {
        "jsonrpc": "2.0",
        "id": 18,
        "method": "tools/call",
        "params": {"name": "list_upcoming_events", "arguments": {}},
    }
    reply_auth = mcp_server.handle(msg_auth)
    assert reply_auth["result"]["isError"] is True
    text_auth = reply_auth["result"]["content"][0]["text"]
    assert text_auth == "Internal error"
    assert "secret auth detail" not in text_auth


def test_room_and_needs_equipment_reaching_service(monkeypatch, fake_services):
    events_svc, _ = fake_services
    monkeypatch.setenv("MCP_TOKEN", "valid-token")

    msg = {
        "jsonrpc": "2.0",
        "id": 19,
        "method": "tools/call",
        "params": {
            "name": "list_upcoming_events",
            "arguments": {"room": "Room 101", "needs_equipment": True},
        },
    }
    reply = mcp_server.handle(msg)
    assert reply["result"]["isError"] is False

    assert events_svc.last_call is not None
    # last_call: ("get_upcoming_events", user, date_from, date_to, room, needs_equipment)
    assert events_svc.last_call[4] == "Room 101"
    assert events_svc.last_call[5] is True


def test_date_from_without_timezone_reaches_service_as_europe_sofia(monkeypatch, fake_services):
    events_svc, _ = fake_services
    monkeypatch.setenv("MCP_TOKEN", "valid-token")

    msg = {
        "jsonrpc": "2.0",
        "id": 20,
        "method": "tools/call",
        "params": {
            "name": "list_upcoming_events",
            "arguments": {"date_from": "2026-11-20T09:30:00"},
        },
    }
    reply = mcp_server.handle(msg)
    assert reply["result"]["isError"] is False

    assert events_svc.last_call is not None
    # last_call: ("get_upcoming_events", user, date_from, date_to, room, needs_equipment)
    df = events_svc.last_call[2]
    assert isinstance(df, datetime)
    assert df.tzinfo is not None
    assert str(df.tzinfo) == "Europe/Sofia"
    assert df.year == 2026 and df.month == 11 and df.day == 20 and df.hour == 9 and df.minute == 30
