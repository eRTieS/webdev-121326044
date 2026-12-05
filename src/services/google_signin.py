"""Sign in with Google: the rules.

Google proves who the person is; this decides what that means for our accounts.
- the state must match, or nothing happens (AC-40);
- an email Google has not verified is never used (AC-41);
- a Google id we know signs in to its account (AC-44);
- an email that has a password account is linked only after that password is given (AC-42, AC-43);
- an unknown email gets a new account with the user role (AC-39).
A blocked person is signed in and sees the block message, as with a password.
"""
import hmac
import secrets
from typing import Any

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from src.services.auth import (
    NO_PASSWORD,
    AuthenticationError,
    AuthService,
    ValidationError,
    verify_password,
)

LINK_MAX_AGE_SECONDS = 600


class GoogleSignInService:
    def __init__(self, users_repo: Any, auth_service: AuthService, google_client: Any):
        self.users_repo = users_repo
        self.auth_service = auth_service
        self.google = google_client
        self.link_serializer = URLSafeTimedSerializer(auth_service.session_secret, salt="google-link")

    def start(self) -> tuple[str, str]:
        """A new state to keep in a cookie, and the address to send the visitor to."""
        state = secrets.token_urlsafe(32)
        return state, self.google.authorization_url(state)

    def complete(self, code: str | None, state: str | None, expected_state: str | None) -> dict[str, Any]:
        """Finish the sign-in. Returns {"status": "signed_in", "user", "token"} or
        {"status": "link_required", "link_token"}."""
        if not state or not expected_state or not hmac.compare_digest(state, expected_state):
            raise ValidationError("The sign-in with Google could not be checked. Try again")
        if not code:
            raise ValidationError("Google did not send a code. Try again")

        identity = self.google.fetch_identity(code)
        if not identity["email_verified"]:
            raise ValidationError("Google has not verified this email address")
        email = identity["email"].lower().strip()
        google_id = identity["sub"]

        known = self.users_repo.get_user_by_google_id(google_id)
        if known:
            return self._signed_in(known)

        existing = self.users_repo.get_user_by_email(email)
        if existing is None:
            user = self.users_repo.create_user(
                email=email, password_hash=NO_PASSWORD, role="user", is_blocked=False, google_id=google_id
            )
            return self._signed_in(user)
        if existing["google_id"]:
            raise ValidationError("This email is linked to a different Google account")
        return {"status": "link_required", "link_token": self.link_serializer.dumps({"email": email, "google_id": google_id})}

    def link(self, link_token: str | None, password: str | None) -> dict[str, Any]:
        """The visitor proves they own the password account; Google's id is then saved on it."""
        try:
            data = self.link_serializer.loads(link_token or "", max_age=LINK_MAX_AGE_SECONDS)
            email, google_id = data["email"], data["google_id"]
        except (BadSignature, SignatureExpired, KeyError):
            raise ValidationError("The link request has expired. Sign in with Google again") from None

        user = self.users_repo.get_user_by_email(email)
        if user is None or user["google_id"]:
            raise ValidationError("The link request is no longer valid. Sign in with Google again")
        if not password or not verify_password(password, user["password_hash"]):
            raise AuthenticationError("Wrong password")
        return self._signed_in(self.users_repo.set_google_id(user["id"], google_id))

    def _signed_in(self, user: dict[str, Any]) -> dict[str, Any]:
        return {"status": "signed_in", "user": user, "token": self.auth_service.create_session_token(user["id"])}
