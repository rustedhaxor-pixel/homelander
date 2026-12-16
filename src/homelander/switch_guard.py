"""Tight-knit guarded Home Manager switch, auto-fixer, smoke checks, and detached watchdog."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .operations import SCRIPTS_DIR, run_backup, run_doctor, run_restore
from .settings import HomelanderSettings, default_state_dir, load_settings
from .system import gather_host_info

LogFn = Callable[[str], None]


@dataclass
class ErrorDiagnosis:
    """Structured diagnosis of a build/switch failure."""

    kind: str
    auto_fixable: bool
    summary: str
    suggested_action: str
    file_hint: str | None = None


@dataclass
class SmokeCheckResult:
    """Result of one post-switch verification check."""

    name: str
    passed: bool
    detail: str


@dataclass
class SwitchOutcome:
    """Overall outcome of a guarded switch attempt."""

    success: bool
    pending_confirmation: bool = False
    rolled_back: bool = False
    switch_id: str = ""
    deadline_epoch: float = 0.0
    previous_generation: str = ""
    backup_dir: str = ""
    smoke_results: list[SmokeCheckResult] = field(default_factory=list)
    diagnosis: ErrorDiagnosis | None = None
    output: str = ""


def pending_state_path() -> Path:
    return default_state_dir() / "pending-switch.json"


def watchdog_log_path() -> Path:
    return default_state_dir() / "watchdog.log"


def _write_json_atomic(path: Path, data: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def read_pending_state() -> dict[str, object] | None:
    path = pending_state_path()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def get_current_generation_path() -> str:
    """Return the active Home Manager generation store path if present."""
    home = Path.home()
    candidates = [
        home / ".local" / "state" / "nix" / "profiles" / "home-manager",
        home / ".nix-profile",
    ]
    for link in candidates:
        if link.exists() or link.is_symlink():
            real = os.path.realpath(link)
            if (
                "home-manager-generation" in real
                or real.startswith("/nix/store/")
                or (Path(real) / "activate").is_file()
            ):
                return real
    if shutil.which("home-manager"):
        res = subprocess.run(
            ["home-manager", "generations"],
            text=True,
            capture_output=True,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            parts = res.stdout.splitlines()[0].split()
            if parts:
                return parts[-1]
    return ""


def diagnose_error(output: str) -> ErrorDiagnosis:
    """Classify common Nix / Home Manager failures into actionable diagnoses."""
    if re.search(r"Path '[^']+' does not exist|error: path '[^']+' does not exist", output):
        return ErrorDiagnosis(
            kind="untracked_file",
            auto_fixable=True,
            summary="Flake evaluation could not see an untracked file in the Git repo.",
            suggested_action="Stage new files with `git add` and retry.",
        )
    if "is in the way" in output or "clobber" in output.lower():
        return ErrorDiagnosis(
            kind="dotfile_collision",
            auto_fixable=True,
            summary="An existing dotfile collided with a Home Manager link target.",
            suggested_action="Back up colliding files and switch with `-b hm-backup`.",
        )
    if "timed out waiting on channel" in output or "flatpak-managed-install" in output:
        return ErrorDiagnosis(
            kind="sd_switch_timeout",
            auto_fixable=True,
            summary="systemd user unit activation timed out (e.g. Flatpak download).",
            suggested_action="Wait briefly or re-run switch once background unit settles.",
        )
    if "nh: command not found" in output or "No such file or directory: 'nh'" in output:
        return ErrorDiagnosis(
            kind="missing_nh",
            auto_fixable=True,
            summary="`nh` is not installed yet.",
            suggested_action="Use `nix run home-manager/master -- switch` bootstrap.",
        )
    if "non-nixos-gpu-setup" in output:
        return ErrorDiagnosis(
            kind="gpu_setup_needed",
            auto_fixable=False,
            summary="Host Mesa GPU link (/run/opengl-driver) is not configured yet.",
            suggested_action="Run `just gpu-setup` (requires sudo) to link Intel/AMD drivers.",
        )
    m_file = re.search(r"at (/[^\s:]+\.nix):(\d+):(\d+)", output)
    if m_file or "syntax error" in output.lower() or "undefined variable" in output.lower():
        hint = m_file.group(1) if m_file else None
        return ErrorDiagnosis(
            kind="nix_syntax_or_eval",
            auto_fixable=False,
            summary="Nix syntax or evaluation error in flake/module configuration.",
            suggested_action="Open the failing .nix file in your editor, fix the expression, and retry.",
            file_hint=hint,
        )
    return ErrorDiagnosis(
        kind="unknown",
        auto_fixable=False,
        summary="Build or activation failed with an unrecognized error.",
        suggested_action="Inspect the log output, fix the issue, or roll back.",
    )


def _auto_git_add(cfg: Path, log: LogFn) -> bool:
    if not (cfg / ".git").exists() or not shutil.which("git"):
        return False
    res = subprocess.run(["git", "-C", str(cfg), "add", "-A"], text=True, capture_output=True, check=False)
    if res.returncode == 0:
        log("[auto-fix] Staged flake files with `git add -A`.")
        return True
    return False


def _auto_format_nix(cfg: Path, log: LogFn) -> None:
    if shutil.which("nixfmt"):
        nix_files = [str(p) for p in cfg.rglob("*.nix")]
        if nix_files:
            subprocess.run(["nixfmt", *nix_files], text=True, capture_output=True, check=False)
            log("[pre-flight] Formatted .nix files with nixfmt.")


def _run_cmd_capture(cmd: list[str], cwd: Path | None = None, log: LogFn | None = None) -> tuple[int, str]:
    res = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        text=True,
        capture_output=True,
        check=False,
    )
    combined = (res.stdout + "\n" + res.stderr).strip()
    if log and combined:
        for line in combined.splitlines():
            log(line)
    return res.returncode, combined


def run_smoke_checks(cfg: Path, settings: HomelanderSettings) -> list[SmokeCheckResult]:
    """Run strict post-switch smoke checks (shell, git, doctor, optional custom cmd)."""
    host = gather_host_info()
    results: list[SmokeCheckResult] = []

    shell_bin = host.shell if Path(host.shell).exists() else "/bin/sh"
    res_shell = subprocess.run(
        [shell_bin, "-l", "-c", "true"],
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )
    results.append(
        SmokeCheckResult(
            name="login-shell",
            passed=res_shell.returncode == 0,
            detail=f"{shell_bin} -l -c true exited {res_shell.returncode}",
        )
    )

    res_git = subprocess.run(["git", "--version"], text=True, capture_output=True, timeout=5, check=False)
    results.append(
        SmokeCheckResult(
            name="git",
            passed=res_git.returncode == 0,
            detail=res_git.stdout.strip() or f"exit {res_git.returncode}",
        )
    )

    doctor_rc = run_doctor(str(cfg))
    results.append(
        SmokeCheckResult(
            name="doctor",
            passed=doctor_rc == 0,
            detail="no critical failures" if doctor_rc == 0 else "doctor reported [FAIL]",
        )
    )

    if settings.custom_smoke_cmd.strip():
        res_custom = subprocess.run(
            settings.custom_smoke_cmd,
            shell=True,
            text=True,
            capture_output=True,
            timeout=15,
            check=False,
        )
        results.append(
            SmokeCheckResult(
                name="custom-smoke",
                passed=res_custom.returncode == 0,
                detail=f"`{settings.custom_smoke_cmd}` exited {res_custom.returncode}",
            )
        )

    return results


def execute_rollback(state: dict[str, object], log: LogFn | None = None) -> tuple[bool, str]:
    """Execute rollback from a switch state record atomically."""
    emit = log or (lambda msg: None)
    state_path = pending_state_path()

    # Claim rollback atomically so concurrent watchdog + TUI cannot double-execute
    claimed = dict(state)
    claimed["status"] = "rolled_back"
    claimed["rolled_back_at"] = time.time()
    _write_json_atomic(state_path, claimed)

    errors: list[str] = []
    prev_gen = str(state.get("previous_generation", "") or "")
    backup_dir = str(state.get("backup_dir", "") or "")
    config_dir = str(state.get("config_dir", "") or "")
    revert_repo = bool(state.get("revert_repo_on_rollback", False))

    if prev_gen:
        activate = Path(prev_gen) / "activate"
        if activate.exists() and os.access(activate, os.X_OK):
            emit(f"[rollback] Activating previous generation: {activate}")
            res = subprocess.run([str(activate)], text=True, capture_output=True, check=False)
            if res.returncode != 0:
                errors.append(f"activate exited {res.returncode}: {res.stderr.strip()}")
        else:
            errors.append(f"Previous generation activate script missing: {activate}")
    else:
        emit("[rollback] No previous generation recorded; skipping HM generation revert.")

    if backup_dir and Path(backup_dir).is_dir():
        emit(f"[rollback] Restoring dotfiles from {backup_dir}")
        rc_res = run_restore(backup_dir, apply=True)
        if rc_res != 0:
            errors.append("dotfile restore failed")

    if revert_repo and config_dir and (Path(config_dir) / ".git").exists():
        emit(f"[rollback] Reverting uncommitted git changes in {config_dir}")
        subprocess.run(["git", "-C", config_dir, "checkout", "--", "."], check=False)

    if errors:
        return False, "; ".join(errors)
    return True, "Rolled back cleanly to previous generation and dotfiles."


def confirm_pending_switch(switch_id: str | None = None) -> tuple[bool, str]:
    """Confirm an active pending switch so the detached watchdog exits without rolling back."""
    state = read_pending_state()
    if not state:
        return False, "No pending switch state found."
    if switch_id and state.get("switch_id") != switch_id:
        return False, "Pending switch ID does not match."
    if state.get("status") != "pending":
        return False, f"Switch is already in state: {state.get('status')}"

    updated = dict(state)
    updated["status"] = "confirmed"
    updated["confirmed_at"] = time.time()
    _write_json_atomic(pending_state_path(), updated)
    return True, "Confirmed new Home Manager profile; watchdog disarmed."


def rollback_pending_or_previous(config_dir: str | None = None) -> tuple[bool, str]:
    """Roll back pending switch immediately, or fall back to previous HM generation."""
    state = read_pending_state()
    if state and state.get("status") == "pending":
        return execute_rollback(state)

    if shutil.which("home-manager"):
        res = subprocess.run(["home-manager", "generations"], text=True, capture_output=True, check=False)
        if res.returncode == 0:
            lines = [line.strip() for line in res.stdout.splitlines() if line.strip()]
            if len(lines) >= 2:
                prev_path = lines[1].split()[-1]
                return execute_rollback(
                    {
                        "previous_generation": prev_path,
                        "backup_dir": "",
                        "config_dir": config_dir or "",
                        "revert_repo_on_rollback": False,
                    }
                )
    return False, "No pending switch or previous Home Manager generation found."


def spawn_watchdog(switch_id: str) -> int:
    """Launch a detached background watchdog process that survives terminal exits."""
    src_dir = str(Path(__file__).resolve().parent.parent)
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_dir}:{existing_pp}" if existing_pp else src_dir

    log_file = watchdog_log_path()
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as fh:
        proc = subprocess.Popen(
            [sys.executable, "-m", "homelander.cli", "_watchdog", "--switch-id", switch_id],
            stdin=subprocess.DEVNULL,
            stdout=fh,
            stderr=fh,
            env=env,
            start_new_session=True,
        )
    return proc.pid


def run_watchdog(switch_id: str, poll_interval: float = 0.25) -> int:
    """Detached watchdog loop: auto-rolls back if still pending past deadline."""
    while True:
        state = read_pending_state()
        if not state or state.get("switch_id") != switch_id:
            return 0
        status = state.get("status")
        if status != "pending":
            return 0
        deadline = float(state.get("deadline_epoch", 0.0))
        if time.time() >= deadline:
            ok, msg = execute_rollback(state, log=lambda m: print(f"[watchdog] {m}", flush=True))
            print(f"[watchdog] Finalize rollback ok={ok}: {msg}", flush=True)
            return 0 if ok else 1
        time.sleep(poll_interval)


def guarded_switch(
    settings: HomelanderSettings | None = None,
    log: LogFn | None = None,
    spawn_bg_watchdog: bool = True,
) -> SwitchOutcome:
    """Run full pre-flight, dry-build, auto-fix, switch, smoke checks, and arm watchdog."""
    cfg_settings = settings or load_settings()
    emit = log or (lambda msg: None)
    host = gather_host_info()
    cfg = Path(cfg_settings.config_dir).expanduser().resolve()
    target = cfg_settings.flake_target.strip() or host.target

    if not (cfg / "flake.nix").exists():
        diag = ErrorDiagnosis(
            kind="missing_flake",
            auto_fixable=False,
            summary=f"No flake.nix found in {cfg}",
            suggested_action="Run `homelander init` first or update Config Dir in Settings.",
        )
        return SwitchOutcome(success=False, diagnosis=diag, output=diag.summary)

    # Step 1: Pre-flight snapshot & generation capture
    prev_gen = get_current_generation_path()
    backup_dir = ""
    if cfg_settings.auto_backup:
        bak_path = Path.home() / ".local" / "share" / "homelander-backups" / f"switch-{int(time.time())}"
        run_backup(str(bak_path), apply=True)
        backup_dir = str(bak_path)
        emit(f"[pre-flight] Backed up dotfiles to {backup_dir}")

    if cfg_settings.auto_git_add:
        _auto_git_add(cfg, emit)
    if cfg_settings.auto_format:
        _auto_format_nix(cfg, emit)

    # Step 2: Dry-build gate (never touch live generation on syntax/eval error)
    use_nh = shutil.which("nh") is not None
    build_cmd = (
        ["nh", "home", "build", "-c", target, str(cfg)]
        if use_nh
        else ["nix", "build", f"{cfg}#homeConfigurations.\"{target}\".activationPackage", "--no-link"]
    )
    emit(f"[build] Running: {' '.join(build_cmd)}")
    rc, out = _run_cmd_capture(build_cmd, cwd=cfg, log=emit)
    if rc != 0:
        diag = diagnose_error(out)
        if diag.auto_fixable and diag.kind == "untracked_file":
            _auto_git_add(cfg, emit)
            rc, out = _run_cmd_capture(build_cmd, cwd=cfg, log=emit)
        if rc != 0:
            return SwitchOutcome(
                success=False,
                previous_generation=prev_gen,
                backup_dir=backup_dir,
                diagnosis=diagnose_error(out),
                output=out,
            )

    # Step 3: Activate new generation
    if use_nh:
        switch_cmd = ["nh", "home", "switch", "-b", "hm-backup", "-c", target, str(cfg)]
    else:
        switch_cmd = [str(SCRIPTS_DIR / "bootstrap-hm.sh"), "--flake-dir", str(cfg), "--target", target, "--apply"]

    emit(f"[switch] Running: {' '.join(switch_cmd)}")
    rc, out = _run_cmd_capture(switch_cmd, cwd=cfg, log=emit)
    if rc != 0:
        diag = diagnose_error(out)
        if diag.auto_fixable and diag.kind == "sd_switch_timeout" and cfg_settings.retry_sd_switch:
            emit("[auto-fix] Retrying switch once after systemd unit timeout...")
            time.sleep(2)
            rc, out = _run_cmd_capture(switch_cmd, cwd=cfg, log=emit)
        if rc != 0:
            return SwitchOutcome(
                success=False,
                previous_generation=prev_gen,
                backup_dir=backup_dir,
                diagnosis=diagnose_error(out),
                output=out,
            )

    # Step 4: Strict post-switch smoke checks
    smoke = run_smoke_checks(cfg, cfg_settings)
    for item in smoke:
        emit(f"[smoke] {'PASS' if item.passed else 'FAIL'} {item.name}: {item.detail}")

    if any(not item.passed for item in smoke):
        emit("[smoke] Critical smoke check failed; rolling back immediately!")
        execute_rollback(
            {
                "previous_generation": prev_gen,
                "backup_dir": backup_dir,
                "config_dir": str(cfg),
                "revert_repo_on_rollback": cfg_settings.revert_repo_on_rollback,
            },
            log=emit,
        )
        return SwitchOutcome(
            success=False,
            rolled_back=True,
            previous_generation=prev_gen,
            backup_dir=backup_dir,
            smoke_results=smoke,
            output="Post-switch smoke check failed; automatically rolled back.",
        )

    # Step 5: Arm detached X-second confirmation watchdog
    switch_id = uuid.uuid4().hex[:12]
    deadline = time.time() + cfg_settings.rollback_timeout_sec
    state: dict[str, object] = {
        "switch_id": switch_id,
        "status": "pending",
        "timeout_sec": cfg_settings.rollback_timeout_sec,
        "deadline_epoch": deadline,
        "previous_generation": prev_gen,
        "backup_dir": backup_dir,
        "config_dir": str(cfg),
        "revert_repo_on_rollback": cfg_settings.revert_repo_on_rollback,
        "target": target,
    }
    _write_json_atomic(pending_state_path(), state)

    if spawn_bg_watchdog:
        pid = spawn_watchdog(switch_id)
        state["watchdog_pid"] = pid
        _write_json_atomic(pending_state_path(), state)
        emit(f"[watchdog] Armed {cfg_settings.rollback_timeout_sec}s rollback timer (PID {pid}).")

    return SwitchOutcome(
        success=True,
        pending_confirmation=True,
        switch_id=switch_id,
        deadline_epoch=deadline,
        previous_generation=prev_gen,
        backup_dir=backup_dir,
        smoke_results=smoke,
        output=out,
    )
