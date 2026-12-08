"""Small, dependency-free loader for local .env configuration."""

from __future__ import annotations

import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV_PATH = HERE / ".env"


def load_env() -> None:
    """Load simple KEY=VALUE entries; existing process variables take precedence."""
    if not ENV_PATH.exists():
        return
    for raw in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name, value = name.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if name:
            os.environ.setdefault(name, value)


def cluster_settings() -> dict[str, str | int | tuple[str, ...]]:
    load_env()
    host = os.environ.get("PLAKSHA_HPC_HOST", "").strip()
    port = os.environ.get("PLAKSHA_HPC_PORT", "22").strip()
    aliases = tuple(x.strip() for x in os.environ.get("PLAKSHA_HPC_HOST_ALIASES", host).split(",") if x.strip())
    key_type = os.environ.get("PLAKSHA_HPC_HOST_KEY_TYPE", "").strip()
    key = os.environ.get("PLAKSHA_HPC_HOST_KEY", "").strip()
    if not host or not aliases or not key_type or not key or "replace" in (host + key).lower():
        raise RuntimeError(
            f"Set PLAKSHA_HPC_HOST, PLAKSHA_HPC_HOST_ALIASES, PLAKSHA_HPC_HOST_KEY_TYPE, "
            f"and PLAKSHA_HPC_HOST_KEY in {ENV_PATH} using values supplied by your HPC administrator."
        )
    try:
        port_number = int(port)
    except ValueError as exc:
        raise RuntimeError("PLAKSHA_HPC_PORT must be a number.") from exc
    if not 1 <= port_number <= 65535:
        raise RuntimeError("PLAKSHA_HPC_PORT must be between 1 and 65535.")
    return {"host": host, "port": port_number, "aliases": aliases, "key_type": key_type, "key": key}
