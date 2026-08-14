from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from src.models import ControlStatus
from src.paths import CONTROL_SIGNAL_PATH
from src.persistence import read_json, write_json

VALID_STATUSES = {"RUNNING", "PAUSED", "KILL_SWITCH"}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_control_signal() -> dict[str, Any]:
    signal = read_json(CONTROL_SIGNAL_PATH)
    status = str(signal.get("system_status", "RUNNING")).upper()
    if status not in VALID_STATUSES:
        raise ValueError(f"invalid system_status: {status}")
    signal["system_status"] = status
    return signal


def set_control_status(status: ControlStatus, reason: str = "") -> dict[str, Any]:
    payload = {
        "system_status": status,
        "kill_reason": reason,
        "updated_at": utc_now_iso(),
    }
    write_json(CONTROL_SIGNAL_PATH, payload)
    return payload


def apply_user_command(command: str | None) -> dict[str, Any]:
    """Map free-text operator commands onto the control file."""
    if not command:
        return load_control_signal()
    text = command.strip().lower()
    pause_tokens = ("暂停交易", "pause", "paused")
    kill_tokens = ("停止交易", "叫停", "终止", "停机", "kill", "stop trading")
    resume_tokens = ("恢复交易", "继续运行", "resume", "running")
    if any(token in text for token in kill_tokens):
        return set_control_status("KILL_SWITCH", reason=command.strip())
    if any(token in text for token in pause_tokens):
        return set_control_status("PAUSED", reason=command.strip())
    if any(token in text for token in resume_tokens):
        return set_control_status("RUNNING", reason=command.strip())
    return load_control_signal()
