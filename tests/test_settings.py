"""Tests for persistent homelander settings."""

from __future__ import annotations

from pathlib import Path

from homelander.settings import (
    HomelanderSettings,
    clamp_timeout,
    default_settings_path,
    load_settings,
    save_settings,
)


def test_clamp_timeout_bounds():
    assert clamp_timeout(1) == 5
    assert clamp_timeout(30) == 30
    assert clamp_timeout(9999) == 600


def test_settings_round_trip_and_xdg(tmp_path: Path, monkeypatch):
    xdg_cfg = tmp_path / "xdg-cfg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg_cfg))
    assert default_settings_path() == xdg_cfg / "homelander" / "settings.json"

    # Missing file returns defaults
    defaults = load_settings()
    assert defaults.rollback_timeout_sec == 30
    assert defaults.revert_repo_on_rollback is False

    custom = HomelanderSettings(
        config_dir=str(tmp_path / "my-nix"),
        rollback_timeout_sec=45,
        auto_git_add=False,
        custom_smoke_cmd="echo ok",
        revert_repo_on_rollback=True,
    )
    saved = save_settings(custom)
    assert saved.is_file()

    reloaded = load_settings()
    assert reloaded.rollback_timeout_sec == 45
    assert reloaded.auto_git_add is False
    assert reloaded.custom_smoke_cmd == "echo ok"
    assert reloaded.revert_repo_on_rollback is True


def test_corrupt_settings_falls_back_to_defaults(tmp_path: Path):
    cfg = tmp_path / "settings.json"
    cfg.write_text("{not valid json", encoding="utf-8")
    loaded = load_settings(cfg)
    assert loaded.rollback_timeout_sec == 30
