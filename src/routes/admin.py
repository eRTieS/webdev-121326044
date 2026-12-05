from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Cookie, Depends, Query
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from pydantic import BaseModel

from src.routes.auth import get_auth_service, get_current_user
from src.routes.events import http_error
from src.services.account_admin import AccountAdminService
from src.services.auth import AuthenticationError, AuthService
from src.services.errors import ServiceError
from src.services.event_management import EventManagementService
from src.services.factories import get_account_admin_service, get_event_management_service

api_router = APIRouter(prefix="/api/admin", tags=["admin"])
page_router = APIRouter(tags=["admin"])

ADMIN_PAGE = Path(__file__).parent.parent / "static" / "admin.html"

NO_ACCESS_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>No access - Lab Booking</title>
    <link rel="stylesheet" href="/static/style.css">
</head>
<body>
    <div class="container">
        <div class="card" style="max-width: 480px; margin: 3rem auto;">
            <h1>You don't have access to this page</h1>
            <p style="margin: 1rem 0;">This page is for admins only.</p>
            <a class="btn btn-primary" href="/">Back to the events</a>
        </div>
    </div>
</body>
</html>
"""


class UpdateUserRequest(BaseModel):
    role: Literal["user", "organizer", "admin"] | None = None
    is_blocked: bool | None = None


@page_router.get("/admin")
def admin_page(
    session_token: Annotated[str | None, Cookie()] = None,
    auth_service: AuthService = Depends(get_auth_service),
):
    """The admin page. Someone who is not signed in goes to the sign-in page; anyone else who
    is not an admin gets the same page a link would never show them: 403."""
    user = None
    if session_token:
        try:
            user = auth_service.get_user_from_token(session_token)
        except AuthenticationError:
            user = None
    if user is None:
        return RedirectResponse("/", status_code=303)
    if user["role"] != "admin":
        return HTMLResponse(NO_ACCESS_PAGE, status_code=403)
    return FileResponse(ADMIN_PAGE)


@api_router.get("/users")
def list_users(
    current_user: dict[str, Any] = Depends(get_current_user),
    accounts: AccountAdminService = Depends(get_account_admin_service),
):
    try:
        return accounts.list_users(current_user)
    except ServiceError as e:
        raise http_error(e)


@api_router.patch("/users/{user_id}")
def update_user(
    user_id: int,
    body: UpdateUserRequest,
    confirm: bool = Query(default=False),
    current_user: dict[str, Any] = Depends(get_current_user),
    accounts: AccountAdminService = Depends(get_account_admin_service),
):
    try:
        return accounts.update_user(current_user, user_id, body.model_dump(exclude_none=True), confirm)
    except ServiceError as e:
        raise http_error(e)


@api_router.delete("/users/{user_id}")
def delete_user(
    user_id: int,
    confirm: bool = Query(default=False),
    current_user: dict[str, Any] = Depends(get_current_user),
    accounts: AccountAdminService = Depends(get_account_admin_service),
):
    try:
        return accounts.delete_user(current_user, user_id, confirm)
    except ServiceError as e:
        raise http_error(e)


@api_router.get("/events")
def list_all_events(
    current_user: dict[str, Any] = Depends(get_current_user),
    management: EventManagementService = Depends(get_event_management_service),
):
    try:
        return management.list_all_events(current_user)
    except ServiceError as e:
        raise http_error(e)
