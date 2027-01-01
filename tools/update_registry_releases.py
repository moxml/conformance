#!/usr/bin/env python3
"""Refresh or verify the published-release state in registry/versions.json.

Queries the public package registries (rubygems.org, crates.io, npm,
PyPI) for every package whose registry is not ``source`` and compares the
latest published version with the registry's ``released_version`` and
``released_status``.

Usage:
    update_registry_releases.py --check     # exit 1 when the registry is stale
    update_registry_releases.py --write     # update released_version/status
    update_registry_releases.py --write --registry path/to/versions.json

Release flow (documented in docs/registry.md): after a release publishes,
this script refreshes the released state and the resulting registry change
lands as a pull request; release workflows may dispatch it or run it
before opening the registry PR. --check runs in the scheduled skew
workflow so a publish that never updates the registry surfaces as a red
run.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_REL = "registry/versions.json"
USER_AGENT = "moxml-conformance-registry-updater"


def fetch_latest(registry: str, name: str, timeout: float = 15.0) -> str | None:
    if registry == "rubygems":
        url = f"https://rubygems.org/api/v1/gems/{urllib.parse.quote(name)}.json"
        key = ("version",)
    elif registry == "crates.io":
        url = f"https://crates.io/api/v1/crates/{urllib.parse.quote(name)}"
        key = ("crate", "max_version")
    elif registry == "npm":
        url = f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='')}/latest"
        key = ("version",)
    elif registry == "pypi":
        url = f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json"
        key = ("info", "version")
    else:
        return None
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception:
        return None
    for part in key:
        if not isinstance(data, dict) or part not in data:
            return None
        data = data[part]
    return str(data) if data is not None else None


def version_tuple(version: str) -> tuple:
    parts = []
    for piece in version.split("."):
        if piece.isdigit():
            parts.append(int(piece))
        else:
            break
    return tuple(parts)


def pad(a: tuple, b: tuple) -> tuple[tuple, tuple]:
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)), b + (0,) * (width - len(b))


def relation(source: str | None, released: str | None) -> str:
    if source is None or released is None:
        return "unreleased"
    a, b = pad(version_tuple(source), version_tuple(released))
    if a == b:
        return "current"
    return "behind" if b < a else "ahead"


def reconcile(versions: dict, lookup) -> tuple[list, dict]:
    """Return (findings, updated_copy). ``lookup(registry, name)`` returns
    the latest published version or None."""
    updated = json.loads(json.dumps(versions))
    findings = []
    for pkg in updated["packages"]:
        registry = pkg["package"]["registry"]
        if registry == "source" or pkg["kind"] == "engine":
            continue
        latest = lookup(registry, pkg["package"]["name"])
        expected_version = latest
        expected_status = (
            relation(pkg["version"], latest) if latest is not None else "unreleased"
        )
        if pkg["version"] is None:
            expected_status = "unreleased"
        if (
            pkg["released_version"] != expected_version
            or pkg["released_status"] != expected_status
        ):
            findings.append(
                {
                    "id": pkg["id"],
                    "registry": registry,
                    "name": pkg["package"]["name"],
                    "registry_says": f"{pkg['released_version']} ({pkg['released_status']})",
                    "published": f"{expected_version} ({expected_status})",
                }
            )
        pkg["released_version"] = expected_version
        pkg["released_status"] = expected_status
    return findings, updated


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--registry", default=str(REPO_ROOT / VERSIONS_REL))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true",
                      help="exit 1 when any released_version/released_status is stale")
    mode.add_argument("--write", action="store_true",
                      help="rewrite the registry with the published state")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    path = Path(args.registry)
    versions = json.loads(path.read_text(encoding="utf-8"))
    findings, updated = reconcile(versions, fetch_latest)
    if args.json:
        print(json.dumps(findings, indent=2, ensure_ascii=False))
    else:
        for finding in findings:
            print(
                f"STALE: {finding['id']} ({finding['registry']}:{finding['name']}): "
                f"registry {finding['registry_says']} != published {finding['published']}"
            )
        print(f"{len(findings)} stale release state(s)")
    if args.write and findings:
        path.write_text(
            json.dumps(updated, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        if not args.json:
            print(f"updated {path}")
    if args.check and findings:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
