"""Who is logged in to the dashboard. The browser keeps a random token in a cookie."""

import secrets
import time
from typing import Any, Dict, Optional

from fastapi import HTTPException, Request

from app.core.config import SESSION_COOKIE_NAME, SESSION_MAX_AGE
from app.database import db_session, remember


@remember
def _sessions() -> Dict[str, Dict[str, Any]]:
    with db_session() as conn:
        return {row["token"]: dict(row) for row in conn.execute("SELECT * FROM auth_sessions")}


def create_session(username: str) -> str:
    """Returns the token for the cookie."""
    token, now = secrets.token_urlsafe(32), int(time.time())
    with db_session() as conn:
        conn.execute("DELETE FROM auth_sessions WHERE expires_at < ?", (now,))
        conn.execute(
            "INSERT INTO auth_sessions (token, username, expires_at) VALUES (?, ?, ?)",
            (token, username, now + SESSION_MAX_AGE),
        )
    return token


def delete_session(token: str) -> None:
    with db_session() as conn:
        conn.execute("DELETE FROM auth_sessions WHERE token = ?", (token,))


def log_out_others(token: Optional[str] = None) -> None:
    """After a new password, everybody has to log in again. Only the browser with this token may stay."""
    with db_session() as conn:
        conn.execute("DELETE FROM auth_sessions WHERE token != ?", (token or "",))


def get_session_user(token: Optional[str]) -> Optional[str]:
    """Returns the name of the user, or None when the token is unknown or too old."""
    session = _sessions().get(token or "")
    return session["username"] if session and session["expires_at"] >= time.time() else None


async def require_auth(request: Request) -> str:
    """Used by every address that needs a login: Depends(require_auth)."""
    user = get_session_user(request.cookies.get(SESSION_COOKIE_NAME))
    if not user:
        raise HTTPException(401, "Unauthorized. Please log in.")
    return user
