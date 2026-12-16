"""Interactive Textual terminal UI for homelander."""

from __future__ import annotations

import io
import os
import shlex
import shutil
import subprocess
import time
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Callable

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    ProgressBar,
    RichLog,
    Static,
    Switch,
    TabbedContent,
    TabPane,
)

from .nix_editor import (
    get_flatpak_state,
    install_package_to_module,
    list_installed_attrs,
    read_packages_block,
    remove_package_from_modules,
    set_flatpak_enabled,
    set_package_enabled,
)
from .operations import (
    run_audit,
    run_backup,
    run_cleanup_arch,
    run_doctor,
    run_drift,
    run_init,
)
from .pkg_search import SearchResult, search_packages
from .settings import (
    HomelanderSettings,
    clamp_timeout,
    load_settings,
    save_settings,
)
from .switch_guard import (
    ErrorDiagnosis,
    SwitchOutcome,
    confirm_pending_switch,
    guarded_switch,
    read_pending_state,
    rollback_pending_or_previous,
)
from .system import gather_host_info

SearchFn = Callable[..., tuple[list[SearchResult], list[str]]]


class ConfirmSwitchModal(ModalScreen[str]):
    """Live X-second confirmation countdown modal after a guarded switch."""

    BINDINGS = [
        Binding("enter", "confirm_keep", "Confirm & Keep"),
        Binding("c", "confirm_keep", "Confirm"),
        Binding("escape", "rollback_now", "Roll Back"),
        Binding("r", "rollback_now", "Roll Back"),
    ]

    def __init__(self, outcome: SwitchOutcome, timeout_sec: int) -> None:
        super().__init__()
        self.outcome = outcome
        self.timeout_sec = max(1, timeout_sec)

    def compose(self) -> ComposeResult:
        smoke_lines = "\n".join(
            f"  [{'PASS' if s.passed else 'FAIL'}] {s.name}: {s.detail}"
            for s in self.outcome.smoke_results
        )
        with Vertical(id="modal-dialog"):
            yield Static("Confirm New Home Manager Profile", id="modal-title")
            yield Static(
                f"Smoke checks passed:\n{smoke_lines}\n\n"
                "Confirm that your shell and desktop work properly, or roll back automatically.",
                id="modal-body",
            )
            yield Static(f"Auto-rollback in {self.timeout_sec}s", id="countdown-label")
            yield ProgressBar(total=self.timeout_sec, show_eta=False, id="countdown-bar")
            with Horizontal(id="modal-buttons"):
                yield Button("Confirm & Keep (Enter)", variant="success", id="btn-confirm-keep")
                yield Button("Roll Back Now (Esc)", variant="error", id="btn-confirm-rollback")

    def on_mount(self) -> None:
        bar = self.query_one("#countdown-bar", ProgressBar)
        bar.update(progress=self.timeout_sec)
        self.set_interval(0.25, self._tick)

    def _tick(self) -> None:
        state = read_pending_state()
        if state and state.get("status") == "rolled_back":
            self.dismiss("rolled_back")
            return
        remaining = max(0.0, self.outcome.deadline_epoch - time.time())
        self.query_one("#countdown-label", Static).update(
            f"Auto-rollback in {int(remaining + 0.9)}s..."
        )
        self.query_one("#countdown-bar", ProgressBar).update(progress=remaining)
        if remaining <= 0.0:
            rollback_pending_or_previous(str(Path(self.outcome.previous_generation).parent))
            self.dismiss("rolled_back")

    def action_confirm_keep(self) -> None:
        confirm_pending_switch(self.outcome.switch_id)
        self.dismiss("confirmed")

    def action_rollback_now(self) -> None:
        rollback_pending_or_previous()
        self.dismiss("rolled_back")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-confirm-keep":
            self.action_confirm_keep()
        elif event.button.id == "btn-confirm-rollback":
            self.action_rollback_now()


class ErrorDiagnosisModal(ModalScreen[str]):
    """Guided error diagnosis modal when a switch fails."""

    BINDINGS = [Binding("escape", "close_modal", "Close")]

    def __init__(self, diagnosis: ErrorDiagnosis, raw_output: str) -> None:
        super().__init__()
        self.diagnosis = diagnosis
        self.raw_output = raw_output

    def compose(self) -> ComposeResult:
        tail = "\n".join(self.raw_output.splitlines()[-14:]) if self.raw_output else "(no output)"
        hint = f"\nFile: {self.diagnosis.file_hint}" if self.diagnosis.file_hint else ""
        with Vertical(id="modal-dialog"):
            yield Static(f"Switch Error: {self.diagnosis.kind}", id="modal-title")
            yield Static(
                f"{self.diagnosis.summary}{hint}\n\n"
                f"Suggested fix: {self.diagnosis.suggested_action}\n\n"
                f"Recent output:\n{tail}",
                id="modal-body",
            )
            with Horizontal(id="modal-buttons"):
                if self.diagnosis.file_hint:
                    yield Button("Open File in $EDITOR", variant="primary", id="btn-err-edit")
                yield Button("Close (Esc)", variant="default", id="btn-err-close")

    def action_close_modal(self) -> None:
        self.dismiss("close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-err-edit":
            self.dismiss(f"edit:{self.diagnosis.file_hint}")
        else:
            self.dismiss("close")


class HomelanderApp(App[None]):
    """Main Textual TUI for configuring, searching, switching, and guarding Nix + Home Manager."""

    TITLE = "homelander — Arch -> Nix + Home Manager Control Center"
    CSS = """
    Screen { layout: vertical; }
    TabbedContent, ContentSwitcher, TabPane { height: 1fr; }
    #status-banner {
        background: $panel;
        border: round $accent;
        padding: 0 1;
        margin: 0 1 1 1;
        height: auto;
    }
    .btn-row {
        height: auto;
        margin: 0 1 1 1;
    }
    .btn-row Button {
        margin-right: 1;
    }
    #main-log, #cleanup-log {
        border: round $primary;
        margin: 0 1 1 1;
        height: 1fr;
    }
    #search-results-table {
        border: round $primary;
        margin: 0 1 1 1;
        height: 1fr;
    }
    #search-selected-info {
        margin: 0 1 1 1;
        height: auto;
        color: $text-muted;
    }
    #pkg-list, #settings-scroll {
        margin: 0 1 1 1;
        height: 1fr;
        border: round $primary;
        padding: 1;
    }
    .setting-row {
        height: auto;
        margin-bottom: 1;
        align-vertical: middle;
    }
    .setting-label {
        width: 38;
        padding-top: 1;
    }
    .setting-input {
        width: 1fr;
    }
    #modal-dialog {
        width: 74;
        height: auto;
        max-height: 92%;
        background: $surface;
        border: thick $warning;
        padding: 1 2;
        margin: 1 2;
    }
    ConfirmSwitchModal, ErrorDiagnosisModal {
        align: center middle;
    }
    #modal-title {
        text-style: bold;
        margin-bottom: 1;
    }
    #modal-body {
        margin-bottom: 1;
    }
    #countdown-label {
        text-style: bold;
        color: $warning;
        margin-top: 1;
    }
    #modal-buttons {
        margin-top: 1;
        height: auto;
    }
    #modal-buttons Button {
        margin-right: 2;
    }
    """

    BINDINGS = [
        Binding("1", "show_tab('tab-dashboard')", "Dashboard"),
        Binding("2", "show_tab('tab-search')", "Search"),
        Binding("3", "show_tab('tab-packages')", "Packages"),
        Binding("4", "show_tab('tab-cleanup')", "Drift/Cleanup"),
        Binding("5", "show_tab('tab-settings')", "Settings"),
        Binding("s", "guarded_switch", "Safe Switch"),
        Binding("r", "refresh_all", "Refresh"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(
        self,
        settings_path: Path | None = None,
        config_dir_override: str | None = None,
        search_fn: SearchFn | None = None,
        nur_cache_path: Path | None = None,
    ) -> None:
        super().__init__()
        self.settings_path = settings_path
        self.settings: HomelanderSettings = load_settings(settings_path)
        if config_dir_override:
            self.settings.config_dir = str(Path(config_dir_override).expanduser().resolve())
        self._search_fn: SearchFn = search_fn or search_packages
        self._nur_cache_path = nur_cache_path
        self._search_source: str = "all"
        self._search_results: list[SearchResult] = []

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static("Loading host status...", id="status-banner")
        with TabbedContent(id="tabs"):
            with TabPane("1 Dashboard & Commands", id="tab-dashboard"):
                with Horizontal(classes="btn-row"):
                    yield Button("Safe Switch (Guard)", variant="success", id="btn-switch")
                    yield Button("Dry Build", variant="primary", id="btn-test")
                    yield Button("Audit System", id="btn-audit")
                    yield Button("Doctor", id="btn-doctor")
                    yield Button("Init Repo", id="btn-init")
                with Horizontal(classes="btn-row"):
                    yield Button("Backup Dotfiles", id="btn-backup")
                    yield Button("Check Drift", id="btn-drift")
                    yield Button("Update Flake", id="btn-update")
                    yield Button("GC Store", id="btn-gc")
                    yield Button("Rollback Prev", variant="warning", id="btn-rollback")
                yield RichLog(id="main-log", wrap=True, markup=False)

            with TabPane("2 Search & Install (nixpkgs + NUR)", id="tab-search"):
                with Horizontal(classes="btn-row"):
                    yield Input(
                        placeholder="Search nixpkgs & NUR (e.g. ripgrep, vlc, ublock)...",
                        id="inp-search-query",
                        classes="setting-input",
                    )
                    yield Button("All*", variant="primary", id="btn-src-all")
                    yield Button("nixpkgs", id="btn-src-nixpkgs")
                    yield Button("NUR", id="btn-src-nur")
                    yield Button("Search", variant="success", id="btn-do-search")
                    yield Button("Refresh NUR", id="btn-refresh-nur")
                yield DataTable(id="search-results-table", cursor_type="row")
                yield Static("Enter a query and press Enter or Search to browse nixpkgs and NUR.", id="search-selected-info")
                with Horizontal(classes="btn-row"):
                    yield Button("Install -> CLI", variant="primary", id="btn-install-cli")
                    yield Button("Install -> GUI", variant="primary", id="btn-install-gui")
                    yield Button("Install -> NUR", variant="primary", id="btn-install-nur")
                    yield Button("Install & Safe Switch", variant="success", id="btn-install-switch")
                    yield Button("Remove", variant="error", id="btn-remove-pkg")

            with TabPane("3 Packages & Modules", id="tab-packages"):
                with Horizontal(classes="btn-row"):
                    yield Label("nix-flatpak:", classes="setting-label")
                    yield Switch(value=False, id="sw-flatpak-enable")
                    yield Button("Reload", id="btn-pkg-reload")
                    yield Button("Format (nix fmt)", id="btn-pkg-fmt")
                    yield Button("Edit core-cli.nix", id="btn-edit-cli")
                    yield Button("Edit gui.nix", id="btn-edit-gui")
                with Horizontal(classes="btn-row"):
                    yield Input(placeholder="Add nixpkgs/NUR attr (e.g. ripgrep, nur.repos....)", id="inp-add-pkg", classes="setting-input")
                    yield Button("Add to CLI", variant="primary", id="btn-add-cli")
                    yield Button("Add to GUI", id="btn-add-gui")
                    yield Button("Add to NUR", id="btn-add-nur")
                yield VerticalScroll(id="pkg-list")

            with TabPane("4 Drift & Arch Cleanup", id="tab-cleanup"):
                with Horizontal(classes="btn-row"):
                    yield Button("Refresh Drift & Cleanup", variant="primary", id="btn-refresh-cleanup")
                    yield Button("Sync Manifest", id="btn-sync-manifest")
                yield RichLog(id="cleanup-log", wrap=True, markup=False)

            with TabPane("5 Settings", id="tab-settings"):
                with Horizontal(classes="btn-row"):
                    yield Button("Save Settings", variant="primary", id="btn-save-settings")
                    yield Button("Reset Defaults", id="btn-reset-settings")
                with VerticalScroll(id="settings-scroll"):
                    with Horizontal(classes="setting-row"):
                        yield Label("Rollback timer X (seconds, 5-600):", classes="setting-label")
                        yield Input(value=str(self.settings.rollback_timeout_sec), id="set-timeout", classes="setting-input")
                    with Horizontal(classes="setting-row"):
                        yield Label("Nix Config Directory:", classes="setting-label")
                        yield Input(value=self.settings.config_dir, id="set-config-dir", classes="setting-input")
                    with Horizontal(classes="setting-row"):
                        yield Label("Flake Target (blank = auto):", classes="setting-label")
                        yield Input(value=self.settings.flake_target, id="set-target", classes="setting-input")
                    with Horizontal(classes="setting-row"):
                        yield Label("Custom Post-Switch Smoke Cmd:", classes="setting-label")
                        yield Input(value=self.settings.custom_smoke_cmd, id="set-smoke-cmd", classes="setting-input")
                    with Horizontal(classes="setting-row"):
                        yield Label("GC Keep Since:", classes="setting-label")
                        yield Input(value=self.settings.gc_keep_since, id="set-gc-since", classes="setting-input")
                    with Horizontal(classes="setting-row"):
                        yield Label("GC Keep Count:", classes="setting-label")
                        yield Input(value=str(self.settings.gc_keep_count), id="set-gc-count", classes="setting-input")
                    with Horizontal(classes="setting-row"):
                        yield Label("Auto git add untracked files:", classes="setting-label")
                        yield Switch(value=self.settings.auto_git_add, id="set-auto-git")
                    with Horizontal(classes="setting-row"):
                        yield Label("Auto backup dotfiles on switch:", classes="setting-label")
                        yield Switch(value=self.settings.auto_backup, id="set-auto-backup")
                    with Horizontal(classes="setting-row"):
                        yield Label("Auto format .nix (nixfmt):", classes="setting-label")
                        yield Switch(value=self.settings.auto_format, id="set-auto-format")
                    with Horizontal(classes="setting-row"):
                        yield Label("Retry switch on sd-switch timeout:", classes="setting-label")
                        yield Switch(value=self.settings.retry_sd_switch, id="set-retry-sd")
                    with Horizontal(classes="setting-row"):
                        yield Label("Discard repo edits on rollback:", classes="setting-label")
                        yield Switch(value=self.settings.revert_repo_on_rollback, id="set-revert-repo")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#search-results-table", DataTable)
        table.add_columns("Source", "Attribute", "Version", "Status", "Description")
        self.action_refresh_all()

    def action_show_tab(self, tab_id: str) -> None:
        self.set_focus(None)
        self.query_one("#tabs", TabbedContent).active = tab_id

    def log_main(self, msg: str) -> None:
        self.query_one("#main-log", RichLog).write(msg)

    def _update_banner(self) -> None:
        host = gather_host_info()
        cfg = Path(self.settings.config_dir)
        nix_txt = "yes" if host.has_nix else "no"
        nh_txt = "yes" if host.has_nh else "no"
        repo_txt = "ready" if (cfg / "flake.nix").exists() else "not initialized"
        self.query_one("#status-banner", Static).update(
            f"Target: {host.target} | OS: {host.os_id} | GPU: {host.gpu_vendor} | "
            f"Nix: {nix_txt} | nh: {nh_txt} | Repo ({cfg}): {repo_txt} | "
            f"Rollback Timer X: {self.settings.rollback_timeout_sec}s"
        )

    def _reload_packages_view(self) -> None:
        cfg = Path(self.settings.config_dir)
        flatpak_nix = cfg / "modules" / "home" / "flatpak.nix"
        fp_enabled, fp_ids = get_flatpak_state(flatpak_nix)
        sw = self.query_one("#sw-flatpak-enable", Switch)
        sw.value = fp_enabled

        container = self.query_one("#pkg-list", VerticalScroll)
        container.remove_children()

        for mod_name in ("core-cli.nix", "gui.nix", "nur.nix"):
            mod_path = cfg / "modules" / "home" / mod_name
            entries = read_packages_block(mod_path)
            container.mount(Static(f"=== {mod_name} ({len(entries)} entries) ==="))
            for entry in entries:
                label = f"[{'ON' if entry.enabled else 'OFF'}] {entry.name} ({mod_name})"
                variant = "success" if entry.enabled else "default"
                btn = Button(label, variant=variant, name=f"pkg|{mod_name}|{entry.name}|{int(entry.enabled)}")
                container.mount(btn)

        if fp_ids:
            container.mount(Static(f"=== flatpak.nix ({len(fp_ids)} apps) ==="))
            for app_id in fp_ids:
                container.mount(Static(f"  • {app_id}"))

    def action_refresh_all(self) -> None:
        self._update_banner()
        self._reload_packages_view()
        if self._search_results:
            self._populate_search_table(self._search_results, [])

    def _run_captured(self, title: str, fn: Callable[[], int], target_log: str = "#main-log") -> None:
        log = self.query_one(target_log, RichLog)
        log.write(f"--- {title} ---")
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            rc = fn()
        for line in buf.getvalue().splitlines():
            log.write(line)
        log.write(f"[{title}] exited {rc}\n")

    def _open_in_editor(self, file_path: Path) -> None:
        editor = os.environ.get("EDITOR") or ("micro" if shutil.which("micro") else "nano")
        cmd_parts = shlex.split(editor)
        with self.suspend():
            subprocess.run([*cmd_parts, str(file_path)], check=False)
        self.action_refresh_all()

    def _set_search_source(self, source: str) -> None:
        self._search_source = source
        labels = {
            "all": ("btn-src-all", "All"),
            "nixpkgs": ("btn-src-nixpkgs", "nixpkgs"),
            "nur": ("btn-src-nur", "NUR"),
        }
        for key, (bid, text) in labels.items():
            btn = self.query_one(f"#{bid}", Button)
            if key == source:
                btn.label = f"{text}*"
                btn.variant = "primary"
            else:
                btn.label = text
                btn.variant = "default"

    @work(thread=True)
    def _run_search_worker(self, query: str, source: str, force_refresh_nur: bool = False) -> None:
        cfg = Path(self.settings.config_dir)
        self.call_from_thread(
            self.query_one("#search-selected-info", Static).update,
            f"Searching {source} for '{query}'...",
        )
        results, warnings = self._search_fn(
            query,
            source=source,
            config_dir=cfg,
            limit=40,
            force_refresh_nur=force_refresh_nur,
            nur_cache_path=self._nur_cache_path,
        )
        self.call_from_thread(self._populate_search_table, results, warnings)

    def _populate_search_table(self, results: list[SearchResult], warnings: list[str]) -> None:
        self._search_results = results
        installed = list_installed_attrs(Path(self.settings.config_dir))
        table = self.query_one("#search-results-table", DataTable)
        table.clear()
        for idx, item in enumerate(results):
            status = "installed" if item.attr in installed else "-"
            desc = item.description[:72] + ("..." if len(item.description) > 72 else "")
            table.add_row(item.source, item.attr, item.version or "-", status, desc, key=str(idx))

        info = self.query_one("#search-selected-info", Static)
        if warnings:
            for w in warnings:
                self.log_main(f"[search] {w}")
        if results:
            table.move_cursor(row=0)
            self._update_selected_info(results[0], warnings)
        else:
            warn_txt = f" ({'; '.join(warnings)})" if warnings else ""
            info.update(f"No matching packages found{warn_txt}.")

    def _update_selected_info(self, item: SearchResult, warnings: list[str] | None = None) -> None:
        installed = list_installed_attrs(Path(self.settings.config_dir))
        state_txt = "INSTALLED" if item.attr in installed else "not installed"
        warn_txt = f" | Warn: {'; '.join(warnings)}" if warnings else ""
        self.query_one("#search-selected-info", Static).update(
            f"[{item.source}] {item.attr} ({item.version or 'n/a'}) [{state_txt}] — {item.description}{warn_txt}"
        )

    def _selected_search_result(self) -> SearchResult | None:
        if not self._search_results:
            return None
        table = self.query_one("#search-results-table", DataTable)
        row_idx = table.cursor_row
        if 0 <= row_idx < len(self._search_results):
            return self._search_results[row_idx]
        return None

    def _install_selected(self, module_override: str | None = None, then_switch: bool = False) -> None:
        item = self._selected_search_result()
        if not item:
            self.query_one("#search-selected-info", Static).update("No package selected.")
            return
        cfg = Path(self.settings.config_dir)
        host = gather_host_info()
        target_mod = module_override or ("nur.nix" if item.source == "nur" else "core-cli.nix")
        ok, msg = install_package_to_module(cfg, item.attr, target_mod, host.hostname)
        status_line = f"[install] {item.attr} -> {target_mod}: {'OK' if ok else msg}"
        self.log_main(status_line)
        self.query_one("#search-selected-info", Static).update(status_line)
        self._reload_packages_view()
        if self._search_results:
            self._populate_search_table(self._search_results, [])
        if ok and then_switch:
            self.action_guarded_switch()

    def _remove_selected(self) -> None:
        item = self._selected_search_result()
        if not item:
            self.query_one("#search-selected-info", Static).update("No package selected.")
            return
        cfg = Path(self.settings.config_dir)
        ok, msg = remove_package_from_modules(cfg, item.attr)
        status_line = f"[remove] {item.attr}: {'OK' if ok else msg}"
        self.log_main(status_line)
        self.query_one("#search-selected-info", Static).update(status_line)
        self._reload_packages_view()
        if self._search_results:
            self._populate_search_table(self._search_results, [])

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if 0 <= event.cursor_row < len(self._search_results):
            self._update_selected_info(self._search_results[event.cursor_row])

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "inp-search-query" and event.value.strip():
            self._run_search_worker(event.value.strip(), self._search_source, False)

    @work(thread=True)
    def _run_guarded_switch_worker(self) -> None:
        self.call_from_thread(self.log_main, f"--- Guarded Switch (X={self.settings.rollback_timeout_sec}s) ---")
        outcome = guarded_switch(
            settings=self.settings,
            log=lambda line: self.call_from_thread(self.log_main, line),
            spawn_bg_watchdog=True,
        )
        self.call_from_thread(self._handle_switch_outcome, outcome)

    def _handle_switch_outcome(self, outcome: SwitchOutcome) -> None:
        if outcome.pending_confirmation:
            self.push_screen(
                ConfirmSwitchModal(outcome, self.settings.rollback_timeout_sec),
                callback=self._on_confirm_modal_result,
            )
            return
        if outcome.rolled_back:
            self.log_main("[DONE] Smoke check failed -> automatically rolled back.")
            self.action_refresh_all()
            return
        if outcome.diagnosis:
            self.push_screen(
                ErrorDiagnosisModal(outcome.diagnosis, outcome.output),
                callback=self._on_error_modal_result,
            )

    def _on_confirm_modal_result(self, result: str | None) -> None:
        if result == "confirmed":
            self.log_main("[OK] New Home Manager profile confirmed and kept.")
        else:
            self.log_main("[ROLLED BACK] Reverted to previous generation and dotfiles.")
        self.action_refresh_all()

    def _on_error_modal_result(self, result: str | None) -> None:
        if result and result.startswith("edit:"):
            file_str = result.split(":", 1)[1]
            self._open_in_editor(Path(file_str))

    def action_guarded_switch(self) -> None:
        self._run_guarded_switch_worker()

    def _save_settings_from_inputs(self) -> None:
        raw_timeout = self.query_one("#set-timeout", Input).value.strip()
        try:
            timeout_val = clamp_timeout(int(raw_timeout))
        except ValueError:
            timeout_val = self.settings.rollback_timeout_sec
            self.log_main(f"[WARN] Invalid timeout '{raw_timeout}'; keeping {timeout_val}s.")

        raw_gc = self.query_one("#set-gc-count", Input).value.strip()
        try:
            gc_count = max(1, int(raw_gc))
        except ValueError:
            gc_count = self.settings.gc_keep_count

        self.settings = HomelanderSettings(
            config_dir=self.query_one("#set-config-dir", Input).value.strip() or self.settings.config_dir,
            flake_target=self.query_one("#set-target", Input).value.strip(),
            rollback_timeout_sec=timeout_val,
            custom_smoke_cmd=self.query_one("#set-smoke-cmd", Input).value.strip(),
            gc_keep_since=self.query_one("#set-gc-since", Input).value.strip() or "7d",
            gc_keep_count=gc_count,
            auto_git_add=self.query_one("#set-auto-git", Switch).value,
            auto_backup=self.query_one("#set-auto-backup", Switch).value,
            auto_format=self.query_one("#set-auto-format", Switch).value,
            retry_sd_switch=self.query_one("#set-retry-sd", Switch).value,
            revert_repo_on_rollback=self.query_one("#set-revert-repo", Switch).value,
        )
        saved = save_settings(self.settings, self.settings_path)
        self.query_one("#set-timeout", Input).value = str(self.settings.rollback_timeout_sec)
        self.log_main(f"[SETTINGS] Saved to {saved} (X={self.settings.rollback_timeout_sec}s).")
        self.action_refresh_all()

    def _reset_settings(self) -> None:
        self.settings = HomelanderSettings()
        save_settings(self.settings, self.settings_path)
        self.query_one("#set-timeout", Input).value = str(self.settings.rollback_timeout_sec)
        self.query_one("#set-config-dir", Input).value = self.settings.config_dir
        self.query_one("#set-target", Input).value = self.settings.flake_target
        self.query_one("#set-smoke-cmd", Input).value = self.settings.custom_smoke_cmd
        self.query_one("#set-gc-since", Input).value = self.settings.gc_keep_since
        self.query_one("#set-gc-count", Input).value = str(self.settings.gc_keep_count)
        self.query_one("#set-auto-git", Switch).value = self.settings.auto_git_add
        self.query_one("#set-auto-backup", Switch).value = self.settings.auto_backup
        self.query_one("#set-auto-format", Switch).value = self.settings.auto_format
        self.query_one("#set-retry-sd", Switch).value = self.settings.retry_sd_switch
        self.query_one("#set-revert-repo", Switch).value = self.settings.revert_repo_on_rollback
        self.log_main("[SETTINGS] Reset to defaults.")
        self.action_refresh_all()

    def on_switch_changed(self, event: Switch.Changed) -> None:
        if event.switch.id == "sw-flatpak-enable":
            flatpak_nix = Path(self.settings.config_dir) / "modules" / "home" / "flatpak.nix"
            if flatpak_nix.exists():
                ok, msg = set_flatpak_enabled(flatpak_nix, event.value)
                self.log_main(f"[flatpak.nix] enable={event.value} ({'OK' if ok else msg})")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        btn = event.button
        cfg = Path(self.settings.config_dir)
        host = gather_host_info()
        manifest = cfg / "hosts" / host.hostname / "arch-packages.txt"

        if btn.name and btn.name.startswith("pkg|"):
            _tag, mod_name, pkg_name, cur_enabled = btn.name.split("|", 3)
            new_state = cur_enabled == "0"
            ok, msg = set_package_enabled(cfg / "modules" / "home" / mod_name, pkg_name, new_state)
            self.log_main(f"[{mod_name}] {pkg_name} -> {'enabled' if new_state else 'disabled'} ({msg if not ok else 'OK'})")
            self._reload_packages_view()
            return

        bid = btn.id
        if bid == "btn-switch":
            self.action_guarded_switch()
        elif bid == "btn-test":
            self._run_shell_cmd("Dry Build", ["just", "-f", str(cfg / "justfile"), "test"])
        elif bid == "btn-audit":
            self._run_captured("Audit System", lambda: run_audit(write_report=str(cfg / "hosts" / host.hostname / "migration-audit.md")))
        elif bid == "btn-doctor":
            self._run_captured("Doctor", lambda: run_doctor(str(cfg)))
        elif bid == "btn-init":
            self._run_captured("Init Repo", lambda: run_init(str(cfg)))
            self.action_refresh_all()
        elif bid == "btn-backup":
            self._run_captured("Backup Dotfiles", lambda: run_backup(apply=True))
        elif bid == "btn-drift":
            self._run_captured("Arch Drift", lambda: run_drift(str(manifest)))
        elif bid == "btn-update":
            self._run_shell_cmd("Update Flake", ["nix", "flake", "update", "--flake", str(cfg)])
        elif bid == "btn-gc":
            self._run_shell_cmd(
                "GC Store",
                ["nh", "clean", "all", "--keep-since", self.settings.gc_keep_since, "--keep", str(self.settings.gc_keep_count)],
            )
        elif bid == "btn-rollback":
            ok, msg = rollback_pending_or_previous(str(cfg))
            self.log_main(f"[Rollback] ok={ok}: {msg}")
        elif bid == "btn-src-all":
            self._set_search_source("all")
        elif bid == "btn-src-nixpkgs":
            self._set_search_source("nixpkgs")
        elif bid == "btn-src-nur":
            self._set_search_source("nur")
        elif bid == "btn-do-search":
            q = self.query_one("#inp-search-query", Input).value.strip()
            if q:
                self._run_search_worker(q, self._search_source, False)
        elif bid == "btn-refresh-nur":
            q = self.query_one("#inp-search-query", Input).value.strip() or "firefox"
            self._run_search_worker(q, "nur", True)
        elif bid == "btn-install-cli":
            self._install_selected("core-cli.nix", then_switch=False)
        elif bid == "btn-install-gui":
            self._install_selected("gui.nix", then_switch=False)
        elif bid == "btn-install-nur":
            self._install_selected("nur.nix", then_switch=False)
        elif bid == "btn-install-switch":
            self._install_selected(None, then_switch=True)
        elif bid == "btn-remove-pkg":
            self._remove_selected()
        elif bid == "btn-pkg-reload":
            self._reload_packages_view()
        elif bid == "btn-pkg-fmt":
            self._run_shell_cmd("nix fmt", ["nix", "fmt", str(cfg)])
        elif bid == "btn-edit-cli":
            self._open_in_editor(cfg / "modules" / "home" / "core-cli.nix")
        elif bid == "btn-edit-gui":
            self._open_in_editor(cfg / "modules" / "home" / "gui.nix")
        elif bid in ("btn-add-cli", "btn-add-gui", "btn-add-nur"):
            inp = self.query_one("#inp-add-pkg", Input)
            pkg = inp.value.strip()
            if pkg:
                mod = "core-cli.nix" if bid == "btn-add-cli" else ("gui.nix" if bid == "btn-add-gui" else "nur.nix")
                ok, msg = install_package_to_module(cfg, pkg, mod, host.hostname)
                self.log_main(f"[{mod}] add {pkg}: {'OK' if ok else msg}")
                inp.value = ""
                self._reload_packages_view()
        elif bid == "btn-refresh-cleanup":
            self._run_captured("Drift Check", lambda: run_drift(str(manifest)), target_log="#cleanup-log")
            self._run_captured("Safe Arch Cleanup", lambda: run_cleanup_arch(str(cfg)), target_log="#cleanup-log")
        elif bid == "btn-sync-manifest":
            self._run_captured("Sync Manifest", lambda: run_drift(str(manifest), update_manifest=True), target_log="#cleanup-log")
        elif bid == "btn-save-settings":
            self._save_settings_from_inputs()
        elif bid == "btn-reset-settings":
            self._reset_settings()

    @work(thread=True)
    def _run_shell_cmd(self, title: str, cmd: list[str]) -> None:
        self.call_from_thread(self.log_main, f"--- {title}: {' '.join(cmd)} ---")
        res = subprocess.run(cmd, text=True, capture_output=True, check=False)
        for line in (res.stdout + "\n" + res.stderr).splitlines():
            if line.strip():
                self.call_from_thread(self.log_main, line)
        self.call_from_thread(self.log_main, f"[{title}] exited {res.returncode}\n")


def run_tui(config_dir: str | None = None, settings_path: Path | None = None) -> int:
    """Launch the interactive Textual TUI."""
    app = HomelanderApp(settings_path=settings_path, config_dir_override=config_dir)
    app.run()
    return 0
