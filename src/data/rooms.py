from typing import Any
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

    def update_room_defaults(self, room_id: int, default_seats: int, default_equipment: int) -> dict[str, Any] | None:
        sql = """
            UPDATE rooms
            SET default_seats = %s, default_equipment = %s
            WHERE id = %s
            RETURNING id, name, default_seats, default_equipment;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (default_seats, default_equipment, room_id))
            return cur.fetchone()
