"""Package search across locked nixpkgs and cached NUR (nix-community/NUR)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

NUR_INDEX_URL = "https://nur.nix-community.org/index.json"
NUR_HEADER_PREFIX = "Packages Name Attribute Description "
NUR_ENTRY_RE = re.compile(r"(\S+)\s+(nur\.repos\.[A-Za-z0-9_.-]+)\s+")
NAME_VER_RE = re.compile(r"^(.+?)-(\d[\w.+~-]*)$")


@dataclass
class SearchResult:
    """Single package hit from nixpkgs or NUR."""

    source: str  # "nixpkgs" | "nur"
    attr: str
    pname: str
    version: str
    description: str
    repo: str = ""


def default_nur_cache_path() -> Path:
    """Return ~/.cache/homelander/nur-index.json respecting XDG_CACHE_HOME."""
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".cache"
    return base / "homelander" / "nur-index.json"


def _split_name_version(name_ver: str) -> tuple[str, str]:
    m = NAME_VER_RE.match(name_ver)
    if m:
        return m.group(1), m.group(2)
    return name_ver, ""


def parse_nur_index_data(raw_items: list[dict[str, object]]) -> list[SearchResult]:
    """Parse entries from https://nur.nix-community.org/index.json into SearchResult items."""
    results: list[SearchResult] = []
    for item in raw_items:
        uri = str(item.get("uri", ""))
        if not uri.startswith("/repos/"):
            continue
        repo_name = str(item.get("title", "")).strip()
        content = str(item.get("content", ""))
        if content.startswith(NUR_HEADER_PREFIX):
            content = content[len(NUR_HEADER_PREFIX) :]

        matches = list(NUR_ENTRY_RE.finditer(content))
        for idx, match in enumerate(matches):
            name_ver = match.group(1)
            attr = match.group(2)
            desc_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(content)
            desc = " ".join(content[match.end() : desc_end].split())
            pname, version = _split_name_version(name_ver)
            results.append(
                SearchResult(
                    source="nur",
                    attr=attr,
                    pname=pname,
                    version=version,
                    description=desc,
                    repo=repo_name,
                )
            )
    return results


def fetch_nur_index(
    cache_path: Path | None = None,
    force_refresh: bool = False,
    max_age_sec: int = 21600,
) -> list[SearchResult]:
    """Load NUR package index from local cache or fetch from nur.nix-community.org."""
    target = cache_path or default_nur_cache_path()
    if not force_refresh and target.exists():
        try:
            age = time.time() - target.stat().st_mtime
            if age <= max_age_sec:
                data = json.loads(target.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    return parse_nur_index_data(data)
        except (OSError, ValueError):
            pass

    req = urllib.request.Request(
        NUR_INDEX_URL,
        headers={"User-Agent": "homelander/0.1 (+https://github.com/rustedhaxor-pixel/homelander)"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw_bytes = resp.read()
    data = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(data, list):
        raise ValueError("Unexpected NUR index JSON format")

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_bytes(raw_bytes)
    os.replace(tmp, target)
    return parse_nur_index_data(data)


def _rank_key(item: SearchResult, query_lower: str) -> tuple[int, str]:
    pname_l = item.pname.lower()
    attr_l = item.attr.lower()
    if pname_l == query_lower or attr_l == query_lower:
        score = 0
    elif pname_l.startswith(query_lower) or attr_l.endswith("." + query_lower):
        score = 1
    elif query_lower in pname_l or query_lower in attr_l:
        score = 2
    else:
        score = 3
    return score, attr_l


def search_nur(
    query: str,
    limit: int = 40,
    force_refresh: bool = False,
    cache_path: Path | None = None,
) -> list[SearchResult]:
    """Search NUR packages by name, attribute, repo owner, or description."""
    tokens = [tok.lower() for tok in query.split() if tok.strip()]
    if not tokens:
        return []
    items = fetch_nur_index(cache_path=cache_path, force_refresh=force_refresh)
    matched: list[SearchResult] = []
    for item in items:
        haystack = f"{item.attr} {item.pname} {item.repo} {item.description}".lower()
        if all(tok in haystack for tok in tokens):
            matched.append(item)
    matched.sort(key=lambda it: _rank_key(it, tokens[0]))
    return matched[:limit]


def _find_nix_bin() -> str | None:
    found = shutil.which("nix")
    if found:
        return found
    default_nix = Path("/nix/var/nix/profiles/default/bin/nix")
    return str(default_nix) if default_nix.exists() else None


def search_nixpkgs(
    query: str,
    config_dir: Path | None = None,
    limit: int = 40,
) -> list[SearchResult]:
    """Search nixpkgs using `nix search --json` against the locked flake input."""
    cleaned = query.strip()
    if not cleaned:
        return []
    nix_bin = _find_nix_bin()
    if not nix_bin:
        raise RuntimeError("nix binary not found")

    cfg = config_dir.expanduser().resolve() if config_dir else None
    if cfg and (cfg / "flake.nix").exists():
        cmd = [
            nix_bin,
            "search",
            "--option",
            "flake-registry",
            "",
            "--inputs-from",
            str(cfg),
            "nixpkgs",
            cleaned,
            "--json",
        ]
    else:
        cmd = [
            nix_bin,
            "search",
            "--option",
            "flake-registry",
            "",
            "github:NixOS/nixpkgs/nixos-unstable",
            cleaned,
            "--json",
        ]

    res = subprocess.run(cmd, text=True, capture_output=True, timeout=60, check=False)
    if res.returncode != 0:
        raise RuntimeError((res.stderr or res.stdout).strip() or f"nix search exited {res.returncode}")

    payload = json.loads(res.stdout or "{}")
    if not isinstance(payload, dict):
        return []

    results: list[SearchResult] = []
    for full_key, meta in payload.items():
        if not isinstance(meta, dict):
            continue
        parts = full_key.split(".", 2)
        attr = parts[2] if len(parts) == 3 and parts[0] == "legacyPackages" else full_key
        results.append(
            SearchResult(
                source="nixpkgs",
                attr=attr,
                pname=str(meta.get("pname", attr)),
                version=str(meta.get("version", "")),
                description=str(meta.get("description", "")),
            )
        )

    q_lower = cleaned.lower().split()[0]
    results.sort(key=lambda it: _rank_key(it, q_lower))
    return results[:limit]


def search_packages(
    query: str,
    source: str = "all",
    config_dir: Path | None = None,
    limit: int = 40,
    force_refresh_nur: bool = False,
    nur_cache_path: Path | None = None,
) -> tuple[list[SearchResult], list[str]]:
    """Search nixpkgs, NUR, or both; returns (results, warning_messages)."""
    results: list[SearchResult] = []
    warnings: list[str] = []

    if source in ("all", "nixpkgs"):
        try:
            results.extend(search_nixpkgs(query, config_dir=config_dir, limit=limit))
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"nixpkgs search unavailable: {exc}")

    if source in ("all", "nur"):
        try:
            results.extend(
                search_nur(
                    query,
                    limit=limit,
                    force_refresh=force_refresh_nur,
                    cache_path=nur_cache_path,
                )
            )
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"NUR search unavailable: {exc}")

    q_tokens = [tok.lower() for tok in query.split() if tok.strip()]
    if q_tokens:
        results.sort(key=lambda it: _rank_key(it, q_tokens[0]))
    return results[:limit], warnings
