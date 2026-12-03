import json
import os
import sys
from datetime import date, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

LECTURES = json.loads((Path(__file__).parent / "lectures.json").read_text(encoding="utf-8"))

TOOLS = [
    {
        "name": "find_lecture",
        "description": "Look up a single course lecture by its number (integer 1–10) and return its exact title and list of topics. Call this whenever the user asks what a specific lecture covers, is about, or teaches.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "number": {"type": "integer", "description": "Lecture number, 1 to 10"},
            },
            "required": ["number"],
        },
    },
    {
        "name": "search_lectures",
        "description": "Search the course lectures for a keyword and return the number and title of every lecture whose title or topics contain it. Use it when asked which lecture covers a subject.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Word or phrase to look for, e.g. MCP or testing"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "list_upcoming_events",
        "description": "Lists published events that have not started yet, with room, start time, duration, free seats and free equipment. Optional filters: date range, room, and whether equipment is needed.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "date_from": {"type": "string", "description": "Optional start date or datetime filter"},
                "date_to": {"type": "string", "description": "Optional end date or datetime filter"},
                "room": {"type": "string", "description": "Optional room name filter"},
                "needs_equipment": {"type": "boolean", "description": "Filter for events with available equipment"},
            },
        },
    },
    {
        "name": "get_event",
        "description": "Returns one event by id: title, description, room, start time, duration, reservation window, free seats and free equipment. An unpublished event is returned only to its organizer or an admin.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "event_id": {"type": "integer", "description": "The ID of the event to retrieve"},
            },
            "required": ["event_id"],
        },
    },
    {
        "name": "list_my_reservations",
        "description": "Lists the calling account's own reservations, with event, room, start time and whether equipment is booked.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "find_free_rooms",
        "description": "Lists rooms that are free for a given start time and duration, with their default seats and equipment, so an organizer can plan an event before creating it.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "start_time": {"type": "string", "description": "Start time in ISO format"},
                "duration_minutes": {"type": "integer", "description": "Duration in minutes"},
            },
            "required": ["start_time", "duration_minutes"],
        },
    },
]


def send(reply):
    print(json.dumps(reply, separators=(",", ":")), flush=True)


def text_result(id, text, is_error):
    return {
        "jsonrpc": "2.0",
        "id": id,
        "result": {"content": [{"type": "text", "text": text}], "isError": is_error},
    }


def error_reply(id, code, message):
    return {"jsonrpc": "2.0", "id": id, "error": {"code": code, "message": message}}


def load_project_dependencies():
    try:
        from dotenv import load_dotenv

        load_dotenv(REPO_ROOT / ".env")
    except ImportError:
        pass
    try:
        from zoneinfo import ZoneInfo
        from src.services.auth import AuthenticationError
        from src.services.errors import ServiceError
        from src.services.factories import get_auth_service, get_events_service

        return (
            get_auth_service,
            get_events_service,
            ServiceError,
            AuthenticationError,
            ZoneInfo("Europe/Sofia"),
        )
    except ImportError as e:
        raise ImportError(f"Missing project dependency: {e}")


def parse_date_value(val: str, is_date_to: bool, sofia_tz):
    val_str = str(val).strip()
    if is_date_to and len(val_str) == 10:
        try:
            return date.fromisoformat(val_str)
        except ValueError:
            pass
    try:
        dt = datetime.fromisoformat(val_str)
    except Exception as e:
        raise ValueError(f"Invalid date/time '{val}': {e}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=sofia_tz)
    return dt


def handle(msg):
    method = msg.get("method")

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg["id"],
            "result": {
                "protocolVersion": msg.get("params", {}).get("protocolVersion"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "lectures", "version": "0.1.0"},
            },
        }

    if method == "notifications/initialized":
        return None

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": TOOLS}}

    if method == "tools/call":
        params = msg.get("params", {})
        name = params.get("name")
        args = params.get("arguments") or {}

        if name == "find_lecture":
            lecture = next((l for l in LECTURES if l["number"] == args.get("number")), None)
            if lecture is None:
                return text_result(
                    msg["id"],
                    f"There is no lecture {args.get('number')}. The course has lectures 1 to 10.",
                    True,
                )
            return text_result(
                msg["id"],
                f"Lecture {lecture['number']}: {lecture['title']}. Topics: {lecture['topics']}",
                False,
            )

        if name == "search_lectures":
            query = args.get("query", "").lower()
            found = [
                l
                for l in LECTURES
                if query in l["title"].lower() or query in l["topics"].lower()
            ]
            if not found:
                return text_result(
                    msg["id"], f'No lecture mentions "{args.get("query", "")}".', False
                )
            return text_result(
                msg["id"], "\n".join(f"{l['number']}. {l['title']}" for l in found), False
            )

        if name in (
            "list_upcoming_events",
            "get_event",
            "list_my_reservations",
            "find_free_rooms",
        ):
            try:
                (
                    get_auth_service,
                    get_events_service,
                    ServiceError,
                    AuthenticationError,
                    sofia_tz,
                ) = load_project_dependencies()
            except ImportError as e:
                return text_result(msg["id"], str(e), True)

            token = os.environ.get("MCP_TOKEN")
            if not token:
                return text_result(
                    msg["id"],
                    "Not authenticated: MCP_TOKEN is missing from environment",
                    True,
                )

            try:
                user = get_auth_service().get_user_from_token(token)
            except AuthenticationError as e:
                return text_result(msg["id"], f"Authentication failed: {e}", True)
            except Exception as e:
                print(f"Authentication exception: {e}", file=sys.stderr)
                return text_result(msg["id"], "Internal error", True)

            try:
                events_service = get_events_service()
                if name == "list_upcoming_events":
                    df = (
                        parse_date_value(
                            args["date_from"], is_date_to=False, sofia_tz=sofia_tz
                        )
                        if args.get("date_from") is not None
                        else None
                    )
                    dt = (
                        parse_date_value(
                            args["date_to"], is_date_to=True, sofia_tz=sofia_tz
                        )
                        if args.get("date_to") is not None
                        else None
                    )
                    room = args.get("room")
                    needs_equip = bool(args.get("needs_equipment", False))
                    result = events_service.get_upcoming_events(
                        user,
                        date_from=df,
                        date_to=dt,
                        room=room,
                        needs_equipment=needs_equip,
                    )
                    return text_result(msg["id"], json.dumps(result, default=str), False)

                if name == "get_event":
                    event_id = args.get("event_id")
                    if event_id is None:
                        return text_result(
                            msg["id"], "Missing required argument: event_id", True
                        )
                    try:
                        eid = int(event_id)
                    except (ValueError, TypeError):
                        return text_result(
                            msg["id"], "Invalid event_id: must be an integer", True
                        )
                    result = events_service.get_event_details(user, eid)
                    return text_result(msg["id"], json.dumps(result, default=str), False)

                if name == "list_my_reservations":
                    result = events_service.list_my_reservations(user)
                    return text_result(msg["id"], json.dumps(result, default=str), False)

                if name == "find_free_rooms":
                    st_raw = args.get("start_time")
                    duration = args.get("duration_minutes")
                    if st_raw is None or duration is None:
                        return text_result(
                            msg["id"],
                            "Missing required arguments: start_time and duration_minutes",
                            True,
                        )
                    st = parse_date_value(st_raw, is_date_to=False, sofia_tz=sofia_tz)
                    try:
                        dur = int(duration)
                    except (ValueError, TypeError):
                        return text_result(
                            msg["id"], "Invalid duration_minutes: must be an integer", True
                        )
                    result = events_service.find_free_rooms(
                        user, start_time=st, duration_minutes=dur
                    )
                    return text_result(msg["id"], json.dumps(result, default=str), False)

            except ServiceError as e:
                return text_result(msg["id"], str(e), True)
            except ValueError as e:
                return text_result(msg["id"], str(e), True)
            except Exception as e:
                print(f"Tool execution exception: {e}", file=sys.stderr)
                return text_result(msg["id"], "Internal error", True)

        return error_reply(msg["id"], -32602, f"Unknown tool: {name}")

    if "id" in msg:
        return error_reply(msg["id"], -32601, f"Unknown method: {method}")

    return None


def main():
    for line in sys.stdin:
        line = line.rstrip("\n")
        print(f"got: {line}", file=sys.stderr)

        reply = handle(json.loads(line))
        if reply is not None:
            send(reply)


if __name__ == "__main__":
    main()
