from datetime import datetime
from typing import Any
from src.data.db import get_cursor, transaction, _active_connection

UPDATABLE_EVENT_COLUMNS = frozenset(
    {
        "title",
        "description",
        "room_id",
        "start_time",
        "duration_minutes",
        "seats",
        "equipment_count",
        "status",
        "reservation_open",
        "reservation_close",
        "published_at",
    }
)


class EventsRepository:
    def __init__(self, conn_str: str | None = None):
        self.conn_str = conn_str

    def get_upcoming_published_events(self, user_id: int | None = None) -> list[dict[str, Any]]:
        sql = """
            SELECT 
                e.id,
                e.title,
                e.description,
                e.start_time,
                e.duration_minutes,
                e.seats,
                e.equipment_count,
                e.status,
                r.name AS room_name,
                GREATEST(e.seats - (SELECT COUNT(*) FROM registrations reg WHERE reg.event_id = e.id), 0) AS free_seats,
                GREATEST(e.equipment_count - (SELECT COUNT(*) FROM equipment_bookings eb WHERE eb.event_id = e.id), 0) AS free_equipment,
                EXISTS(
                    SELECT 1 FROM registrations r2
                    WHERE r2.event_id = e.id AND r2.user_id = %s
                ) AS signed_up,
                EXISTS(
                    SELECT 1 FROM saved_events s
                    WHERE s.event_id = e.id AND s.user_id = %s
                ) AS saved
            FROM events e
            JOIN rooms r ON e.room_id = r.id
            WHERE e.status = 'published' AND e.start_time > NOW()
            ORDER BY e.start_time ASC;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (user_id, user_id))
            return cur.fetchall()

    def get_event(self, event_id: int) -> dict[str, Any] | None:
        sql = """
            SELECT id, title, status, seats, start_time, reservation_open, reservation_close, organizer_id
            FROM events
            WHERE id = %s;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (event_id,))
            return cur.fetchone()

    def get_event_with_details(self, event_id: int) -> dict[str, Any] | None:
        sql = """
            SELECT 
                e.id,
                e.title,
                e.description,
                e.organizer_id,
                e.room_id,
                r.name AS room_name,
                e.start_time,
                e.duration_minutes,
                e.seats,
                e.equipment_count,
                e.status,
                e.reservation_open,
                e.reservation_close,
                GREATEST(e.seats - (SELECT COUNT(*) FROM registrations reg WHERE reg.event_id = e.id), 0) AS free_seats,
                GREATEST(e.equipment_count - (SELECT COUNT(*) FROM equipment_bookings eb WHERE eb.event_id = e.id), 0) AS free_equipment
            FROM events e
            JOIN rooms r ON e.room_id = r.id
            WHERE e.id = %s;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (event_id,))
            return cur.fetchone()

    def get_user_reservations(self, user_id: int) -> list[dict[str, Any]]:
        sql = """
            SELECT 
                r.id AS registration_id,
                e.id AS event_id,
                e.title,
                rm.name AS room_name,
                e.start_time,
                e.duration_minutes,
                EXISTS(
                    SELECT 1 FROM equipment_bookings eb 
                    WHERE eb.event_id = e.id AND eb.user_id = %s
                ) AS has_equipment,
                r.created_at
            FROM registrations r
            JOIN events e ON r.event_id = e.id
            JOIN rooms rm ON e.room_id = rm.id
            WHERE r.user_id = %s
            ORDER BY e.start_time ASC;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (user_id, user_id))
            return cur.fetchall()

    def get_free_rooms(
        self, start_time: datetime, end_time: datetime, exclude_event_id: int | None = None
    ) -> list[dict[str, Any]]:
        """Rooms with no draft or published event in the range. `exclude_event_id` leaves one
        event out, so the event being edited does not block its own room."""
        sql = """
            SELECT id, name, default_seats, default_equipment
            FROM rooms
            WHERE id NOT IN (
                SELECT room_id FROM events
                WHERE room_id IS NOT NULL
                  AND status IN ('published', 'draft')
                  AND start_time < %s
                  AND (start_time + duration_minutes * interval '1 minute') > %s
                  AND (%s::int IS NULL OR id != %s)
            )
            ORDER BY name ASC;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (end_time, start_time, exclude_event_id, exclude_event_id))
            return cur.fetchall()

    def get_room_names(self) -> list[str]:
        sql = "SELECT name FROM rooms ORDER BY name ASC;"
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql)
            return [row["name"] for row in cur.fetchall()]

    def get_registration(self, user_id: int, event_id: int) -> dict[str, Any] | None:
        sql = """
            SELECT id, user_id, event_id, created_at
            FROM registrations
            WHERE user_id = %s AND event_id = %s;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (user_id, event_id))
            return cur.fetchone()

    def get_saved_event(self, user_id: int, event_id: int) -> dict[str, Any] | None:
        sql = """
            SELECT id, user_id, event_id, created_at
            FROM saved_events
            WHERE user_id = %s AND event_id = %s;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (user_id, event_id))
            return cur.fetchone()

    def get_equipment_booking(self, user_id: int, event_id: int) -> dict[str, Any] | None:
        sql = """
            SELECT id, user_id, event_id, created_at
            FROM equipment_bookings
            WHERE user_id = %s AND event_id = %s;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (user_id, event_id))
            return cur.fetchone()

    def create_registration_if_seat_free(
        self, user_id: int, event_id: int, book_equipment: bool = False
    ) -> tuple[str, dict[str, Any] | None]:
        """Returns ("created", row), ("created_with_equipment", row),
        ("created_without_equipment", row), ("duplicate", row),
        ("full", None) or ("missing", None).

        The seat and equipment counts are checked here under the same lock,
        because only a locked event row stops two people taking the last seat or laptop.
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(
                "SELECT seats, equipment_count FROM events WHERE id = %s FOR UPDATE;",
                (event_id,),
            )
            event = cur.fetchone()
            if event is None:
                return "missing", None
            cur.execute(
                "SELECT id, user_id, event_id, created_at FROM registrations WHERE user_id = %s AND event_id = %s;",
                (user_id, event_id),
            )
            existing = cur.fetchone()
            if existing:
                return "duplicate", existing
            cur.execute("SELECT COUNT(*) AS taken FROM registrations WHERE event_id = %s;", (event_id,))
            if cur.fetchone()["taken"] >= event["seats"]:
                return "full", None
            cur.execute(
                """
                INSERT INTO registrations (user_id, event_id)
                VALUES (%s, %s)
                RETURNING id, user_id, event_id, created_at;
                """,
                (user_id, event_id),
            )
            registration = cur.fetchone()

            if not book_equipment:
                return "created", registration

            cur.execute(
                "SELECT COUNT(*) AS taken FROM equipment_bookings WHERE event_id = %s;",
                (event_id,),
            )
            if cur.fetchone()["taken"] < event["equipment_count"]:
                cur.execute(
                    "INSERT INTO equipment_bookings (user_id, event_id) VALUES (%s, %s);",
                    (user_id, event_id),
                )
                return "created_with_equipment", registration
            else:
                return "created_without_equipment", registration

    def cancel_registration(self, user_id: int, event_id: int) -> tuple[str, bool]:
        """In one transaction, deletes the registration and its equipment booking.

        Returns ("missing", False) if no registration exists, or
        ("cancelled", was_full) reporting whether the event was full before the cancel.
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute("SELECT seats FROM events WHERE id = %s FOR UPDATE;", (event_id,))
            event = cur.fetchone()
            if event is None:
                return "missing", False
            cur.execute(
                "SELECT id FROM registrations WHERE user_id = %s AND event_id = %s;",
                (user_id, event_id),
            )
            if cur.fetchone() is None:
                return "missing", False
            cur.execute(
                "SELECT COUNT(*) AS taken FROM registrations WHERE event_id = %s;",
                (event_id,),
            )
            was_full = cur.fetchone()["taken"] >= event["seats"]
            cur.execute(
                "DELETE FROM equipment_bookings WHERE user_id = %s AND event_id = %s;",
                (user_id, event_id),
            )
            cur.execute(
                "DELETE FROM registrations WHERE user_id = %s AND event_id = %s;",
                (user_id, event_id),
            )
            return "cancelled", was_full

    def create_saved_event(self, user_id: int, event_id: int) -> dict[str, Any]:
        sql = """
            INSERT INTO saved_events (user_id, event_id)
            VALUES (%s, %s)
            ON CONFLICT (user_id, event_id) DO NOTHING
            RETURNING id, user_id, event_id, created_at;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (user_id, event_id))
            saved = cur.fetchone()
        # Saving twice is not an error: the event is simply already in the list
        return saved or self.get_saved_event(user_id, event_id)

    def delete_saved_event(self, user_id: int, event_id: int) -> bool:
        with get_cursor(self.conn_str) as cur:
            cur.execute(
                "DELETE FROM saved_events WHERE user_id = %s AND event_id = %s RETURNING id;",
                (user_id, event_id),
            )
            return cur.fetchone() is not None

    def get_saver_ids(self, event_id: int) -> list[int]:
        sql = "SELECT user_id FROM saved_events WHERE event_id = %s ORDER BY created_at ASC;"
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (event_id,))
            return [row["user_id"] for row in cur.fetchall()]

    def create_notifications(
        self, user_ids: list[int], event_id: int, message: str
    ) -> list[dict[str, Any]]:
        if not user_ids:
            return []
        with get_cursor(self.conn_str) as cur:
            created = []
            for uid in user_ids:
                cur.execute(
                    """
                    INSERT INTO notifications (user_id, event_id, message)
                    VALUES (%s, %s, %s)
                    RETURNING id, user_id, event_id, message, created_at;
                    """,
                    (uid, event_id, message),
                )
                created.append(cur.fetchone())
            return created

    def lock_event_for_update(self, event_id: int) -> dict[str, Any] | None:
        if _active_connection.get() is None:
            raise RuntimeError("lock_event_for_update called outside a transaction")
        sql = """
            SELECT id, organizer_id, room_id, title, description, start_time, duration_minutes,
                   seats, equipment_count, status, reservation_open, reservation_close
            FROM events
            WHERE id = %s
            FOR UPDATE;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (event_id,))
            return cur.fetchone()

    def check_room_overlap(
        self,
        room_id: int,
        start_time: datetime,
        duration_minutes: int,
        exclude_event_id: int | None = None,
    ) -> bool:
        sql = """
            SELECT 1 FROM events
            WHERE room_id = %s
              AND status IN ('draft', 'published')
              AND start_time < (%s::timestamptz + %s * interval '1 minute')
              AND (start_time + duration_minutes * interval '1 minute') > %s
        """
        params = [room_id, start_time, duration_minutes, start_time]
        if exclude_event_id is not None:
            sql += " AND id != %s"
            params.append(exclude_event_id)
        sql += " LIMIT 1;"
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, params)
            return cur.fetchone() is not None

    def insert_event(
        self,
        organizer_id: int,
        room_id: int,
        title: str,
        description: str | None,
        start_time: datetime,
        duration_minutes: int,
        seats: int,
        equipment_count: int,
        reservation_open: datetime | None,
        reservation_close: datetime | None,
        status: str,
    ) -> dict[str, Any]:
        sql = """
            INSERT INTO events (organizer_id, room_id, title, description, start_time, duration_minutes, seats, equipment_count, reservation_open, reservation_close, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id, organizer_id, room_id, title, description, start_time, duration_minutes, seats, equipment_count, status, reservation_open, reservation_close, created_at;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(
                sql,
                (
                    organizer_id,
                    room_id,
                    title,
                    description,
                    start_time,
                    duration_minutes,
                    seats,
                    equipment_count,
                    reservation_open,
                    reservation_close,
                    status,
                ),
            )
            return cur.fetchone()

    def update_event(self, event_id: int, fields: dict[str, Any]) -> dict[str, Any]:
        if not fields:
            raise ValueError("update_event needs at least one field")
        unknown = set(fields) - UPDATABLE_EVENT_COLUMNS
        if unknown:
            raise ValueError(f"update_event cannot set: {', '.join(sorted(unknown))}")
        set_clauses = []
        vals = []
        for k, v in fields.items():
            set_clauses.append(f"{k} = %s")
            vals.append(v)
        vals.append(event_id)
        sql = f"""
            UPDATE events
            SET {', '.join(set_clauses)}
            WHERE id = %s
            RETURNING id, organizer_id, room_id, title, description, start_time, duration_minutes, seats, equipment_count, status, reservation_open, reservation_close, created_at;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, vals)
            return cur.fetchone()

    def get_latest_registrations(self, event_id: int, limit: int) -> list[dict[str, Any]]:
        sql = """
            SELECT id, user_id, event_id, created_at
            FROM registrations
            WHERE event_id = %s
            ORDER BY created_at DESC, id DESC
            LIMIT %s;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (event_id, limit))
            return cur.fetchall()

    def get_latest_equipment_bookings(self, event_id: int, limit: int) -> list[dict[str, Any]]:
        sql = """
            SELECT id, user_id, event_id, created_at
            FROM equipment_bookings
            WHERE event_id = %s
            ORDER BY created_at DESC, id DESC
            LIMIT %s;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (event_id, limit))
            return cur.fetchall()

    def delete_registrations_by_ids(self, reg_ids: list[int]) -> None:
        if not reg_ids:
            return
        sql = "DELETE FROM registrations WHERE id = ANY(%s);"
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (reg_ids,))

    def delete_equipment_bookings_by_ids(self, booking_ids: list[int]) -> None:
        if not booking_ids:
            return
        sql = "DELETE FROM equipment_bookings WHERE id = ANY(%s);"
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (booking_ids,))

    def delete_registrations_for_event(self, event_id: int) -> None:
        sql = "DELETE FROM registrations WHERE event_id = %s;"
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (event_id,))

    def delete_equipment_bookings_for_event(self, event_id: int) -> None:
        sql = "DELETE FROM equipment_bookings WHERE event_id = %s;"
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (event_id,))

    def list_registrations(self, event_id: int) -> list[dict[str, Any]]:
        sql = """
            SELECT id, user_id
            FROM registrations
            WHERE event_id = %s
            ORDER BY created_at DESC, id DESC;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (event_id,))
            return cur.fetchall()

    def list_equipment_bookings(self, event_id: int) -> list[dict[str, Any]]:
        sql = """
            SELECT id, user_id
            FROM equipment_bookings
            WHERE event_id = %s
            ORDER BY created_at DESC, id DESC;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (event_id,))
            return cur.fetchall()

    def get_user_notifications(self, user_id: int) -> list[dict[str, Any]]:
        sql = """
            SELECT id, user_id, event_id, message, created_at
            FROM notifications
            WHERE user_id = %s
            ORDER BY created_at DESC, id DESC;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (user_id,))
            return cur.fetchall()

    def get_organizer_events(self, organizer_id: int) -> list[dict[str, Any]]:
        sql = """
            SELECT id, title, description, room_id, start_time, duration_minutes, seats, equipment_count, status, reservation_open, reservation_close, created_at
            FROM events
            WHERE organizer_id = %s
            ORDER BY start_time ASC;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (organizer_id,))
            return cur.fetchall()

    def list_active_events_of_organizer(self, organizer_id: int) -> list[dict[str, Any]]:
        """Draft or published events that have not finished yet."""
        sql = """
            SELECT id FROM events
            WHERE organizer_id = %s AND status IN ('draft', 'published')
              AND start_time + duration_minutes * interval '1 minute' > NOW()
            ORDER BY id ASC;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (organizer_id,))
            return cur.fetchall()

    def list_user_registrations(self, user_id: int) -> list[dict[str, Any]]:
        sql = "SELECT id, event_id FROM registrations WHERE user_id = %s ORDER BY event_id ASC;"
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (user_id,))
            return cur.fetchall()

    def list_user_equipment_bookings(self, user_id: int) -> list[dict[str, Any]]:
        sql = "SELECT id, event_id FROM equipment_bookings WHERE user_id = %s ORDER BY event_id ASC;"
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (user_id,))
            return cur.fetchall()

    # ---- Slice 5: laptop watchers, "reservation is open", announcements, admin event list ----

    def add_equipment_watcher(self, user_id: int, event_id: int) -> None:
        sql = """
            INSERT INTO equipment_watchers (user_id, event_id) VALUES (%s, %s)
            ON CONFLICT (user_id, event_id) DO NOTHING;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (user_id, event_id))

    def remove_equipment_watcher(self, user_id: int, event_id: int) -> bool:
        with get_cursor(self.conn_str) as cur:
            cur.execute("DELETE FROM equipment_watchers WHERE user_id = %s AND event_id = %s;", (user_id, event_id))
            return cur.rowcount == 1

    def pop_equipment_watchers(self, event_id: int) -> list[int]:
        """Take every watcher of the event off the list and return their ids, oldest first."""
        sql = "DELETE FROM equipment_watchers WHERE event_id = %s RETURNING user_id, created_at, id;"
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (event_id,))
            rows = sorted(cur.fetchall(), key=lambda r: (r["created_at"], r["id"]))
            return [r["user_id"] for r in rows]

    def lock_saved_events_not_announced(self, user_id: int) -> list[dict[str, Any]]:
        """The user's saved events whose "reservation is open" message has not been sent, locked so
        two page loads at the same time cannot both send it. Needs a transaction."""
        if _active_connection.get() is None:
            raise RuntimeError("lock_saved_events_not_announced called outside a transaction")
        sql = """
            SELECT s.id AS saved_id, e.id AS event_id, e.title, e.start_time, e.status, e.reservation_open
            FROM saved_events s
            JOIN events e ON e.id = s.event_id
            WHERE s.user_id = %s AND NOT s.open_notified
            ORDER BY s.id ASC
            FOR UPDATE OF s;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (user_id,))
            return cur.fetchall()

    def mark_open_notified(self, saved_ids: list[int]) -> None:
        if not saved_ids:
            return
        with get_cursor(self.conn_str) as cur:
            cur.execute("UPDATE saved_events SET open_notified = TRUE WHERE id = ANY(%s);", (saved_ids,))

    def get_announcements(self, now: datetime) -> list[dict[str, Any]]:
        """Published events that have not started, the most recently published first."""
        sql = """
            SELECT e.id, e.title, e.description, e.start_time, e.duration_minutes, r.name AS room_name,
                   COALESCE(e.published_at, e.created_at) AS published_at
            FROM events e
            JOIN rooms r ON r.id = e.room_id
            WHERE e.status = 'published' AND e.start_time > %s
            ORDER BY COALESCE(e.published_at, e.created_at) DESC, e.id DESC;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (now,))
            return cur.fetchall()

    def delete_event(self, event_id: int) -> bool:
        """Delete the row. Registrations, bookings, saves and watchers go with it; notifications stay."""
        with get_cursor(self.conn_str) as cur:
            cur.execute("DELETE FROM events WHERE id = %s;", (event_id,))
            return cur.rowcount == 1

    def list_all_events(self) -> list[dict[str, Any]]:
        sql = """
            SELECT e.id, e.title, e.status, e.start_time, e.duration_minutes, r.name AS room_name,
                   u.email AS organizer_email
            FROM events e
            JOIN rooms r ON r.id = e.room_id
            LEFT JOIN users u ON u.id = e.organizer_id
            ORDER BY e.start_time DESC, e.id DESC;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql)
            return cur.fetchall()

    def transaction(self):
        """One transaction for everything done inside it. Lock order: the event row first, then rooms by id."""
        return transaction(self.conn_str)
