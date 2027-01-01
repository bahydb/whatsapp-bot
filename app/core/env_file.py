"""Reads the private file .env. (With Docker, docker-compose.yml passes these settings to the bot.)"""

import os
from pathlib import Path
from typing import Dict

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


def read_env_file(path: Path = ENV_FILE) -> Dict[str, str]:
    """Returns the lines NAME=value. When a name is there twice, the last one counts, like in Docker."""
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return {}
    settings = {}
    for line in lines:
        name, equals, value = line.strip().partition("=")
        if not equals or name.startswith("#"):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        settings[name.strip()] = value
    return settings


def load_env_file(path: Path = ENV_FILE) -> None:
    """Without Docker: gives the settings to this program. One that is set already stays as it is."""
    for name, value in read_env_file(path).items():
        os.environ.setdefault(name, value)
