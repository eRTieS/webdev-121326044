"""Accounts for admins (AC-29 to AC-32), tested with in-memory fakes."""
import pytest
from src.services.account_admin import AccountAdminService
from src.services.errors import (
    BlockedUserError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from tests.test_event_management_service import START, FakeRepo

LAST_ADMIN = "At least one admin must remain"
ADMIN = {"id": 1, "role": "admin", "is_blocked": False}
STUDENT = {"id": 5, "role": "user", "is_blocked": False}


class FakeEvents(FakeRepo):
    """The event fake, plus what the account rules ask of the data layer."""

    def __init__(self):
        super().__init__()
        self.savers = {}  # event_id -> user ids
        self.watchers = {}  # event_id -> user ids who asked about laptops

    def list_active_events_of_organizer(self, organizer_id):
        return [
            {"id": e["id"]} for e in sorted(self.events.values(), key=lambda e: e["id"])
            if e["organizer_id"] == organizer_id and e["status"] in ("draft", "published")
        ]

    def list_user_registrations(self, user_id):
        return [r for r in self.registrations if r["user_id"] == user_id]

    def list_user_equipment_bookings(self, user_id):
        return [b for b in self.bookings if b["user_id"] == user_id]

    def pop_equipment_watchers(self, event_id):
        return self.watchers.pop(event_id, [])

    def get_saver_ids(self, event_id):
        return self.savers.get(event_id, [])


class FakeUsers:
    def __init__(self, events):
        self.events = events
        self.users = {
            1: {"id": 1, "email": "admin@x.bg", "role": "admin", "is_blocked": False},
            2: {"id": 2, "email": "second@x.bg", "role": "admin", "is_blocked": False},
            3: {"id": 3, "email": "organizer@x.bg", "role": "organizer", "is_blocked": False},
            5: {"id": 5, "email": "student@x.bg", "role": "user", "is_blocked": False},
        }

    def list_users(self):
        return [dict(u, active_events=0) for u in self.users.values()]

    def lock_admins_for_update(self):
        assert self.events.in_transaction
        return [dict(u) for u in self.users.values() if u["role"] == "admin"]

    def lock_user_for_update(self, user_id):
        assert self.events.in_transaction
        user = self.users.get(user_id)
        return dict(user) if user else None

    def update_user(self, user_id, fields):
        assert self.events.in_transaction
        self.users[user_id].update(fields)
        return dict(self.users[user_id])

    def delete_user(self, user_id):
        assert self.events.in_transaction
        del self.users[user_id]
        return True


@pytest.fixture
def events():
    return FakeEvents()


@pytest.fixture
def users(events):
    return FakeUsers(events)


@pytest.fixture
def service(users, events):
    return AccountAdminService(users, events)


def only_admin(users):
    del users.users[2]


# ---- AC-29: the last admin ----


@pytest.mark.parametrize("data", [{"role": "user"}, {"is_blocked": True}, {"role": "organizer", "is_blocked": True}])
def test_AC_29_the_only_admin_cannot_demote_or_block_themselves(service, users, data):
    """AC-29: the only admin cannot demote or block their own account."""
    only_admin(users)
    before = dict(users.users[1])
    with pytest.raises(ConflictError, match=LAST_ADMIN):
        service.update_user(ADMIN, 1, data)
    assert users.users[1] == before


def test_AC_29_the_only_admin_cannot_delete_themselves(service, users):
    """AC-29: the only admin cannot delete their own account."""
    only_admin(users)
    with pytest.raises(ConflictError, match=LAST_ADMIN):
        service.delete_user(ADMIN, 1)
    assert 1 in users.users


def test_the_last_admin_rule_does_not_depend_on_who_asks(service, users):
    only_admin(users)
    with pytest.raises(ConflictError, match=LAST_ADMIN):
        service.update_user({"id": 9, "role": "admin", "is_blocked": False}, 1, {"role": "user"})


def test_an_admin_can_leave_when_another_active_admin_remains(service, users):
    assert service.update_user(ADMIN, 1, {"role": "user"})["role"] == "user"
    assert users.users[1]["role"] == "user"
    assert service.update_user(ADMIN, 2, {"is_blocked": False})["is_blocked"] is False


def test_a_blocked_second_admin_does_not_count_as_a_remaining_admin(service, users):
    users.users[2]["is_blocked"] = True
    with pytest.raises(ConflictError, match=LAST_ADMIN):
        service.update_user(ADMIN, 1, {"role": "user"})
    with pytest.raises(ConflictError, match=LAST_ADMIN):
        service.delete_user(ADMIN, 1)


def test_deleting_a_blocked_admin_is_allowed_when_it_is_not_the_last_active_one(service, users):
    users.users[2]["is_blocked"] = True
    assert service.delete_user(ADMIN, 2) == {"message": "Account deleted"}
    assert 2 not in users.users


def test_another_admin_can_delete_an_admin(service, users):
    service.delete_user(ADMIN, 2)
    assert 2 not in users.users


# ---- AC-30: blocking frees reservations ----


def test_AC_30_blocking_a_user_removes_their_seat_and_laptop_and_tells_them(service, users, events):
    """AC-30: blocking a user removes their seat and laptop and tells them."""
    events.add_event(event_id=1, seats=2, equipment=1, title="Lab")
    events.register(1, 5, laptop=True)
    events.register(1, 6)

    result = service.update_user(ADMIN, 5, {"is_blocked": True})

    assert result["is_blocked"] is True and users.users[5]["is_blocked"] is True
    assert events.users_with_seat(1) == [6]
    assert events.users_with_laptop(1) == []
    assert events.told() == {
        ((5,), "Your reservation for Lab on 1 Mar 2027 at 12:00 was removed because your account was blocked"),
    }


def test_blocking_tells_those_who_saved_a_full_event_that_a_seat_opened(service, events):
    events.add_event(event_id=1, seats=1, title="Lab")
    events.register(1, 5)
    events.savers[1] = [7, 8]
    service.update_user(ADMIN, 5, {"is_blocked": True})
    assert ((7, 8), "Lab on 1 Mar 2027 at 12:00: a seat has opened up") in events.told()


@pytest.mark.parametrize("seats, status, savers", [(5, "published", [7]), (1, "draft", [7]), (1, "published", [])])
def test_nobody_is_told_about_a_seat_unless_a_full_published_event_has_savers(service, events, seats, status, savers):
    events.add_event(event_id=1, seats=seats, status=status)
    events.register(1, 5)
    events.savers[1] = savers
    service.update_user(ADMIN, 5, {"is_blocked": True})
    assert all("seat has opened up" not in message for _, message in events.told())


def test_blocking_someone_without_reservations_changes_only_the_flag(service, users, events):
    service.update_user(ADMIN, 5, {"is_blocked": True})
    assert users.users[5]["is_blocked"] is True
    assert events.notifications == []
    assert service.update_user(ADMIN, 5, {"is_blocked": False})["is_blocked"] is False


def test_an_edit_that_changes_nothing_is_not_an_error(service, events):
    events.add_event(event_id=1)
    events.register(1, 5)
    assert service.update_user(ADMIN, 5, {"role": "user", "is_blocked": False})["role"] == "user"
    assert events.users_with_seat(1) == [5]


# ---- AC-31: deleting an organizer with active events ----


def test_AC_31_deleting_an_organizer_with_an_active_event_warns_first_then_cancels_it(service, users, events):
    """AC-31: deleting an organizer with an active event warns first, then cancels the event."""
    events.add_event(event_id=1, organizer_id=3, title="Lab")
    events.register(1, 5, laptop=True)

    with pytest.raises(ConflictError, match="has 1 active event. Confirm to cancel it"):
        service.delete_user(ADMIN, 3)
    assert 3 in users.users and events.events[1]["status"] == "published"
    assert events.notifications == []

    assert service.delete_user(ADMIN, 3, confirm=True) == {"message": "Account deleted"}
    assert 3 not in users.users
    assert events.events[1]["status"] == "cancelled"
    assert events.users_with_seat(1) == [] and events.users_with_laptop(1) == []
    assert events.told() == {((5,), "The event Lab on 1 Mar 2027 at 12:00 has been cancelled")}


def test_the_warning_counts_several_events_and_ignores_cancelled_ones(service, users, events):
    events.add_event(event_id=1, organizer_id=3)
    events.add_event(event_id=2, organizer_id=3, room_id=2, status="draft")
    events.add_event(event_id=3, organizer_id=3, room_id=1, status="cancelled")
    with pytest.raises(ConflictError, match="has 2 active events. Confirm to cancel them"):
        service.delete_user(ADMIN, 3)
    service.delete_user(ADMIN, 3, confirm=True)
    assert [events.events[i]["status"] for i in (1, 2, 3)] == ["cancelled", "cancelled", "cancelled"]


def test_blocking_an_organizer_with_active_events_needs_the_same_confirmation(service, users, events):
    events.add_event(event_id=1, organizer_id=3)
    events.register(1, 5)
    with pytest.raises(ConflictError, match="active event"):
        service.update_user(ADMIN, 3, {"is_blocked": True})
    assert users.users[3]["is_blocked"] is False
    service.update_user(ADMIN, 3, {"is_blocked": True}, confirm=True)
    assert users.users[3]["is_blocked"] is True
    assert events.events[1]["status"] == "cancelled"


def test_deleting_someone_frees_their_seats_without_telling_them(service, users, events):
    events.add_event(event_id=1, seats=1, equipment=1)
    events.register(1, 5, laptop=True)
    events.savers[1] = [7]
    service.delete_user(ADMIN, 5)
    assert 5 not in users.users
    assert events.users_with_seat(1) == [] and events.users_with_laptop(1) == []
    assert [users_ for users_, _ in events.told()] == [(7,)]


# ---- AC-32: promotion ----


def test_AC_32_an_admin_promotes_a_user_to_admin(service, users):
    """AC-32: an admin promotes a user to admin."""
    assert service.update_user(ADMIN, 5, {"role": "admin"})["role"] == "admin"
    assert users.users[5]["role"] == "admin"
    assert service.list_users({"id": 5, "role": "admin", "is_blocked": False})


# ---- who may do what, and bad input ----


def test_only_admins_manage_accounts(service, users):
    for who in (STUDENT, {"id": 3, "role": "organizer", "is_blocked": False}):
        with pytest.raises(ForbiddenError):
            service.list_users(who)
        with pytest.raises(ForbiddenError):
            service.update_user(who, 5, {"role": "admin"})
        with pytest.raises(ForbiddenError):
            service.delete_user(who, 5)
    assert users.users[5]["role"] == "user"


def test_a_blocked_admin_cannot_manage_accounts(service):
    blocked = {"id": 1, "role": "admin", "is_blocked": True}
    for call in (
        lambda: service.list_users(blocked),
        lambda: service.update_user(blocked, 5, {"role": "admin"}),
        lambda: service.delete_user(blocked, 5),
    ):
        with pytest.raises(BlockedUserError):
            call()


def test_unknown_accounts_are_not_found(service):
    with pytest.raises(NotFoundError, match="Account not found"):
        service.update_user(ADMIN, 99, {"role": "user"})
    with pytest.raises(NotFoundError, match="Account not found"):
        service.delete_user(ADMIN, 99)


@pytest.mark.parametrize("data, message", [
    ({"role": "superuser"}, "Role must be"),
    ({"is_blocked": "yes"}, "Blocked must be true or false"),
    ({}, "Nothing to change"),
])
def test_bad_updates_are_validation_errors(service, users, data, message):
    before = dict(users.users[5])
    with pytest.raises(ValidationError, match=message):
        service.update_user(ADMIN, 5, data)
    assert users.users[5] == before


def test_every_change_runs_in_one_transaction(service, events):
    service.update_user(ADMIN, 5, {"role": "organizer"})
    service.delete_user(ADMIN, 5)
    assert events.transactions == 2


def test_blocking_someone_with_a_laptop_tells_those_waiting_for_one(service, events):
    events.add_event(event_id=1, seats=5, equipment=1, title="Lab")
    events.register(1, 5, laptop=True)
    events.watchers[1] = [7, 5]  # the blocked person is not told about their own laptop
    service.update_user(ADMIN, 5, {"is_blocked": True})
    assert ((7,), "A laptop has become free for Lab on 1 Mar 2027 at 12:00") in events.told()
    assert 1 not in events.watchers


def test_blocking_someone_with_a_laptop_when_nobody_is_waiting_tells_nobody_else(service, events):
    events.add_event(event_id=1, seats=5, equipment=1)
    events.register(1, 5, laptop=True)
    service.update_user(ADMIN, 5, {"is_blocked": True})
    assert [users for users, _ in events.told()] == [(5,)]
