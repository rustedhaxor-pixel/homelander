"""Persistent user settings for homelander CLI and TUI."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path


def default_settings_path() -> Path:
    """Return ~/.config/homelander/settings.json respecting XDG_CONFIG_HOME."""
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "homelander" / "settings.json"


def default_state_dir() -> Path:
    """Return ~/.local/state/homelander respecting XDG_STATE_HOME."""
    xdg = os.environ.get("XDG_STATE_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "state"
    return base / "homelander"


def clamp_timeout(value: int) -> int:
    """Clamp confirmation countdown X (seconds) to safe bounds [5, 600]."""
    return max(5, min(600, int(value)))


@dataclass
class HomelanderSettings:
    """User-configurable settings persisted outside the Nix repo."""

    config_dir: str = ""
    flake_target: str = ""
    rollback_timeout_sec: int = 30
    auto_git_add: bool = True
    auto_backup: bool = True
    auto_format: bool = True
    retry_sd_switch: bool = True
    revert_repo_on_rollback: bool = False
    custom_smoke_cmd: str = ""
    gc_keep_since: str = "7d"
    gc_keep_count: int = 5

    def __post_init__(self) -> None:
        if not self.config_dir:
            self.config_dir = str(Path.home() / "nix-config")
        self.rollback_timeout_sec = clamp_timeout(self.rollback_timeout_sec)
        self.gc_keep_count = max(1, int(self.gc_keep_count))


def load_settings(path: Path | None = None) -> HomelanderSettings:
    """Load settings from JSON, falling back cleanly to defaults."""
    target = path or default_settings_path()
    if not target.exists():
        return HomelanderSettings()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return HomelanderSettings()
        known = {k: v for k, v in data.items() if k in HomelanderSettings.__dataclass_fields__}
        return HomelanderSettings(**known)
    except (OSError, ValueError, TypeError):
        return HomelanderSettings()


def save_settings(settings: HomelanderSettings, path: Path | None = None) -> Path:
    """Atomically persist settings to JSON."""
    target = path or default_settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(asdict(settings), indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, target)
    return target
