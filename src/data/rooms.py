from typing import Any

from psycopg.errors import UniqueViolation

from src.data.db import get_cursor, _active_connection


class RoomsRepository:
    def __init__(self, conn_str: str | None = None):
        self.conn_str = conn_str

    def lock_rooms_for_update(self, room_ids: list[int]) -> None:
        if _active_connection.get() is None:
            raise RuntimeError("lock_rooms_for_update called outside a transaction")
        if not room_ids:
            return
        sorted_ids = sorted(room_ids)
        sql = "SELECT 1 FROM rooms WHERE id = ANY(%s) ORDER BY id ASC FOR UPDATE;"
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (sorted_ids,))

    def list_rooms(self) -> list[dict[str, Any]]:
        sql = "SELECT id, name, default_seats, default_equipment FROM rooms ORDER BY name ASC;"
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql)
            return cur.fetchall()

    def get_room(self, room_id: int) -> dict[str, Any] | None:
        sql = "SELECT id, name, default_seats, default_equipment FROM rooms WHERE id = %s;"
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (room_id,))
            return cur.fetchone()

    def create_room(self, name: str, default_seats: int, default_equipment: int) -> dict[str, Any] | None:
        """None when a room with exactly this name exists."""
        sql = """
            INSERT INTO rooms (name, default_seats, default_equipment)
            VALUES (%s, %s, %s)
            ON CONFLICT (name) DO NOTHING
            RETURNING id, name, default_seats, default_equipment;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (name, default_seats, default_equipment))
            return cur.fetchone()

    def update_room_defaults(
        self, room_id: int, default_seats: int, default_equipment: int, name: str | None = None
    ) -> dict[str, Any] | str | None:
        """None when there is no such room, "name_taken" when another room has exactly this name."""
        sql = """
            UPDATE rooms
            SET default_seats = %s, default_equipment = %s, name = COALESCE(%s, name)
            WHERE id = %s
            RETURNING id, name, default_seats, default_equipment;
        """
        try:
            with get_cursor(self.conn_str) as cur:
                cur.execute(sql, (default_seats, default_equipment, name, room_id))
                return cur.fetchone()
        except UniqueViolation:
            return "name_taken"

    def room_has_events(self, room_id: int) -> bool:
        sql = "SELECT EXISTS (SELECT 1 FROM events WHERE room_id = %s) AS found;"
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (room_id,))
            return cur.fetchone()["found"]

    def delete_room(self, room_id: int) -> None:
        with get_cursor(self.conn_str) as cur:
            cur.execute("DELETE FROM rooms WHERE id = %s;", (room_id,))
