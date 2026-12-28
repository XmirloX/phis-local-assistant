"""Correlated, local control messages for a turn or confirmation."""
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any


def new_id() -> str:
    return uuid.uuid4().hex


def control_path(directory: Path, token: str) -> Path:
    if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token):
        raise ValueError("Identificatore di controllo non valido.")
    return directory / (token + ".json")


def write_control(directory: Path, token: str, value: Any) -> None:
    path = control_path(directory, token)
    directory.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix("." + new_id() + ".tmp")
    try:
        temporary.write_text(json.dumps(value), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def take_control(directory: Path, token: str) -> Any:
    path = control_path(directory, token)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    path.unlink(missing_ok=True)
    return value


def clear_control(directory: Path, token: str) -> None:
    try:
        control_path(directory, token).unlink(missing_ok=True)
    except (OSError, ValueError):
        pass
