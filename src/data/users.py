from typing import Any
from src.data.db import _active_connection, get_cursor

UPDATABLE_USER_COLUMNS = frozenset({"role", "is_blocked"})


class UsersRepository:
    def __init__(self, conn_str: str | None = None):
        self.conn_str = conn_str

    def create_user(
        self,
        email: str,
        password_hash: str,
        role: str = "user",
        is_blocked: bool = False,
        google_id: str | None = None,
    ) -> dict[str, Any]:
        sql = """
            INSERT INTO users (email, password_hash, role, is_blocked, google_id)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id, email, password_hash, role, is_blocked, google_id, created_at;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (email.lower().strip(), password_hash, role, is_blocked, google_id))
            return cur.fetchone()

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        sql = """
            SELECT id, email, password_hash, role, is_blocked, google_id, created_at
            FROM users
            WHERE email = %s;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (email.lower().strip(),))
            return cur.fetchone()

    def get_user_by_google_id(self, google_id: str) -> dict[str, Any] | None:
        sql = """
            SELECT id, email, password_hash, role, is_blocked, google_id, created_at
            FROM users
            WHERE google_id = %s;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (google_id,))
            return cur.fetchone()

    def set_google_id(self, user_id: int, google_id: str) -> dict[str, Any] | None:
        sql = """
            UPDATE users SET google_id = %s WHERE id = %s
            RETURNING id, email, password_hash, role, is_blocked, google_id, created_at;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (google_id, user_id))
            return cur.fetchone()

    def get_user_by_id(self, user_id: int) -> dict[str, Any] | None:
        sql = """
            SELECT id, email, password_hash, role, is_blocked, google_id, created_at
            FROM users
            WHERE id = %s;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (user_id,))
            return cur.fetchone()

    def list_users(self) -> list[dict[str, Any]]:
        """Every account, without the password hash, with the number of its active events (draft or
        published and not finished yet)."""
        sql = """
            SELECT u.id, u.email, u.role, u.is_blocked, (u.google_id IS NOT NULL) AS has_google,
                   u.created_at,
                   (SELECT COUNT(*) FROM events e
                    WHERE e.organizer_id = u.id AND e.status IN ('draft', 'published')
                      AND e.start_time + e.duration_minutes * interval '1 minute' > NOW())::int AS active_events
            FROM users u
            ORDER BY u.email ASC;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql)
            return cur.fetchall()

    def lock_admins_for_update(self) -> list[dict[str, Any]]:
        if _active_connection.get() is None:
            raise RuntimeError("lock_admins_for_update called outside a transaction")
        sql = "SELECT id, email, role, is_blocked FROM users WHERE role = 'admin' ORDER BY id ASC FOR UPDATE;"
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql)
            return cur.fetchall()

    def lock_user_for_update(self, user_id: int) -> dict[str, Any] | None:
        if _active_connection.get() is None:
            raise RuntimeError("lock_user_for_update called outside a transaction")
        sql = "SELECT id, email, role, is_blocked FROM users WHERE id = %s FOR UPDATE;"
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, (user_id,))
            return cur.fetchone()

    def update_user(self, user_id: int, fields: dict[str, Any]) -> dict[str, Any]:
        if not fields:
            raise ValueError("update_user needs at least one field")
        unknown = set(fields) - UPDATABLE_USER_COLUMNS
        if unknown:
            raise ValueError(f"update_user cannot set: {', '.join(sorted(unknown))}")
        set_clauses = [f"{column} = %s" for column in fields]
        sql = f"""
            UPDATE users SET {', '.join(set_clauses)}
            WHERE id = %s
            RETURNING id, email, role, is_blocked, (google_id IS NOT NULL) AS has_google, created_at;
        """
        with get_cursor(self.conn_str) as cur:
            cur.execute(sql, [*fields.values(), user_id])
            return cur.fetchone()

    def delete_user(self, user_id: int) -> bool:
        with get_cursor(self.conn_str) as cur:
            cur.execute("DELETE FROM users WHERE id = %s;", (user_id,))
            return cur.rowcount == 1
