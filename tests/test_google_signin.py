"""Sign in with Google (AC-39 to AC-45). Google is faked: no test calls it."""
import httpx
import pytest
from fastapi.testclient import TestClient

from src.clients.errors import GoogleNotConfiguredError, GoogleSignInError
from src.clients.google_oauth import GoogleOAuthClient
from src.main import app
from src.routes.auth import COOKIE_NAME, get_auth_service
from src.routes.google import LINK_COOKIE, STATE_COOKIE
from src.services.auth import (
    GOOGLE_ONLY_MESSAGE,
    NO_PASSWORD,
    AuthenticationError,
    AuthService,
    UserAlreadyExistsError,
    ValidationError,
    hash_password,
)
from src.services.factories import get_google_signin_service
from src.services.google_signin import GoogleSignInService
from tests.test_auth_service import FakeUsersRepository

PASSWORD = "Password123!"


class FakeGoogle:
    def __init__(self):
        self.identity = {"sub": "g-1", "email": "new@tu-sofia.bg", "email_verified": True}
        self.codes = []
        self.configured = True

    def authorization_url(self, state):
        if not self.configured:
            raise GoogleNotConfiguredError("Sign in with Google is not set up")
        return f"https://google.example/auth?state={state}"

    def fetch_identity(self, code):
        self.codes.append(code)
        if code == "bad":
            raise GoogleSignInError("Google did not accept the sign-in")
        return dict(self.identity)


@pytest.fixture
def users():
    return FakeUsersRepository()


@pytest.fixture
def google():
    return FakeGoogle()


@pytest.fixture
def auth(users):
    return AuthService(users, session_secret="test-secret", default_iterations=1000)


@pytest.fixture
def service(users, auth, google):
    return GoogleSignInService(users, auth, google)


def local_account(users, email="local@tu-sofia.bg", role="organizer", blocked=False):
    return users.create_user(email, hash_password(PASSWORD, iterations=1000), role=role, is_blocked=blocked)


# ---- the service ----

def test_AC_39_first_google_sign_in_creates_a_user_account(service, users, auth):
    """AC-39: a new email gets an account with the user role, Google's id, and a session."""
    state, url = service.start()
    assert state in url

    result = service.complete("code", state, state)

    assert result["status"] == "signed_in"
    assert [(u["email"], u["role"], u["google_id"]) for u in users.users.values()] == [("new@tu-sofia.bg", "user", "g-1")]
    assert auth.verify_session_token(result["token"]) == result["user"]["id"]
    assert users.users[1]["password_hash"] == NO_PASSWORD


@pytest.mark.parametrize("sent, expected", [(None, "s"), ("", "s"), ("wrong", "s"), ("s", None), ("s", "")])
def test_AC_40_a_wrong_or_missing_state_is_refused_and_nothing_is_created(service, users, google, sent, expected):
    """AC-40: a state that does not match refuses the sign-in before anything is created."""
    with pytest.raises(ValidationError):
        service.complete("code", sent, expected)
    assert users.users == {}
    assert google.codes == []  # Google was not even asked


def test_a_missing_code_is_refused(service, users):
    with pytest.raises(ValidationError, match="did not send a code"):
        service.complete(None, "s", "s")
    assert users.users == {}


def test_AC_41_an_unverified_email_creates_and_links_nothing(service, users, google):
    """AC-41: an email Google has not verified is refused, with no new and no linked account."""
    google.identity["email_verified"] = False
    with pytest.raises(ValidationError, match="not verified"):
        service.complete("code", "s", "s")
    assert users.users == {}

    local_account(users, email="new@tu-sofia.bg")
    with pytest.raises(ValidationError):
        service.complete("code", "s", "s")
    assert users.users[1]["google_id"] is None


def test_AC_42_an_existing_email_asks_for_the_password_and_a_wrong_one_links_nothing(service, users, google):
    """AC-42: a password account is not linked until its password is given; a wrong one is refused."""
    local_account(users, email="new@tu-sofia.bg")

    result = service.complete("code", "s", "s")

    assert result["status"] == "link_required" and "token" not in result
    for wrong in ("nope", "", None):
        with pytest.raises(AuthenticationError, match="Wrong password"):
            service.link(result["link_token"], wrong)
    assert users.users[1]["google_id"] is None


def test_AC_43_the_right_password_links_google_and_keeps_role_and_reservations(service, users, auth):
    """AC-43: after the right password the same account has Google's id and the same role."""
    account = local_account(users, email="new@tu-sofia.bg", role="organizer")
    link_token = service.complete("code", "s", "s")["link_token"]

    result = service.link(link_token, PASSWORD)

    assert result["user"]["id"] == account["id"]
    assert (users.users[1]["google_id"], users.users[1]["role"]) == ("g-1", "organizer")
    assert auth.verify_session_token(result["token"]) == account["id"]
    assert len(users.users) == 1


def test_a_link_request_that_is_forged_expired_or_used_twice_is_refused(service, users, auth, monkeypatch):
    local_account(users, email="new@tu-sofia.bg")
    link_token = service.complete("code", "s", "s")["link_token"]
    for bad in (None, "", "forged"):
        with pytest.raises(ValidationError, match="expired"):
            service.link(bad, PASSWORD)
    # A token signed for the session cookie is not a link token
    with pytest.raises(ValidationError, match="expired"):
        service.link(auth.create_session_token(1), PASSWORD)

    service.link(link_token, PASSWORD)
    with pytest.raises(ValidationError, match="no longer valid"):
        service.link(link_token, PASSWORD)  # the account has a Google id now

    users.users.clear()
    with pytest.raises(ValidationError, match="no longer valid"):
        service.link(link_token, PASSWORD)  # the account is gone

    monkeypatch.setattr("src.services.google_signin.LINK_MAX_AGE_SECONDS", -1)
    local_account(users, email="new@tu-sofia.bg")
    with pytest.raises(ValidationError, match="expired"):
        service.link(link_token, PASSWORD)


def test_AC_44_a_known_google_id_signs_in_to_the_same_account(service, users):
    """AC-44: signing in again with Google uses the same account and adds no row."""
    first = service.complete("code", "s", "s")
    second = service.complete("code", "s", "s")
    assert second["status"] == "signed_in" and second["user"]["id"] == first["user"]["id"]
    assert len(users.users) == 1


def test_a_google_id_signs_in_even_when_the_email_at_google_has_changed(service, users, google):
    service.complete("code", "s", "s")
    google.identity["email"] = "renamed@tu-sofia.bg"
    assert service.complete("code", "s", "s")["user"]["email"] == "new@tu-sofia.bg"


def test_an_email_linked_to_another_google_account_is_refused(service, users, google):
    service.complete("code", "s", "s")
    google.identity["sub"] = "g-2"
    with pytest.raises(ValidationError, match="different Google account"):
        service.complete("code", "s", "s")
    assert users.users[1]["google_id"] == "g-1"


def test_AC_45_registering_with_a_google_only_email_says_to_sign_in_with_google(service, users, auth):
    """AC-45: the local registration is refused with the message, and no row is added."""
    service.complete("code", "s", "s")
    with pytest.raises(UserAlreadyExistsError) as error:
        auth.register("new@tu-sofia.bg", "LongEnough1!")
    assert str(error.value) == GOOGLE_ONLY_MESSAGE == "This email already has an account. Sign in with Google"
    assert len(users.users) == 1


def test_registering_with_a_linked_password_account_keeps_the_ordinary_message(users, auth):
    account = local_account(users)
    users.set_google_id(account["id"], "g-9")
    with pytest.raises(UserAlreadyExistsError, match="An account with this email already exists"):
        auth.register("local@tu-sofia.bg", "LongEnough1!")


def test_AC_45_a_blocked_person_is_signed_in_and_sees_the_block_flag(service, users):
    """AC-45: a blocked account signs in with Google like with a password, and the page shows the block."""
    service.complete("code", "s", "s")
    users.users[1]["is_blocked"] = True
    result = service.complete("code", "s", "s")
    assert result["user"]["is_blocked"] is True


def test_a_google_only_account_cannot_sign_in_with_a_password(users, auth):
    users.create_user("g@tu-sofia.bg", NO_PASSWORD, google_id="g-1")
    for guess in ("!", "Password123!"):
        with pytest.raises(AuthenticationError):
            auth.authenticate("g@tu-sofia.bg", guess)


# ---- the client, with Google's servers replaced ----

def google_transport(calls, token_status=200, info=None):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.host == "oauth2.googleapis.com":
            if token_status != 200:
                return httpx.Response(token_status, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": "tok"})
        return httpx.Response(200, json=info if info is not None else {"sub": 77, "email": "A@x.bg", "email_verified": True})
    return httpx.MockTransport(handler)


def client_with(transport=None, **kw):
    return GoogleOAuthClient(client_id=kw.get("client_id", "cid"), client_secret=kw.get("client_secret", "sec"),
                             base_url="https://lab.example/", transport=transport)


def test_the_authorization_url_names_the_client_the_callback_and_the_state():
    url = client_with().authorization_url("abc")
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    for part in ("client_id=cid", "state=abc", "response_type=code", "scope=openid+email",
                 "redirect_uri=https%3A%2F%2Flab.example%2Fapi%2Fauth%2Fgoogle%2Fcallback"):
        assert part in url


def test_the_client_swaps_the_code_for_the_identity():
    calls = []
    identity = client_with(google_transport(calls)).fetch_identity("the-code")
    assert identity == {"sub": "77", "email": "A@x.bg", "email_verified": True}
    assert b"code=the-code" in calls[0].content and b"client_secret=sec" in calls[0].content
    assert calls[1].headers["authorization"] == "Bearer tok"


def test_an_email_google_does_not_confirm_as_verified_is_not_verified():
    for info in ({"sub": "1", "email": "a@x.bg"}, {"sub": "1", "email": "a@x.bg", "email_verified": "true"}):
        assert client_with(google_transport([], info=info)).fetch_identity("c")["email_verified"] is False


@pytest.mark.parametrize("kind", ["rejected", "incomplete", "network"])
def test_the_client_turns_every_failure_into_one_error(kind):
    if kind == "rejected":
        transport = google_transport([], token_status=400)
    elif kind == "incomplete":
        transport = google_transport([], info={"email": "a@x.bg"})
    else:
        def boom(request):
            raise httpx.ConnectError("down")
        transport = httpx.MockTransport(boom)
    with pytest.raises(GoogleSignInError):
        client_with(transport).fetch_identity("c")


def test_the_client_without_credentials_says_it_is_not_set_up(monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    bare = GoogleOAuthClient()
    assert bare.redirect_uri == "http://localhost:8000/api/auth/google/callback"
    with pytest.raises(GoogleNotConfiguredError):
        bare.authorization_url("s")
    with pytest.raises(GoogleNotConfiguredError):
        bare.fetch_identity("c")
    with pytest.raises(GoogleNotConfiguredError):
        client_with(client_secret="").authorization_url("s")


# ---- over HTTP ----

@pytest.fixture
def api(users, auth, google):
    app.dependency_overrides[get_auth_service] = lambda: auth
    app.dependency_overrides[get_google_signin_service] = lambda: GoogleSignInService(users, auth, google)
    yield TestClient(app, base_url="https://testserver", follow_redirects=False)
    app.dependency_overrides.clear()


def start(api):
    resp = api.get("/api/auth/google/login")
    assert resp.status_code == 303 and resp.headers["location"].startswith("https://google.example/auth")
    return resp.cookies[STATE_COOKIE]


def test_the_login_route_sends_the_visitor_to_google_with_a_state_cookie(api):
    resp = api.get("/api/auth/google/login")
    state = resp.cookies[STATE_COOKIE]
    assert resp.headers["location"] == f"https://google.example/auth?state={state}"


def test_the_login_route_says_so_when_google_is_not_set_up(api, google):
    google.configured = False
    resp = api.get("/api/auth/google/login")
    assert (resp.status_code, resp.json()["detail"]) == (503, "Sign in with Google is not set up")


def test_AC_39_the_callback_creates_the_account_and_sets_the_session_cookie(api, users):
    """AC-39 over HTTP."""
    state = start(api)
    resp = api.get(f"/api/auth/google/callback?code=c&state={state}")
    assert (resp.status_code, resp.headers["location"]) == (303, "/")
    assert COOKIE_NAME in resp.cookies
    assert [(u["email"], u["google_id"]) for u in users.users.values()] == [("new@tu-sofia.bg", "g-1")]
    assert api.get("/api/auth/me").json()["email"] == "new@tu-sofia.bg"


@pytest.mark.parametrize("query", ["code=c&state=wrong", "code=c", "state=x"])
def test_AC_40_a_bad_state_over_http_is_a_400_with_no_row_and_no_cookie(api, users, query):
    """AC-40 over HTTP."""
    start(api)
    resp = api.get(f"/api/auth/google/callback?{query}")
    assert resp.status_code == 400
    assert COOKIE_NAME not in resp.cookies and users.users == {}


def test_AC_40_a_callback_without_the_state_cookie_is_a_400(users, auth, google):
    app.dependency_overrides[get_auth_service] = lambda: auth
    app.dependency_overrides[get_google_signin_service] = lambda: GoogleSignInService(users, auth, google)
    try:
        resp = TestClient(app, base_url="https://testserver", follow_redirects=False).get("/api/auth/google/callback?code=c&state=x")
    finally:
        app.dependency_overrides.clear()
    assert resp.status_code == 400 and users.users == {}


def test_AC_41_an_unverified_email_over_http_is_a_400(api, users, google):
    """AC-41 over HTTP."""
    google.identity["email_verified"] = False
    state = start(api)
    resp = api.get(f"/api/auth/google/callback?code=c&state={state}")
    assert resp.status_code == 400 and COOKIE_NAME not in resp.cookies and users.users == {}


def test_a_failure_at_google_is_a_502(api):
    state = start(api)
    resp = api.get(f"/api/auth/google/callback?code=bad&state={state}")
    assert (resp.status_code, resp.json()["detail"]) == (502, "Google did not accept the sign-in")


def test_AC_42_AC_43_linking_over_http(api, users):
    """AC-42 and AC-43 over HTTP: the password is asked for, a wrong one links nothing, the right one does."""
    local_account(users, email="new@tu-sofia.bg", role="organizer")
    state = start(api)
    resp = api.get(f"/api/auth/google/callback?code=c&state={state}")
    assert resp.headers["location"] == "/?google=link"
    assert LINK_COOKIE in resp.cookies and COOKIE_NAME not in resp.cookies

    wrong = api.post("/api/auth/google/link", json={"password": "nope"})
    assert (wrong.status_code, wrong.json()["detail"]) == (401, "Wrong password")
    assert users.users[1]["google_id"] is None and COOKIE_NAME not in wrong.cookies

    right = api.post("/api/auth/google/link", json={"password": PASSWORD})
    assert right.status_code == 200 and right.json()["role"] == "organizer"
    assert users.users[1]["google_id"] == "g-1" and COOKIE_NAME in right.cookies


def test_linking_without_a_pending_request_is_a_400(api):
    resp = api.post("/api/auth/google/link", json={"password": PASSWORD})
    assert resp.status_code == 400


def test_AC_44_AC_45_again_with_google_and_local_registration_over_http(api, users):
    """AC-44 and AC-45 over HTTP."""
    for _ in range(2):
        state = start(api)
        assert api.get(f"/api/auth/google/callback?code=c&state={state}").headers["location"] == "/"
    assert len(users.users) == 1

    resp = api.post("/api/auth/register", json={"email": "new@tu-sofia.bg", "password": "LongEnough1!"})
    assert (resp.status_code, resp.json()["detail"]) == (400, "This email already has an account. Sign in with Google")
    assert len(users.users) == 1

    users.users[1]["is_blocked"] = True
    state = start(api)
    api.get(f"/api/auth/google/callback?code=c&state={state}")
    assert api.get("/api/auth/me").json()["is_blocked"] is True
