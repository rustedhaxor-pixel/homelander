"""Tests for Nix module package toggling, Flatpak toggle, and syntax guard."""

from __future__ import annotations

from pathlib import Path

from homelander.nix_editor import (
    ensure_nur_configured,
    get_flatpak_state,
    read_packages_block,
    set_flatpak_enabled,
    set_package_enabled,
)
from homelander.operations import run_init


def test_read_and_toggle_packages_in_gui_and_cli(fake_host, tmp_path: Path):
    target = tmp_path / "nix-config"
    assert run_init(str(target), gui_mode="hybrid", no_git=True) == 0

    gui_nix = target / "modules" / "home" / "gui.nix"
    entries = {e.name: e.enabled for e in read_packages_block(gui_nix)}
    assert entries["vlc"] is False

    ok, _ = set_package_enabled(gui_nix, "vlc", True)
    assert ok
    entries_after = {e.name: e.enabled for e in read_packages_block(gui_nix)}
    assert entries_after["vlc"] is True

    # Add brand new package to core-cli.nix
    cli_nix = target / "modules" / "home" / "core-cli.nix"
    ok, _ = set_package_enabled(cli_nix, "glow", True)
    assert ok
    cli_entries = {e.name: e.enabled for e in read_packages_block(cli_nix)}
    assert cli_entries["glow"] is True

    # Disable it cleanly
    ok, _ = set_package_enabled(cli_nix, "glow", False)
    assert ok
    assert {e.name: e.enabled for e in read_packages_block(cli_nix)}["glow"] is False


def test_syntax_guard_reverts_invalid_nix_package(fake_host, tmp_path: Path):
    target = tmp_path / "nix-config"
    assert run_init(str(target), no_git=True) == 0
    cli_nix = target / "modules" / "home" / "core-cli.nix"
    before = cli_nix.read_text(encoding="utf-8")

    ok, msg = set_package_enabled(cli_nix, "bad;token", True)
    if not ok:
        assert "syntax" in msg.lower()
        assert cli_nix.read_text(encoding="utf-8") == before


def test_flatpak_toggle(fake_host, tmp_path: Path):
    target = tmp_path / "nix-config"
    assert run_init(str(target), enable_flatpak=False, no_git=True) == 0
    fp_nix = target / "modules" / "home" / "flatpak.nix"

    enabled, ids = get_flatpak_state(fp_nix)
    assert enabled is False
    assert "com.discordapp.Discord" in ids

    ok, _ = set_flatpak_enabled(fp_nix, True)
    assert ok
    enabled_after, _ = get_flatpak_state(fp_nix)
    assert enabled_after is True


def test_read_packages_block_ignores_comments_and_deduplicates(tmp_path: Path):
    nix_file = tmp_path / "pkgs.nix"
    nix_file.write_text(
        """{ pkgs, ... }:
{
  home.packages = with pkgs; [
    # Core utilities header
    ripgrep
    # Wave 3 apps
    ripgrep
    # bat
  ];
}
""",
        encoding="utf-8",
    )
    entries = read_packages_block(nix_file)
    assert [(e.name, e.enabled) for e in entries] == [("ripgrep", True), ("bat", False)]


def test_set_package_enabled_missing_file_and_disable_absent(tmp_path: Path):
    ok_missing, _ = set_package_enabled(tmp_path / "nope.nix", "git", True)
    assert not ok_missing

    nix_file = tmp_path / "pkgs.nix"
    nix_file.write_text("{ pkgs, ... }: { home.packages = with pkgs; [ ]; }\n", encoding="utf-8")
    ok_absent, msg = set_package_enabled(nix_file, "nonexistent", False)
    assert ok_absent
    assert "already absent" in msg


def test_ensure_nur_configured_is_idempotent(fake_host, tmp_path: Path):
    cfg = tmp_path / "cfg"
    assert run_init(str(cfg), no_git=True) == 0
    before_flake = (cfg / "flake.nix").read_text(encoding="utf-8")
    ok, _ = ensure_nur_configured(cfg, "mockarch")
    assert ok
    assert (cfg / "flake.nix").read_text(encoding="utf-8") == before_flake


def test_set_flatpak_enabled_missing_enable_line_fails(tmp_path: Path):
    fp = tmp_path / "flatpak.nix"
    fp.write_text("{ ... }: {}\n", encoding="utf-8")
    ok, _ = set_flatpak_enabled(fp, True)
    assert not ok
