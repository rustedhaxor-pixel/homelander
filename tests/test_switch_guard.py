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
    execute_rollback,
    guarded_switch,
    pending_state_path,
    read_pending_state,
    rollback_pending_or_previous,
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


def test_guarded_switch_missing_flake_returns_diagnosis(fake_host, tmp_path: Path):
    settings = HomelanderSettings(config_dir=str(tmp_path / "missing-repo"))
    outcome = guarded_switch(settings=settings, spawn_bg_watchdog=False)
    assert outcome.success is False
    assert outcome.diagnosis is not None
    assert outcome.diagnosis.kind == "missing_flake"


def test_guarded_switch_dry_build_failure_never_switches(fake_host, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    bin_dir: Path = fake_host["bin_dir"]
    switch_called = tmp_path / "switch-called"
    _make_exec(
        bin_dir / "nh",
        f"""#!/usr/bin/env python3
import sys
from pathlib import Path
if sys.argv[1:3] == ["home", "build"]:
    print("at /tmp/bad.nix:4:2: syntax error", file=sys.stderr)
    sys.exit(1)
Path({str(switch_called)!r}).touch()
sys.exit(0)
""",
    )
    cfg = tmp_path / "nix-config"
    assert run_init(str(cfg), no_git=True) == 0

    settings = HomelanderSettings(config_dir=str(cfg), auto_format=False)
    outcome = guarded_switch(settings=settings, spawn_bg_watchdog=False)
    assert outcome.success is False
    assert outcome.diagnosis is not None
    assert outcome.diagnosis.kind == "nix_syntax_or_eval"
    assert outcome.diagnosis.file_hint == "/tmp/bad.nix"
    assert not switch_called.exists()


def test_guarded_switch_auto_git_add_recovers_untracked_file(fake_host, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    bin_dir: Path = fake_host["bin_dir"]
    cfg = tmp_path / "nix-config"
    assert run_init(str(cfg), no_git=False) == 0
    subprocess.run(["git", "-C", str(cfg), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(cfg), "commit", "-m", "init"], check=True)

    # Mock nh build failing once with untracked path error, then succeeding after git add
    attempts = tmp_path / "build-attempts"
    _make_exec(
        bin_dir / "nh",
        f"""#!/usr/bin/env python3
import sys
from pathlib import Path
if sys.argv[1:3] == ["home", "build"]:
    p = Path({str(attempts)!r})
    n = int(p.read_text()) if p.exists() else 0
    p.write_text(str(n + 1))
    if n == 0:
        print("error: Path 'modules/extra.nix' does not exist", file=sys.stderr)
        sys.exit(1)
sys.exit(0)
""",
    )
    (cfg / "modules" / "extra.nix").write_text("{ ... }: {}\n", encoding="utf-8")

    # Disable initial auto_git_add so the retry auto-fix path is exercised
    settings = HomelanderSettings(config_dir=str(cfg), auto_git_add=False, auto_format=False)
    outcome = guarded_switch(settings=settings, spawn_bg_watchdog=False)
    assert outcome.success is True
    assert int(attempts.read_text()) == 2


def test_execute_rollback_respects_revert_repo_flag(fake_host, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    cfg = tmp_path / "nix-config"
    assert run_init(str(cfg), no_git=False) == 0
    subprocess.run(["git", "-C", str(cfg), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(cfg), "commit", "-m", "init"], check=True)

    target_file = cfg / "modules" / "home" / "gui.nix"
    original = target_file.read_text(encoding="utf-8")
    target_file.write_text(original + "\n# local edit\n", encoding="utf-8")

    ok, _ = execute_rollback({"config_dir": str(cfg), "revert_repo_on_rollback": False})
    assert ok
    assert "# local edit" in target_file.read_text(encoding="utf-8")

    ok2, _ = execute_rollback({"config_dir": str(cfg), "revert_repo_on_rollback": True})
    assert ok2
    assert target_file.read_text(encoding="utf-8") == original


def test_confirm_pending_switch_id_mismatch_and_double_confirm(fake_host, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    _write_json_atomic(pending_state_path(), {"switch_id": "abc123", "status": "pending"})

    ok_bad, msg_bad = confirm_pending_switch("wrong")
    assert not ok_bad
    assert "does not match" in msg_bad

    ok_good, _ = confirm_pending_switch("abc123")
    assert ok_good

    ok_again, msg_again = confirm_pending_switch("abc123")
    assert not ok_again
    assert "already" in msg_again


def test_rollback_pending_or_previous_falls_back_to_hm_generations(fake_host, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    bin_dir: Path = fake_host["bin_dir"]
    gen2 = tmp_path / "gen-2"
    gen2.mkdir()
    marker = tmp_path / "gen2-activated"
    _make_exec(gen2 / "activate", f"#!/bin/sh\ntouch {str(marker)!r}\n")

    _make_exec(
        bin_dir / "home-manager",
        f"""#!/usr/bin/env python3
print("2026-12-16 10:00 : id 10 -> /nix/store/gen-current")
print("2026-12-16 09:00 : id 9 -> {gen2}")
""",
    )
    ok, _ = rollback_pending_or_previous()
    assert ok
    assert marker.exists()
