"""Tests for nixpkgs/NUR search parsing, caching, and NUR module patching."""

from __future__ import annotations

import json
import stat
from pathlib import Path

from homelander.nix_editor import (
    ensure_nur_configured,
    install_package_to_module,
    list_installed_attrs,
    read_packages_block,
    remove_package_from_modules,
    validate_nix_syntax,
)
from homelander.operations import run_init
from homelander.pkg_search import (
    fetch_nur_index,
    parse_nur_index_data,
    search_nixpkgs,
    search_nur,
    search_packages,
)


def test_parse_nur_index_data():
    raw = [
        {"uri": "/documentation/", "title": "Documentation", "content": "ignore docs"},
        {
            "uri": "/repos/rycee/",
            "title": "rycee",
            "content": (
                "Packages Name Attribute Description "
                "firefox-ublock-origin-1.60.0 nur.repos.rycee.firefox-addons.ublock-origin "
                "An efficient blocker for Firefox "
                "home-manager-2026 nur.repos.rycee.home-manager Manage user environment"
            ),
        },
    ]
    items = parse_nur_index_data(raw)
    assert len(items) == 2
    assert items[0].source == "nur"
    assert items[0].attr == "nur.repos.rycee.firefox-addons.ublock-origin"
    assert items[0].pname == "firefox-ublock-origin"
    assert items[0].version == "1.60.0"
    assert "blocker for Firefox" in items[0].description
    assert items[0].repo == "rycee"


def test_search_nur_from_cache(tmp_path: Path):
    cache = tmp_path / "nur-index.json"
    cache.write_text(
        json.dumps(
            [
                {
                    "uri": "/repos/zjm54321/",
                    "title": "zjm54321",
                    "content": (
                        "Packages Name Attribute Description "
                        "anyrun-qalculate-0.1.0 nur.repos.zjm54321.anyrun-qalculate "
                        "Qalculate plugin for Anyrun launcher "
                        "officecli-1.0.0 nur.repos.zjm54321.officecli Office CLI tool"
                    ),
                }
            ]
        ),
        encoding="utf-8",
    )
    hits = search_nur("qalculate", cache_path=cache)
    assert len(hits) == 1
    assert hits[0].attr == "nur.repos.zjm54321.anyrun-qalculate"


def test_search_nixpkgs_parses_nix_json(fake_host, tmp_path: Path):
    bin_dir: Path = fake_host["bin_dir"]
    nix_shim = bin_dir / "nix"
    nix_shim.write_text(
        """#!/usr/bin/env python3
import json
print(json.dumps({
    "legacyPackages.x86_64-linux.ripgrep": {
        "description": "Fast recursive grep",
        "pname": "ripgrep",
        "version": "16.0.0"
    },
    "legacyPackages.x86_64-linux.ripgrep-all": {
        "description": "Search PDFs and archives",
        "pname": "ripgrep-all",
        "version": "0.10.6"
    }
}))
""",
        encoding="utf-8",
    )
    nix_shim.chmod(nix_shim.stat().st_mode | stat.S_IXUSR)

    hits = search_nixpkgs("ripgrep")
    assert len(hits) == 2
    assert hits[0].attr == "ripgrep"
    assert hits[0].version == "16.0.0"
    assert hits[0].source == "nixpkgs"


def test_install_nur_package_patches_pre_nur_repo_cleanly(fake_host, tmp_path: Path):
    cfg = tmp_path / "legacy-nix-config"
    assert run_init(str(cfg), no_git=True) == 0

    # Simulate a pre-NUR flake/home.nix by removing nur references
    flake_txt = (cfg / "flake.nix").read_text(encoding="utf-8")
    legacy_flake = (
        flake_txt.replace(
            '    nur = {\n      url = "github:nix-community/NUR";\n      inputs.nixpkgs.follows = "nixpkgs";\n    };\n',
            "",
        )
        .replace("      nur,\n", "")
        .replace("        overlays = [ nur.overlays.default ];\n", "")
    )
    (cfg / "flake.nix").write_text(legacy_flake, encoding="utf-8")
    home_nix = cfg / "hosts" / "mockarch" / "home.nix"
    home_nix.write_text(
        home_nix.read_text(encoding="utf-8").replace("    ../../modules/home/nur.nix\n", ""),
        encoding="utf-8",
    )
    (cfg / "modules" / "home" / "nur.nix").unlink()

    attr = "nur.repos.rycee.firefox-addons.ublock-origin"
    ok, msg = install_package_to_module(cfg, attr, "nur.nix", "mockarch")
    assert ok, msg

    assert "nix-community/NUR" in (cfg / "flake.nix").read_text(encoding="utf-8")
    assert "nur.overlays.default" in (cfg / "flake.nix").read_text(encoding="utf-8")
    assert "modules/home/nur.nix" in home_nix.read_text(encoding="utf-8")
    assert attr in list_installed_attrs(cfg)

    for nf in (cfg / "flake.nix", home_nix, cfg / "modules" / "home" / "nur.nix"):
        ok_parse, parse_msg = validate_nix_syntax(nf)
        assert ok_parse, parse_msg

    # Verify removal works cleanly too
    ok_rm, msg_rm = remove_package_from_modules(cfg, attr)
    assert ok_rm, msg_rm
    assert attr not in list_installed_attrs(cfg)
    nur_entries = {e.name: e.enabled for e in read_packages_block(cfg / "modules" / "home" / "nur.nix")}
    assert nur_entries[attr] is False


def test_search_packages_graceful_degradation(fake_host, tmp_path: Path, monkeypatch):
    # Ensure nix binary fails cleanly while NUR cache still returns results
    monkeypatch.setenv("PATH", str(tmp_path / "empty-path"))
    monkeypatch.setattr("homelander.pkg_search._find_nix_bin", lambda: None)
    cache = tmp_path / "nur.json"
    cache.write_text(
        json.dumps(
            [
                {
                    "uri": "/repos/test/",
                    "title": "test",
                    "content": "Packages Name Attribute Description mytool-1.0 nur.repos.test.mytool Useful tool",
                }
            ]
        ),
        encoding="utf-8",
    )
    results, warnings = search_packages("mytool", source="all", nur_cache_path=cache)
    assert len(results) == 1
    assert results[0].attr == "nur.repos.test.mytool"
    assert any("nixpkgs" in w for w in warnings)


def test_search_nur_multi_token_and_ranking(tmp_path: Path):
    cache = tmp_path / "nur.json"
    cache.write_text(
        json.dumps(
            [
                {
                    "uri": "/repos/a/",
                    "title": "a",
                    "content": (
                        "Packages Name Attribute Description "
                        "other-tool-1.0 nur.repos.a.other-tool Mentions firefox addon helper "
                        "firefox-1.0 nur.repos.a.firefox Exact name match for addon"
                    ),
                }
            ]
        ),
        encoding="utf-8",
    )
    hits = search_nur("firefox addon", cache_path=cache)
    assert len(hits) == 2
    assert hits[0].pname == "firefox"


def test_search_nixpkgs_uses_inputs_from_when_flake_exists(fake_host, tmp_path: Path):
    bin_dir: Path = fake_host["bin_dir"]
    args_log = tmp_path / "nix-args.txt"
    nix_shim = bin_dir / "nix"
    nix_shim.write_text(
        f"""#!/usr/bin/env python3
import json, sys
from pathlib import Path
Path({str(args_log)!r}).write_text(" ".join(sys.argv[1:]))
print(json.dumps({{}}))
""",
        encoding="utf-8",
    )
    nix_shim.chmod(nix_shim.stat().st_mode | stat.S_IXUSR)

    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "flake.nix").write_text("{}\n", encoding="utf-8")
    search_nixpkgs("hello", config_dir=cfg)
    recorded = args_log.read_text(encoding="utf-8")
    assert "--inputs-from" in recorded
    assert str(cfg) in recorded


def test_fetch_nur_index_uses_warm_cache_and_refreshes_when_forced(tmp_path: Path, monkeypatch):
    import urllib.request

    cache = tmp_path / "nur-cache.json"
    cache.write_text(
        json.dumps(
            [
                {
                    "uri": "/repos/cached/",
                    "title": "cached",
                    "content": "Packages Name Attribute Description cachedpkg nur.repos.cached.cachedpkg Cached item",
                }
            ]
        ),
        encoding="utf-8",
    )

    calls = {"count": 0}

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(
                [
                    {
                        "uri": "/repos/fresh/",
                        "title": "fresh",
                        "content": "Packages Name Attribute Description freshpkg-2.0 nur.repos.fresh.freshpkg Fresh item",
                    }
                ]
            ).encode("utf-8")

    def fake_urlopen(_req, timeout=15):
        calls["count"] += 1
        return FakeResp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    warm = fetch_nur_index(cache_path=cache, force_refresh=False)
    assert calls["count"] == 0
    assert warm[0].attr == "nur.repos.cached.cachedpkg"

    refreshed = fetch_nur_index(cache_path=cache, force_refresh=True)
    assert calls["count"] == 1
    assert refreshed[0].attr == "nur.repos.fresh.freshpkg"


def test_parse_nur_index_versionless_and_empty_repos():
    raw = [
        {"uri": "/repos/empty/", "title": "empty", "content": "Packages Name Attribute Description "},
        {
            "uri": "/repos/novers/",
            "title": "novers",
            "content": "Packages Name Attribute Description myscript nur.repos.novers.myscript Simple script",
        },
    ]
    items = parse_nur_index_data(raw)
    assert len(items) == 1
    assert items[0].pname == "myscript"
    assert items[0].version == ""
