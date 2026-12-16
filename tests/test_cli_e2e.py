"""Subprocess CLI end-to-end tests for bin/homelander."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

BIN = str(Path(__file__).resolve().parent.parent / "bin" / "homelander")


def _run_cli(args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run([BIN, *args], text=True, capture_output=True, env=merged_env, check=False)


def test_cli_version():
    res = _run_cli(["--version"])
    assert res.returncode == 0
    assert "homelander 0.1.0" in res.stdout


def test_cli_non_tty_bare_prints_help_and_confirm_no_pending(fake_host, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    res = _run_cli([])
    assert res.returncode == 0
    assert "usage: homelander" in res.stdout

    res_conf = _run_cli(["confirm"])
    assert res_conf.returncode == 1
    assert "No pending switch" in res_conf.stdout


def test_cli_full_dry_run_workflow(fake_host, tmp_path: Path):
    target = tmp_path / "repo"

    res = _run_cli(["audit"])
    assert res.returncode == 0
    assert "Audit complete (tester@mockarch)" in res.stdout

    res = _run_cli(["init", "--target", str(target), "--dry-run"])
    assert res.returncode == 0
    assert "[dry-run] Would scaffold Nix config repo" in res.stdout
    assert not target.exists()

    res = _run_cli(["init", "--target", str(target), "--no-git"])
    assert res.returncode == 0
    assert (target / "flake.nix").is_file()

    res = _run_cli(["drift", "--manifest", str(target / "hosts" / "mockarch" / "arch-packages.txt"), "--strict"])
    assert res.returncode == 0

    res = _run_cli(["install-nix", "--installer", "determinate", "--init", "none"])
    assert res.returncode == 0
    assert "[dry-run]" in res.stdout

    res = _run_cli(["uninstall"])
    assert res.returncode == 0


def test_cli_search_json_and_text_with_nur_cache(fake_host, tmp_path: Path):
    cache_home = tmp_path / "xdg-cache"
    nur_dir = cache_home / "homelander"
    nur_dir.mkdir(parents=True)
    (nur_dir / "nur-index.json").write_text(
        json.dumps(
            [
                {
                    "uri": "/repos/demo/",
                    "title": "demo",
                    "content": "Packages Name Attribute Description demo-cli-1.2.3 nur.repos.demo.demo-cli Demo CLI utility",
                }
            ]
        ),
        encoding="utf-8",
    )
    env = {"XDG_CACHE_HOME": str(cache_home)}
    res_txt = _run_cli(["search", "demo-cli", "--source", "nur"], env=env)
    assert res_txt.returncode == 0
    assert "nur.repos.demo.demo-cli" in res_txt.stdout

    res_json = _run_cli(["search", "demo-cli", "--source", "nur", "--json"], env=env)
    assert res_json.returncode == 0
    parsed = json.loads(res_json.stdout)
    assert len(parsed) == 1
    assert parsed[0]["version"] == "1.2.3"


def test_cli_guarded_switch_missing_flake_and_rollback_no_state(fake_host, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    res_sw = _run_cli(["switch", "--config-dir", str(tmp_path / "missing"), "--guarded"])
    assert res_sw.returncode == 1
    assert "missing_flake" in res_sw.stdout

    res_rb = _run_cli(["rollback", "--config-dir", str(tmp_path / "missing")])
    assert res_rb.returncode == 1
    assert "No pending switch" in res_rb.stdout
