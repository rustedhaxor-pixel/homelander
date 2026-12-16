"""Tests for guarded switch, error diagnosis/auto-fix, smoke checks, and detached watchdog."""

from __future__ import annotations

import os
import stat
import subprocess
import time
from pathlib import Path

from homelander.operations import run_backup, run_init
from homelander.settings import HomelanderSettings
from homelander.switch_guard import (
    _write_json_atomic,
    confirm_pending_switch,
    diagnose_error,
    guarded_switch,
    pending_state_path,
    read_pending_state,
    spawn_watchdog,
)


def _make_exec(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def test_diagnose_error_categories():
    assert diagnose_error("error: Path 'modules/new.nix' does not exist").kind == "untracked_file"
    assert diagnose_error("Existing file '~/.config/fish/config.fish' is in the way").kind == "dotfile_collision"
    assert diagnose_error("Error: timed out waiting on channel").kind == "sd_switch_timeout"
    assert diagnose_error("at /home/user/nix-config/modules/home/gui.nix:12:5: syntax error").file_hint == "/home/user/nix-config/modules/home/gui.nix"


def test_guarded_switch_smoke_failure_triggers_immediate_rollback(fake_host, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    home: Path = fake_host["home"]
    bin_dir: Path = fake_host["bin_dir"]

    # Create previous HM generation profile with activate script
    prev_gen = tmp_path / "prev-gen"
    prev_gen.mkdir()
    marker = tmp_path / "rollback.marker"
    _make_exec(prev_gen / "activate", f"#!/bin/sh\ntouch {str(marker)!r}\n")
    prof_dir = home / ".local" / "state" / "nix" / "profiles"
    prof_dir.mkdir(parents=True)
    (prof_dir / "home-manager").symlink_to(prev_gen)

    # Mock nh + git-clean nix-config
    _make_exec(bin_dir / "nh", "#!/bin/sh\nexit 0\n")
    cfg = tmp_path / "nix-config"
    assert run_init(str(cfg), no_git=True) == 0

    settings = HomelanderSettings(
        config_dir=str(cfg),
        rollback_timeout_sec=10,
        auto_format=False,
        custom_smoke_cmd="exit 1",
    )
    outcome = guarded_switch(settings=settings, spawn_bg_watchdog=False)
    assert outcome.success is False
    assert outcome.rolled_back is True
    assert marker.exists()


def test_guarded_switch_retries_sd_switch_timeout(fake_host, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    bin_dir: Path = fake_host["bin_dir"]
    counter = tmp_path / "nh-count.txt"
    _make_exec(
        bin_dir / "nh",
        f"""#!/usr/bin/env python3
import sys
from pathlib import Path
if sys.argv[1:3] == ["home", "build"]:
    sys.exit(0)
p = Path({str(counter)!r})
n = int(p.read_text()) if p.exists() else 0
p.write_text(str(n + 1))
if n == 0:
    print("timed out waiting on channel", file=sys.stderr)
    sys.exit(1)
sys.exit(0)
""",
    )
    cfg = tmp_path / "nix-config"
    assert run_init(str(cfg), no_git=True) == 0

    settings = HomelanderSettings(config_dir=str(cfg), auto_format=False, retry_sd_switch=True)
    outcome = guarded_switch(settings=settings, spawn_bg_watchdog=False)
    assert outcome.success is True
    assert outcome.pending_confirmation is True
    assert int(counter.read_text()) == 2


def test_detached_watchdog_auto_rolls_back_after_timeout(fake_host, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    home: Path = fake_host["home"]

    bak_dir = tmp_path / "bak"
    assert run_backup(str(bak_dir), apply=True) == 0
    (home / ".gitconfig").write_text("BROKEN CONFIG", encoding="utf-8")

    prev_gen = tmp_path / "prev-gen"
    prev_gen.mkdir()
    marker = tmp_path / "watchdog-fired.marker"
    _make_exec(prev_gen / "activate", f"#!/bin/sh\ntouch {str(marker)!r}\n")

    switch_id = "testwd01"
    _write_json_atomic(
        pending_state_path(),
        {
            "switch_id": switch_id,
            "status": "pending",
            "timeout_sec": 1,
            "deadline_epoch": time.time() + 0.4,
            "previous_generation": str(prev_gen),
            "backup_dir": str(bak_dir),
            "config_dir": str(tmp_path / "nix-config"),
            "revert_repo_on_rollback": False,
        },
    )

    pid = spawn_watchdog(switch_id)
    assert pid > 0

    deadline = time.time() + 5.0
    while time.time() < deadline:
        st = read_pending_state()
        if st and st.get("status") == "rolled_back" and marker.exists():
            break
        time.sleep(0.1)

    st = read_pending_state()
    assert st is not None
    assert st["status"] == "rolled_back"
    assert marker.exists()
    assert "Test User" in (home / ".gitconfig").read_text(encoding="utf-8")


def test_confirm_disarms_detached_watchdog(fake_host, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    prev_gen = tmp_path / "prev-gen"
    prev_gen.mkdir()
    marker = tmp_path / "should-not-exist.marker"
    _make_exec(prev_gen / "activate", f"#!/bin/sh\ntouch {str(marker)!r}\n")

    switch_id = "testwd02"
    _write_json_atomic(
        pending_state_path(),
        {
            "switch_id": switch_id,
            "status": "pending",
            "timeout_sec": 1,
            "deadline_epoch": time.time() + 0.8,
            "previous_generation": str(prev_gen),
            "backup_dir": "",
            "config_dir": "",
            "revert_repo_on_rollback": False,
        },
    )

    spawn_watchdog(switch_id)
    ok, _ = confirm_pending_switch(switch_id)
    assert ok
    time.sleep(1.1)

    st = read_pending_state()
    assert st is not None
    assert st["status"] == "confirmed"
    assert not marker.exists()
