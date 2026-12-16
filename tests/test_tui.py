"""Headless Textual TUI tests for homelander."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from textual.widgets import DataTable, Input, Static, Switch

from homelander.nix_editor import read_packages_block
from homelander.operations import run_init
from homelander.pkg_search import SearchResult
from homelander.settings import load_settings
from homelander.switch_guard import (
    SmokeCheckResult,
    SwitchOutcome,
    _write_json_atomic,
    pending_state_path,
    read_pending_state,
)
from homelander.tui import ConfirmSwitchModal, HomelanderApp


def test_tui_settings_submenu_persists_timeout_x(fake_host, tmp_path: Path):
    cfg = tmp_path / "nix-config"
    assert run_init(str(cfg), no_git=True) == 0
    settings_path = tmp_path / "settings.json"

    async def scenario() -> None:
        app = HomelanderApp(settings_path=settings_path, config_dir_override=str(cfg))
        async with app.run_test(size=(120, 40)) as pilot:
            banner = app.query_one("#status-banner", Static)
            assert "30s" in str(banner.content)

            await pilot.press("5")
            timeout_input = app.query_one("#set-timeout", Input)
            timeout_input.value = "45"
            app.query_one("#set-revert-repo", Switch).value = True
            await pilot.click("#btn-save-settings")
            await pilot.pause()

    asyncio.run(scenario())

    saved = load_settings(settings_path)
    assert saved.rollback_timeout_sec == 45
    assert saved.revert_repo_on_rollback is True


def test_tui_packages_tab_toggles_package(fake_host, tmp_path: Path):
    cfg = tmp_path / "nix-config"
    assert run_init(str(cfg), gui_mode="hybrid", no_git=True) == 0
    settings_path = tmp_path / "settings.json"

    async def scenario() -> None:
        app = HomelanderApp(settings_path=settings_path, config_dir_override=str(cfg))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("3")
            inp = app.query_one("#inp-add-pkg", Input)
            inp.value = "bat"
            await pilot.click("#btn-add-gui")
            await pilot.pause()

    asyncio.run(scenario())

    gui_pkgs = {e.name: e.enabled for e in read_packages_block(cfg / "modules" / "home" / "gui.nix")}
    assert gui_pkgs["bat"] is True


def test_tui_search_and_install_nixpkgs_and_nur(fake_host, tmp_path: Path):
    cfg = tmp_path / "nix-config"
    assert run_init(str(cfg), gui_mode="hybrid", no_git=True) == 0
    settings_path = tmp_path / "settings.json"

    def mock_search(query: str, source: str = "all", **_kwargs):
        items = [
            SearchResult("nixpkgs", "ripgrep-all", "ripgrep-all", "0.10.6", "Search PDFs & archives"),
            SearchResult(
                "nur",
                "nur.repos.rycee.firefox-addons.ublock-origin",
                "ublock-origin",
                "1.60.0",
                "Ad blocker for Firefox",
                repo="rycee",
            ),
        ]
        if source != "all":
            items = [it for it in items if it.source == source]
        return items, []

    async def scenario() -> None:
        app = HomelanderApp(
            settings_path=settings_path,
            config_dir_override=str(cfg),
            search_fn=mock_search,
        )
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("2")
            q_input = app.query_one("#inp-search-query", Input)
            q_input.value = "ripgrep"
            await pilot.click("#btn-do-search")
            await app.workers.wait_for_complete()
            await pilot.pause()

            table = app.query_one("#search-results-table", DataTable)
            assert table.row_count == 2

            # Row 0 is nixpkgs ripgrep-all -> install to CLI
            await pilot.click("#btn-install-cli")
            await pilot.pause()

            # Move cursor to row 1 (NUR ublock-origin) -> install to NUR
            table.move_cursor(row=1)
            await pilot.pause()
            await pilot.click("#btn-install-nur")
            await pilot.pause()

    asyncio.run(scenario())

    cli_pkgs = {e.name: e.enabled for e in read_packages_block(cfg / "modules" / "home" / "core-cli.nix")}
    nur_pkgs = {e.name: e.enabled for e in read_packages_block(cfg / "modules" / "home" / "nur.nix")}
    assert cli_pkgs["ripgrep-all"] is True
    assert nur_pkgs["nur.repos.rycee.firefox-addons.ublock-origin"] is True


def test_tui_confirm_modal_disarms_pending_switch(fake_host, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    cfg = tmp_path / "nix-config"
    assert run_init(str(cfg), no_git=True) == 0
    settings_path = tmp_path / "settings.json"

    switch_id = "tuimodal01"
    deadline = time.time() + 20.0
    _write_json_atomic(
        pending_state_path(),
        {
            "switch_id": switch_id,
            "status": "pending",
            "timeout_sec": 20,
            "deadline_epoch": deadline,
            "previous_generation": "",
            "backup_dir": "",
            "config_dir": str(cfg),
            "revert_repo_on_rollback": False,
        },
    )

    outcome = SwitchOutcome(
        success=True,
        pending_confirmation=True,
        switch_id=switch_id,
        deadline_epoch=deadline,
        smoke_results=[SmokeCheckResult("login-shell", True, "ok")],
    )

    async def scenario() -> None:
        app = HomelanderApp(settings_path=settings_path, config_dir_override=str(cfg))
        async with app.run_test(size=(120, 40)) as pilot:
            app.push_screen(ConfirmSwitchModal(outcome, 20))
            await pilot.pause()
            await pilot.click("#btn-confirm-keep")
            await pilot.pause()

    asyncio.run(scenario())

    st = read_pending_state()
    assert st is not None
    assert st["status"] == "confirmed"
