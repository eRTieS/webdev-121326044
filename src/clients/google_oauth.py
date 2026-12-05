"""Client for Sign in with Google (OAuth 2.0 authorization code flow).

The only place that names Google's endpoints. Every failure raises a GoogleSignInError.
"""
import os
from typing import Any
from urllib.parse import urlencode

import httpx

from src.clients.errors import GoogleNotConfiguredError, GoogleSignInError

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
CALLBACK_PATH = "/api/auth/google/callback"


class GoogleOAuthClient:
    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        base_url: str | None = None,
        timeout_seconds: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ):
        self.client_id = client_id or os.environ.get("GOOGLE_CLIENT_ID")
        self.client_secret = client_secret or os.environ.get("GOOGLE_CLIENT_SECRET")
        base = base_url or os.environ.get("PUBLIC_BASE_URL") or "http://localhost:8000"
        self.redirect_uri = base.rstrip("/") + CALLBACK_PATH
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    def _require_config(self) -> None:
        if not self.client_id or not self.client_secret:
            raise GoogleNotConfiguredError("Sign in with Google is not set up")

    def authorization_url(self, state: str) -> str:
        self._require_config()
        query = urlencode({
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": "openid email",
            "state": state,
        })
        return f"{AUTH_URL}?{query}"

    def fetch_identity(self, code: str) -> dict[str, Any]:
        """Swap the code for the person's Google id, email and whether Google verified the email."""
        self._require_config()
        try:
            with httpx.Client(timeout=self.timeout_seconds, transport=self.transport) as http:
                token = http.post(TOKEN_URL, data={
                    "code": code,
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "redirect_uri": self.redirect_uri,
                    "grant_type": "authorization_code",
                })
                token.raise_for_status()
                access_token = token.json()["access_token"]
                info = http.get(USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"})
                info.raise_for_status()
                data = info.json()
            return {
                "sub": str(data["sub"]),
                "email": str(data["email"]),
                "email_verified": data.get("email_verified") is True,
            }
        except (httpx.HTTPError, KeyError, ValueError) as e:
            raise GoogleSignInError("Google did not accept the sign-in") from e
