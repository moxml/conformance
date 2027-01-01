#!/usr/bin/env python3
"""Cross-repo version and dependency-pin skew check (moxml/conformance#3).

Compares every package's source manifests and every enforced dependency
pin against registry/versions.json. The registry is the single source of
truth; a mismatch means either the registry was not updated when a
manifest changed, or a consumer pin has lagged behind the dependency's
current release.

Usage:
    check_skew.py --root DIR      # check local checkouts DIR/<repo basename>
    check_skew.py --github        # fetch manifests from GitHub main branches
    check_skew.py --root DIR --registry path/to/versions.json
    check_skew.py --root DIR --only canon-py --throttle

Exit codes: 0 no findings, 1 findings, 2 usage/configuration error.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_REL = "registry/versions.json"


# ---------------------------------------------------------------------------
# Version arithmetic
# ---------------------------------------------------------------------------


def parse_version(text: str) -> tuple:
    cleaned = text.strip().lstrip("v")
    parts = []
    for piece in re.split(r"[.+-]", cleaned):
        if piece.isdigit():
            parts.append(int(piece))
        else:
            break
    return tuple(parts)


def pad(a: tuple, b: tuple) -> tuple[tuple, tuple]:
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)), b + (0,) * (width - len(b))


def versions_equal(a: str, b: str) -> bool:
    pa, pb = pad(parse_version(a), parse_version(b))
    return pa == pb


def satisfies_cargo(declared: str, current: str) -> bool:
    """Cargo caret semantics (the default for `foo = "1.2.3"`)."""
    declared = declared.strip()
    current = current.strip()
    if declared.startswith("="):
        return versions_equal(declared[1:], current)
    if declared.startswith(">="):
        base, cur_p = pad(parse_version(declared[2:]), parse_version(current))
        return cur_p >= base
    base = parse_version(declared)
    cur = parse_version(current)
    if not base:
        return True
    lower, cur_p = pad(base, cur)
    if cur_p < lower:
        return False
    if base[0] > 0:
        upper = (base[0] + 1, 0, 0)
    elif len(base) > 1 and base[1] > 0:
        upper = (0, base[1] + 1, 0)
    else:
        patch = base[2] if len(base) > 2 else 0
        upper = (0, 0, patch + 1)
    upper_p, cur_u = pad(upper, cur)
    return cur_u < upper_p


def satisfies_ruby(declared: str | None, current: str) -> bool:
    """Ruby pessimistic `~>` semantics; None/empty means unconstrained."""
    if declared is None:
        return True
    declared = declared.strip()
    if not declared:
        return True
    if "~>" in declared:
        base_text = declared.split("~>", 1)[1].strip()
        base = parse_version(base_text)
        if not base:
            return True
        cur = parse_version(current)
        lower, cur_p = pad(base, cur)
        if cur_p < lower:
            return False
        if len(base) <= 1:
            upper = (base[0] + 1, 0)
        else:
            prefix = list(base[:-1])
            prefix[-1] += 1
            upper = tuple(prefix)
        upper_p, cur_u = pad(upper, cur)
        return cur_u < upper_p
    return versions_equal(declared, current)


# ---------------------------------------------------------------------------
# Manifest extraction
# ---------------------------------------------------------------------------


def extract_version(text: str, field: str) -> str | None:
    if field == "cargo-package-version":
        in_package = False
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("["):
                in_package = stripped == "[package]"
                continue
            if in_package:
                match = re.match(r'^version\s*=\s*"([^"]+)"', stripped)
                if match:
                    return match.group(1)
        return None
    if field == "package-json-version":
        try:
            return json.loads(text).get("version")
        except json.JSONDecodeError:
            return None
    if field == "pyproject-version":
        in_project = False
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("["):
                in_project = stripped == "[project]"
                continue
            if in_project:
                match = re.match(r'^version\s*=\s*"([^"]+)"', stripped)
                if match:
                    return match.group(1)
        return None
    if field == "ruby-version-constant":
        match = re.search(r'VERSION\s*=\s*"([^"]+)"', text)
        return match.group(1) if match else None
    if field == "cmake-project-version":
        match = re.search(r"project\s*\([^)]*?\bVERSION\s+([0-9][0-9.]*)", text, re.S)
        return match.group(1) if match else None
    return None


def extract_pin(text: str, kind: str, package_name: str) -> str | None:
    if kind == "cargo-dependency":
        pattern = (
            r"^\s*"
            + re.escape(package_name)
            + r'\s*=\s*(?:"([^"]+)"|\{[^}]*?version\s*=\s*"([^"]+)")'
        )
        match = re.search(pattern, text, re.M)
        if not match:
            return None
        return match.group(1) or match.group(2)
    if kind == "gemspec-dependency":
        pattern = r'add_dependency\s+"' + re.escape(package_name) + r'"(?:\s*,\s*"([^"]+)")?'
        match = re.search(pattern, text)
        if not match:
            if re.search(r'add_dependency\s+"' + re.escape(package_name) + r'"', text):
                return ""
            return None
        return match.group(1) or ""
    if kind == "wasm-release":
        match = re.search(
            r'CANON_RS_RELEASE="\$\{CANON_RS_RELEASE:-([^}"]+)\}"', text
        )
        if match:
            return match.group(1)
        match = re.search(r'^CANON_RS_RELEASE=([^\s"]+)', text, re.M)
        return match.group(1) if match else None
    return None


def extract_lock_version(text: str, package_name: str) -> str | None:
    pattern = (
        r'\[\[package\]\]\s*\nname = "'
        + re.escape(package_name)
        + r'"\s*\nversion = "([^"]+)"'
    )
    match = re.search(pattern, text)
    return match.group(1) if match else None


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


class LocalSource:
    def __init__(self, root: Path):
        self.root = root

    def read(self, repo: str, path: str) -> str | None:
        target = self.root / repo.split("/", 1)[1] / path
        if not target.is_file():
            return None
        return target.read_text(encoding="utf-8", errors="replace")


class GithubSource:
    def __init__(self, throttle: float = 0.0):
        self.cache: dict[tuple[str, str], str | None] = {}
        self.throttle = throttle

    def read(self, repo: str, path: str) -> str | None:
        key = (repo, path)
        if key in self.cache:
            return self.cache[key]
        if self.throttle:
            time.sleep(self.throttle)
        url = f"https://raw.githubusercontent.com/{repo}/main/{path}"
        request = urllib.request.Request(
            url, headers={"User-Agent": "moxml-conformance-skew-check"}
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                text = response.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError):
            text = None
        self.cache[key] = text
        return text


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------


def check(versions: dict, source, only: set[str] | None = None) -> tuple[list, list]:
    """Return (findings, skipped). Each finding is a dict."""
    findings: list[dict] = []
    skipped: list[dict] = []
    packages = {pkg["id"]: pkg for pkg in versions["packages"]}

    def selected(key: str) -> bool:
        return only is None or key in only

    for pkg in versions["packages"]:
        pid = pkg["id"]
        if not selected(pid) and not selected(pkg["repo"]):
            continue
        if pkg["version"] is None:
            continue
        if not pkg.get("manifests"):
            continue
        for probe in pkg["manifests"]:
            text = source.read(pkg["repo"], probe["path"])
            if text is None:
                skipped.append(
                    {
                        "kind": "missing",
                        "id": pid,
                        "repo": pkg["repo"],
                        "detail": f"{probe['path']} not found",
                    }
                )
                continue
            actual = extract_version(text, probe["field"])
            if actual is None:
                findings.append(
                    {
                        "kind": "version",
                        "id": pid,
                        "repo": pkg["repo"],
                        "detail": f"{probe['path']}: cannot extract {probe['field']}",
                    }
                )
            elif not versions_equal(actual, pkg["version"]):
                findings.append(
                    {
                        "kind": "version",
                        "id": pid,
                        "repo": pkg["repo"],
                        "detail": f"{probe['path']}: manifest {actual} != registry {pkg['version']}",
                    }
                )

    for pin in versions["pins"]:
        if not selected(pin["id"]) and not selected(pin["consumer"]):
            continue
        consumer = packages[pin["consumer"]]
        dependency = packages[pin["dependency"]]
        current = dependency["version"]
        name = dependency["package"]["name"]
        text = source.read(consumer["repo"], pin["file"])
        if text is None:
            skipped.append(
                {
                    "kind": "missing",
                    "id": pin["id"],
                    "repo": consumer["repo"],
                    "detail": f"{pin['file']} not found",
                }
            )
            continue
        declared = extract_pin(text, pin["kind"], name)
        if declared is None:
            findings.append(
                {
                    "kind": "pin",
                    "id": pin["id"],
                    "repo": consumer["repo"],
                    "detail": f"{pin['file']}: dependency {name!r} not found",
                }
            )
            continue
        if pin["policy"] == "exact-current":
            if pin["kind"] == "wasm-release":
                declared_version = declared.lstrip("v")
                ok = versions_equal(declared_version, current)
                relation = f"{declared} != v{current}"
            else:
                ok = versions_equal(declared, current)
                relation = f"{declared} != {current}"
            if not ok:
                findings.append(
                    {
                        "kind": "pin",
                        "id": pin["id"],
                        "repo": consumer["repo"],
                        "detail": f"stale pin in {pin['file']}: {name} {relation} (current {current})",
                    }
                )
            if pin.get("lockfile"):
                lock_text = source.read(consumer["repo"], pin["lockfile"])
                if lock_text is None:
                    skipped.append(
                        {
                            "kind": "missing",
                            "id": pin["id"],
                            "repo": consumer["repo"],
                            "detail": f"{pin['lockfile']} not found",
                        }
                    )
                else:
                    resolved = extract_lock_version(lock_text, name)
                    if resolved is None:
                        skipped.append(
                            {
                                "kind": "missing",
                                "id": pin["id"],
                                "repo": consumer["repo"],
                                "detail": f"{pin['lockfile']}: {name} not resolved",
                            }
                        )
                    elif not versions_equal(resolved, current):
                        findings.append(
                            {
                                "kind": "pin",
                                "id": pin["id"],
                                "repo": consumer["repo"],
                                "detail": f"stale lock in {pin['lockfile']}: {name} {resolved} != current {current}",
                            }
                        )
        elif pin["policy"] == "range-satisfied-by-current":
            if pin["kind"] == "cargo-dependency":
                ok = satisfies_cargo(declared, current)
            elif pin["kind"] == "gemspec-dependency":
                ok = satisfies_ruby(declared, current)
            else:
                ok = versions_equal(declared, current)
            if not ok:
                findings.append(
                    {
                        "kind": "pin",
                        "id": pin["id"],
                        "repo": consumer["repo"],
                        "detail": (
                            f"constraint {declared!r} in {pin['file']} does not "
                            f"accept current {name} {current}"
                        ),
                    }
                )
        else:
            findings.append(
                {
                    "kind": "config",
                    "id": pin["id"],
                    "detail": f"unknown pin policy {pin['policy']!r}",
                }
            )
    return findings, skipped


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--registry", default=str(REPO_ROOT / VERSIONS_REL),
                        help="path to registry/versions.json")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--root", help="directory containing the checked-out repositories")
    mode.add_argument("--github", action="store_true",
                      help="fetch manifests from GitHub main branches")
    parser.add_argument("--only", action="append", default=[],
                        help="restrict to a package/pin id or repo (repeatable)")
    parser.add_argument("--json", action="store_true", help="JSON output")
    parser.add_argument("--strict-missing", action="store_true",
                        help="treat missing repository manifests as findings")
    parser.add_argument("--throttle", type=float, default=0.0,
                        help="seconds to sleep between GitHub fetches")
    args = parser.parse_args(argv)
    registry_path = Path(args.registry)
    if not registry_path.is_file():
        print(f"error: registry not found: {registry_path}", file=sys.stderr)
        return 2
    versions = json.loads(registry_path.read_text(encoding="utf-8"))
    source = LocalSource(Path(args.root).resolve()) if args.root else GithubSource(args.throttle)
    only = set(args.only) if args.only else None
    findings, skipped = check(versions, source, only)
    if args.strict_missing:
        findings += [item for item in skipped if item["kind"] == "missing"]
        skipped = [item for item in skipped if item["kind"] != "missing"]
    output = {
        "registry": str(registry_path),
        "updated": versions.get("updated"),
        "findings": findings,
        "skipped": skipped,
    }
    if args.json:
        print(json.dumps(output, indent=2, ensure_ascii=False))
    else:
        for finding in findings:
            print(f"SKEW: {finding['id']} [{finding['kind']}]: {finding['detail']}")
        if skipped:
            print(f"skipped {len(skipped)} probe(s) whose file was not found", file=sys.stderr)
        print(
            f"{len(findings)} finding(s), {len(skipped)} skipped; "
            f"registry updated {versions.get('updated')}"
        )
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
