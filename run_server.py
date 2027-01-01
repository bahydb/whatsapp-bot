"""
Starts the bot without Docker:

    python run_server.py

The settings come from the file .env next to this file.
"""

import os

import uvicorn

from app.core.env_file import load_env_file


def main() -> None:
    load_env_file()
    # In .env the address of the dashboard has the names that Docker needs.
    host = os.getenv("HOST") or os.getenv("BOT_BIND_IP") or "0.0.0.0"
    port = os.getenv("PORT") or os.getenv("BOT_PORT") or "8080"
    os.environ.update(HOST=host, PORT=port)
    uvicorn.run("app.main:app", host=host, port=int(port), log_level="info")


if __name__ == "__main__":
    main()
