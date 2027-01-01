"""
Forgot the password of the dashboard? This gives it a new one.

    with Docker:     docker exec -it waha-bot python scripts/reset_password.py
    without Docker:  python scripts/reset_password.py
"""

import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.env_file import load_env_file  # noqa: E402

load_env_file()  # first of all: it says in which folder the database is
from app.core.auth import log_out_others  # noqa: E402
from app.database import get_setting, hash_password, init_db, set_setting  # noqa: E402

init_db()
password = input("New password (leave empty for a random one): ").strip() or secrets.token_urlsafe(12)
set_setting("admin_password_hash", hash_password(password)[0])
log_out_others()
print(f"Done. Log in as {get_setting('admin_username')} with the password: {password}")
