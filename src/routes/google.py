from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from src.clients.errors import GoogleNotConfiguredError, GoogleSignInError
from src.routes.auth import COOKIE_NAME, UserResponse
from src.services.auth import AuthenticationError, ValidationError
from src.services.factories import get_google_signin_service
from src.services.google_signin import LINK_MAX_AGE_SECONDS, GoogleSignInService

router = APIRouter(prefix="/api/auth/google", tags=["auth"])

STATE_COOKIE = "google_state"
LINK_COOKIE = "google_link"


class LinkRequest(BaseModel):
    password: str


def set_cookie(response: Response, key: str, value: str, max_age: int | None = None) -> None:
    response.set_cookie(key=key, value=value, httponly=True, samesite="lax", secure=True, max_age=max_age)


def user_response(user: dict) -> UserResponse:
    return UserResponse(id=user["id"], email=user["email"], role=user["role"], is_blocked=user["is_blocked"])


def google_error(error: Exception) -> HTTPException:
    if isinstance(error, GoogleNotConfiguredError):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error))
    if isinstance(error, GoogleSignInError):
        return HTTPException(status.HTTP_502_BAD_GATEWAY, str(error))
    if isinstance(error, AuthenticationError):
        return HTTPException(status.HTTP_401_UNAUTHORIZED, str(error))
    return HTTPException(status.HTTP_400_BAD_REQUEST, str(error))


@router.get("/login")
def google_login(service: GoogleSignInService = Depends(get_google_signin_service)):
    try:
        state, url = service.start()
    except GoogleSignInError as e:
        raise google_error(e)
    response = RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER)
    set_cookie(response, STATE_COOKIE, state, max_age=LINK_MAX_AGE_SECONDS)
    return response


@router.get("/callback")
def google_callback(
    code: str | None = None,
    state: str | None = None,
    google_state: Annotated[str | None, Cookie()] = None,
    service: GoogleSignInService = Depends(get_google_signin_service),
):
    try:
        result = service.complete(code, state, google_state)
    except (ValidationError, GoogleSignInError) as e:
        raise google_error(e)
    if result["status"] == "link_required":
        response = RedirectResponse("/?google=link", status_code=status.HTTP_303_SEE_OTHER)
        set_cookie(response, LINK_COOKIE, result["link_token"], max_age=LINK_MAX_AGE_SECONDS)
    else:
        response = RedirectResponse("/", status_code=status.HTTP_303_SEE_OTHER)
        set_cookie(response, COOKIE_NAME, result["token"])
    response.delete_cookie(STATE_COOKIE)
    return response


@router.post("/link", response_model=UserResponse)
def google_link(
    payload: LinkRequest,
    response: Response,
    google_link: Annotated[str | None, Cookie()] = None,
    service: GoogleSignInService = Depends(get_google_signin_service),
):
    try:
        result = service.link(google_link, payload.password)
    except (ValidationError, AuthenticationError) as e:
        raise google_error(e)
    set_cookie(response, COOKIE_NAME, result["token"])
    response.delete_cookie(LINK_COOKIE)
    return user_response(result["user"])
