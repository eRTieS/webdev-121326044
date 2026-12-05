"""Accounts for admins: roles, blocking and deleting.

Rules here: at least one active admin always remains; blocking or deleting a person frees their
seats and laptops; if they run events, those are cancelled, and the admin must confirm first.

Lock order, always: the admin rows, then the target account, then event rows by ascending id.
"""
from typing import Any

from src.services.errors import (
    BlockedUserError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from src.services.event_management import cancel_locked_event
from src.services.events import format_sofia_time

ROLES = ("user", "organizer", "admin")
LAST_ADMIN = "At least one admin must remain"


class AccountAdminService:
    def __init__(self, users_repo: Any, events_repo: Any):
        self.users_repo = users_repo
        self.events_repo = events_repo

    def list_users(self, admin: dict[str, Any]) -> list[dict[str, Any]]:
        self._require_admin(admin)
        return self.users_repo.list_users()

    def update_user(
        self, admin: dict[str, Any], user_id: int, data: dict[str, Any], confirm: bool = False
    ) -> dict[str, Any]:
        """Change a role and/or the blocked flag. Blocking someone who runs active events needs
        `confirm`, because it cancels them."""
        self._require_admin(admin)
        changes = {}
        if "role" in data:
            if data["role"] not in ROLES:
                raise ValidationError("Role must be user, organizer or admin")
            changes["role"] = data["role"]
        if "is_blocked" in data:
            if not isinstance(data["is_blocked"], bool):
                raise ValidationError("Blocked must be true or false")
            changes["is_blocked"] = data["is_blocked"]
        if not changes:
            raise ValidationError("Nothing to change")

        with self.events_repo.transaction():
            admins = self.users_repo.lock_admins_for_update()
            target = self._lock_target(user_id)
            changes = {k: v for k, v in changes.items() if v != target[k]}
            if not changes:
                return self._public(target)
            leaves_admin_duty = target["role"] == "admin" and not target["is_blocked"] and (
                changes.get("role", "admin") != "admin" or changes.get("is_blocked") is True
            )
            if leaves_admin_duty:
                self._keep_one_admin(admins, target)
            blocking = changes.get("is_blocked") is True
            if blocking:
                self._cancel_own_events(target, confirm)
                self._release_reservations(target, notify=True)
            return self.users_repo.update_user(user_id, changes)

    def delete_user(
        self, admin: dict[str, Any], user_id: int, confirm: bool = False
    ) -> dict[str, str]:
        self._require_admin(admin)
        with self.events_repo.transaction():
            admins = self.users_repo.lock_admins_for_update()
            target = self._lock_target(user_id)
            if target["role"] == "admin" and not target["is_blocked"]:
                self._keep_one_admin(admins, target)
            self._cancel_own_events(target, confirm)
            # The person is going away, so there is nobody to tell about their own reservations
            self._release_reservations(target, notify=False)
            self.users_repo.delete_user(user_id)
        return {"message": "Account deleted"}

    # ---- helpers ----

    def _require_admin(self, user: dict[str, Any]) -> None:
        if user.get("is_blocked"):
            raise BlockedUserError("Your account is blocked")
        if user.get("role") != "admin":
            raise ForbiddenError("Only an admin can manage accounts")

    def _lock_target(self, user_id: int) -> dict[str, Any]:
        target = self.users_repo.lock_user_for_update(user_id)
        if target is None:
            raise NotFoundError("Account not found")
        return target

    def _keep_one_admin(self, admins: list[dict[str, Any]], target: dict[str, Any]) -> None:
        others = [a for a in admins if a["id"] != target["id"] and not a["is_blocked"]]
        if not others:
            raise ConflictError(LAST_ADMIN)

    def _cancel_own_events(self, target: dict[str, Any], confirm: bool) -> None:
        active = self.events_repo.list_active_events_of_organizer(target["id"])
        if not active:
            return
        if not confirm:
            count = len(active)
            noun = "event" if count == 1 else "events"
            raise ConflictError(
                f"This organizer has {count} active {noun}. Confirm to cancel "
                f"{'it' if count == 1 else 'them'} and everyone signed up will be told"
            )
        for row in active:
            event = self.events_repo.lock_event_for_update(row["id"])
            cancel_locked_event(self.events_repo, event)

    def _release_reservations(self, target: dict[str, Any], notify: bool) -> None:
        """Free the person's seats and laptops. When a seat opens in a full event, everyone who
        saved it is told, as when a person cancels."""
        registrations = self.events_repo.list_user_registrations(target["id"])
        bookings = self.events_repo.list_user_equipment_bookings(target["id"])
        for event_id in sorted({r["event_id"] for r in registrations}):
            event = self.events_repo.lock_event_for_update(event_id)
            when = format_sofia_time(event["start_time"])
            was_full = len(self.events_repo.list_registrations(event_id)) >= event["seats"]
            self.events_repo.delete_registrations_by_ids(
                [r["id"] for r in registrations if r["event_id"] == event_id]
            )
            self.events_repo.delete_equipment_bookings_by_ids(
                [b["id"] for b in bookings if b["event_id"] == event_id]
            )
            if notify:
                self.events_repo.create_notifications(
                    [target["id"]], event_id,
                    f"Your reservation for {event['title']} on {when} was removed because your account was blocked",
                )
            if any(b["event_id"] == event_id for b in bookings):
                watchers = [w for w in self.events_repo.pop_equipment_watchers(event_id) if w != target["id"]]
                if watchers:
                    self.events_repo.create_notifications(
                        watchers, event_id, f"A laptop has become free for {event['title']} on {when}"
                    )
            if was_full and event["status"] == "published":
                savers = self.events_repo.get_saver_ids(event_id)
                if savers:
                    self.events_repo.create_notifications(
                        savers, event_id, f"{event['title']} on {when}: a seat has opened up"
                    )

    def _public(self, user: dict[str, Any]) -> dict[str, Any]:
        return {k: user[k] for k in ("id", "email", "role", "is_blocked")}
