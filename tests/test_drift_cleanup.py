"""Tests for drift detection, backup/restore, cleanup-arch safety gates, flatpak migration, and doctor."""

from __future__ import annotations

from pathlib import Path

from homelander.operations import (
    run_backup,
    run_cleanup_arch,
    run_doctor,
    run_drift,
    run_init,
    run_migrate_flatpaks,
    run_restore,
)


def test_drift_detection_and_manifest_sync(fake_host, tmp_path: Path, capsys):
    manifest = tmp_path / "arch-packages.txt"
    assert run_drift(str(manifest), update_manifest=True) == 0
    assert run_drift(str(manifest), strict=True) == 0

    # Simulate an unmanaged package added and one removed
    fake_host["set_state"](
        [
            "NATIVE:base",
            "NATIVE:linux618",
            "NATIVE:fish",
            "NATIVE:htop",
            "NATIVE:micro",
            "NATIVE:rsync",
            "NATIVE:vlc",
            "NATIVE:telegram-desktop",
            "NATIVE:ripgrep",
            "AUR:yay",
            "AUR:jetbrains-toolbox",
        ]
    )
    rc = run_drift(str(manifest), strict=True)
    out = capsys.readouterr().out
    assert rc == 1
    assert "+ ripgrep" in out
    assert "- google-chrome" in out


def test_backup_and_restore_round_trip(fake_host, tmp_path: Path):
    home: Path = fake_host["home"]
    bak_dir = tmp_path / "backups"

    assert run_backup(str(bak_dir), apply=False) == 0
    assert not bak_dir.exists()

    assert run_backup(str(bak_dir), apply=True) == 0
    assert (bak_dir / ".gitconfig").is_file()
    assert (bak_dir / ".config" / "fish" / "config.fish").is_file()

    # Mutate live files, then restore
    (home / ".gitconfig").write_text("corrupted", encoding="utf-8")
    (home / ".config" / "fish" / "config.fish").unlink()

    assert run_restore(str(bak_dir), apply=True) == 0
    assert "Test User" in (home / ".gitconfig").read_text(encoding="utf-8")
    assert (home / ".config" / "fish" / "config.fish").is_file()


def test_cleanup_arch_safety_gates(fake_host, tmp_path: Path, capsys):
    target = tmp_path / "nix-config"
    assert run_init(str(target), no_git=True) == 0

    # Make htop and rsync resolve to Nix binaries, and micro resolve to /usr/bin (non-Nix)
    fake_host["make_nix_bin"]("htop")
    fake_host["make_nix_bin"]("rsync")
    fake_host["make_host_bin"]("micro")

    rc = run_cleanup_arch(str(target), packages=["htop", "rsync", "micro"], apply=False)
    out = capsys.readouterr().out
    assert rc == 0
    assert "[READY] htop:" in out
    assert "[SKIP] rsync: required by Arch packages -> timeshift" in out
    assert "[SKIP] micro: Nix binary not active" in out
    assert "sudo pacman -Rns --noconfirm htop" in out


def test_migrate_flatpaks_checks_user_scope_before_removing_system(fake_host, tmp_path: Path, capsys):
    target = tmp_path / "nix-config"
    assert run_init(str(target), no_git=True) == 0

    rc = run_migrate_flatpaks(str(target), enable_module=True, remove_system=True, apply=False)
    out = capsys.readouterr().out
    assert rc == 0
    assert "[WAIT] com.discordapp.Discord: still system-only" in out
    assert "[READY] com.slack.Slack: installed in user scope" in out
    assert "flatpak uninstall --system -y com.slack.Slack" in out
    assert "com.discordapp.Discord" not in out.splitlines()[-1]


def test_doctor_reports_health(fake_host, tmp_path: Path, capsys):
    target = tmp_path / "nix-config"
    assert run_init(str(target), no_git=True) == 0
    rc = run_doctor(str(target))
    out = capsys.readouterr().out
    assert rc == 0
    assert "[PASS] delta-collision" in out
    assert "[PASS] arch-drift: clean" in out
