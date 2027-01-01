#!/usr/bin/env python3
"""Check the consumers' moxml/conformance pin refs against dist/pins.json
(moxml/conformance#2 / #3 per-consumer pin-bump lane).

`dist/pins.json` is generated from `registry/versions.json`; its
`corpus.ref` is the tag (once released) or the pinned fallback commit.
Every consumer fetch script must pin the same `CONFORMANCE_REF`, so a
consumer never fetches the corpus at a different ref from the one the
registry advertises.

Usage:
    check_conformance_pins.py --root DIR   # local checkouts DIR/<repo basename>
    check_conformance_pins.py --github     # raw.githubusercontent main branches
    check_conformance_pins.py --pins dist/pins.json --root DIR

Exit codes: 0 clean, 1 findings, 2 usage/configuration error.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PINS_REL = "dist/pins.json"

# consumer repo -> fetch scripts that must carry the conformance pin
CONSUMERS = {
    "moxml/canon": [
        "scripts/fetch-parity-matrix.sh",
        "scripts/fetch-conformance-views.sh",
        "scripts/fetch-conformance-corpus.sh",
    ],
    "moxml/canon-rs": [
        "scripts/fetch-parity-matrix.sh",
        "scripts/fetch-conformance-views.sh",
        "scripts/fetch-conformance-corpus.sh",
    ],
    "moxml/canon-py": [
        "scripts/fetch-conformance.sh",
        "scripts/fetch-conformance-corpus.sh",
    ],
    "moxml/canon-ts": [
        "scripts/fetch-wasm.sh",
        "scripts/fetch-conformance-corpus.sh",
    ],
}

PIN_RE = re.compile(
    r'^CONFORMANCE_REF="\$\{CONFORMANCE_REF:-([^}"]+)\}"', re.M
)
CORPUS_REF_RE = re.compile(r'^CORPUS_REF="\$\{CORPUS_REF:-([^}"]+)\}"', re.M)


def extract_pin(text: str) -> str | None:
    match = PIN_RE.search(text)
    if match:
        return match.group(1)
    match = CORPUS_REF_RE.search(text)
    return match.group(1) if match else None


class LocalSource:
    def __init__(self, root: Path):
        self.root = root

    def read(self, repo: str, path: str) -> str | None:
        target = self.root / repo.split("/", 1)[1] / path
        if not target.is_file():
            return None
        return target.read_text(encoding="utf-8", errors="replace")


class GitHubSource:
    def read(self, repo: str, path: str) -> str | None:
        url = f"https://raw.githubusercontent.com/{repo}/main/{path}"
        request = urllib.request.Request(
            url, headers={"User-Agent": "moxml-conformance-pin-check"}
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError):
            return None


def check(pins: dict, source) -> tuple[list, list]:
    findings = []
    skipped = []
    expected = pins.get("corpus", {}).get("ref")
    if not expected:
        return ([{"kind": "config", "detail": "dist/pins.json has no corpus.ref"}],
                skipped)
    for repo, files in CONSUMERS.items():
        for path in files:
            text = source.read(repo, path)
            if text is None:
                skipped.append({"kind": "missing", "repo": repo, "path": path})
                continue
            actual = extract_pin(text)
            if actual is None:
                findings.append({
                    "kind": "pin",
                    "repo": repo,
                    "path": path,
                    "detail": "CONFORMANCE_REF pin not found",
                })
            elif actual != expected:
                findings.append({
                    "kind": "pin",
                    "repo": repo,
                    "path": path,
                    "detail": f"CONFORMANCE_REF {actual} != dist/pins.json corpus.ref {expected}",
                })
    return findings, skipped


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    source_group = parser.add_mutually_exclusive_group(required=True)
    source_group.add_argument("--root", help="directory containing consumer checkouts")
    source_group.add_argument("--github", action="store_true",
                              help="check consumer main branches on GitHub")
    parser.add_argument("--pins", default=str(REPO_ROOT / PINS_REL))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    pins_path = Path(args.pins)
    if not pins_path.is_file():
        print(f"pins file not found: {pins_path}", file=sys.stderr)
        return 2
    pins = json.loads(pins_path.read_text(encoding="utf-8"))
    source = GitHubSource() if args.github else LocalSource(Path(args.root))
    findings, skipped = check(pins, source)
    if args.json:
        print(json.dumps({"findings": findings, "skipped": skipped},
                         indent=2, ensure_ascii=False))
    else:
        for finding in findings:
            if finding["kind"] == "config":
                print(f"CONFIG: {finding['detail']}")
            else:
                print(f"PIN: {finding['repo']}: {finding['path']}: {finding['detail']}")
        for item in skipped:
            print(f"SKIPPED: {item}")
    if findings:
        return 1
    print(f"OK: {sum(len(v) for v in CONSUMERS.values())} consumer fetch scripts "
          f"pin corpus ref {pins['corpus']['ref']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
