"""Logging in to the dashboard, logging out, and changing the name or password."""

import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from app.core.auth import create_session, delete_session, get_session_user, log_out_others, require_auth
from app.core.config import DEFAULT_ADMIN_USERNAME, SESSION_COOKIE_NAME, SESSION_MAX_AGE
from app.core.visitors import address_of
from app.database import db_session, get_setting, hash_password, set_setting, verify_password

router = APIRouter(tags=["login"])

SHORTEST_PASSWORD = 8
MOST_WRONG_TRIES = 10  # then this visitor has to wait
WAIT_SECONDS = 10 * 60


class LoginRequest(BaseModel):
    username: str
    password: str


class CredentialsRequest(BaseModel):
    old_password: str
    new_username: Optional[str] = None
    new_password: Optional[str] = None


def _count_wrong_tries(visitor: str) -> int:
    """They are counted in the database, so that all workers count together."""
    with db_session() as conn:
        conn.execute("DELETE FROM wrong_logins WHERE tried_at < ?", (time.time() - WAIT_SECONDS,))
        return conn.execute("SELECT COUNT(*) FROM wrong_logins WHERE visitor = ?", (visitor,)).fetchone()[0]


@router.post("/api/settings/login")
@router.post("/api/login")
def login(account: LoginRequest, request: Request, response: Response):
    visitor = address_of(request)
    if _count_wrong_tries(visitor) >= MOST_WRONG_TRIES:
        raise HTTPException(429, "Too many wrong passwords. Please wait 10 minutes.")

    username = get_setting("admin_username", DEFAULT_ADMIN_USERNAME)
    if account.username != username or not verify_password(account.password, get_setting("admin_password_hash")):
        with db_session() as conn:
            conn.execute("INSERT INTO wrong_logins (visitor, tried_at) VALUES (?, ?)", (visitor, time.time()))
        raise HTTPException(401, "Invalid username or password")
    with db_session() as conn:
        conn.execute("DELETE FROM wrong_logins WHERE visitor = ?", (visitor,))
    response.set_cookie(
        SESSION_COOKIE_NAME, create_session(username), max_age=SESSION_MAX_AGE, httponly=True, samesite="lax",
        secure=False,  # the dashboard must also work without https, for example on localhost
    )
    return {"message": "Logged in successfully", "username": username}


@router.post("/api/settings/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if token:
        delete_session(token)
    response.delete_cookie(SESSION_COOKIE_NAME)
    return {"message": "Logged out successfully"}


@router.get("/api/settings/auth-check")
def auth_check(request: Request):
    username = get_session_user(request.cookies.get(SESSION_COOKIE_NAME))
    return {"authenticated": True, "username": username} if username else {"authenticated": False}


@router.post("/api/settings/change-credentials", dependencies=[Depends(require_auth)])
def change_credentials(change: CredentialsRequest, request: Request):
    if not verify_password(change.old_password, get_setting("admin_password_hash")):
        raise HTTPException(400, "Current password is incorrect")
    username, password = (change.new_username or "").strip(), (change.new_password or "").strip()
    if password and len(password) < SHORTEST_PASSWORD:
        raise HTTPException(400, f"New password must be at least {SHORTEST_PASSWORD} characters")

    if username:
        set_setting("admin_username", username)
    if password:
        set_setting("admin_password_hash", hash_password(password)[0])
        log_out_others(request.cookies.get(SESSION_COOKIE_NAME))
    return {"message": "Credentials updated successfully", "username": get_setting("admin_username")}
