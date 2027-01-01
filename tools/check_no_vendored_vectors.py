#!/usr/bin/env python3
"""Audit consumer repositories for vendored copies of migrated corpus
vectors (moxml/conformance#2).

Reads tools/vendored_vectors.json: for each consumer repository, the
corpus-vector paths that were (or still are) vendored locally. Once a
consumer's adoption PR lands, its rule is flipped to ``wired: true`` and a
reappearing tracked copy fails this check.

Usage:
    check_no_vendored_vectors.py --root DIR            # local checkouts DIR/<repo>
    check_no_vendored_vectors.py --github              # GitHub main trees
    check_no_vendored_vectors.py --root DIR --repo moxml/canon-rs
    check_no_vendored_vectors.py --root DIR --enforce  # consumer CI mode: any copy fails

Modes:
    audit (default)  list remaining vendored copies; fail when a rule marked
                     wired: true is matched
    --enforce        fail on any matched rule (the per-consumer CI check)

Exit codes: 0 clean (or only unwired audit findings), 1 findings, 2 error.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RULES = REPO_ROOT / "tools" / "vendored_vectors.json"


def local_paths(repo_dir: Path) -> list[str]:
    return sorted(
        path.relative_to(repo_dir).as_posix()
        for path in repo_dir.rglob("*")
        if path.is_file()
    )


def github_paths(repo: str) -> list[str] | None:
    url = f"https://api.github.com/repos/{repo}/git/trees/main?recursive=1"
    request = urllib.request.Request(
        url, headers={"User-Agent": "moxml-conformance-vendored-guard"}
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception:
        return None
    return sorted(item["path"] for item in data.get("tree", []) if item.get("type") == "blob")


def matches(paths: list[str], rule_path: str) -> list[str]:
    prefix = rule_path.rstrip("/") + "/"
    return [p for p in paths if p == rule_path or p.startswith(prefix)]


def audit(rules: dict, source, only_repo: str | None = None,
          enforce: bool = False) -> tuple[list, list, list]:
    findings = []
    missing = []
    clean = []
    for repo, repo_rules in rules.get("repos", {}).items():
        if only_repo and repo != only_repo:
            continue
        paths = source(repo)
        if paths is None:
            missing.append({"repo": repo, "reason": "repository tree unavailable"})
            continue
        repo_findings = []
        for rule in repo_rules:
            matched = matches(paths, rule["path"])
            if not matched:
                continue
            repo_findings.append(
                {
                    "repo": repo,
                    "path": rule["path"],
                    "family": rule.get("family", ""),
                    "wired": bool(rule.get("wired", False)),
                    "note": rule.get("note", ""),
                    "tracked_count": len(matched),
                    "sample": matched[:5],
                }
            )
        if repo_findings:
            findings.extend(repo_findings)
        else:
            clean.append(repo)
    failing = findings if enforce else [f for f in findings if f["wired"]]
    return findings, failing, missing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rules", default=str(DEFAULT_RULES))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--root", help="directory containing the consumer checkouts")
    mode.add_argument("--github", action="store_true",
                      help="inspect GitHub main trees (public API)")
    parser.add_argument("--repo", help="restrict to one repository (owner/name)")
    parser.add_argument("--enforce", action="store_true",
                        help="consumer CI mode: any matched vendored copy fails")
    parser.add_argument("--json", action="store_true", help="JSON output")
    args = parser.parse_args(argv)
    rules_path = Path(args.rules)
    if not rules_path.is_file():
        print(f"error: rules file not found: {rules_path}", file=sys.stderr)
        return 2
    rules = json.loads(rules_path.read_text(encoding="utf-8"))
    if args.root:
        root = Path(args.root).resolve()
        if args.repo:
            # --root points at the repository checkout itself
            repo_dir = root
            source = lambda repo: local_paths(repo_dir) if repo == args.repo else None
        else:
            def source(repo):
                repo_dir = root / repo.split("/", 1)[1]
                return local_paths(repo_dir) if repo_dir.is_dir() else None
    else:
        source = github_paths
    findings, failing, missing = audit(rules, source, args.repo, args.enforce)
    output = {
        "rules": str(rules_path),
        "mode": "enforce" if args.enforce else "audit",
        "vendored": findings,
        "failing": failing,
        "unavailable": missing,
    }
    if args.json:
        print(json.dumps(output, indent=2, ensure_ascii=False))
    else:
        for finding in findings:
            state = "WIRED" if finding["wired"] else "pending"
            print(
                f"VENDORED [{state}] {finding['repo']}: {finding['path']} "
                f"({finding['family']}, {finding['tracked_count']} tracked file(s)) — {finding['note']}"
            )
        for item in missing:
            print(f"skipped {item['repo']}: {item['reason']}", file=sys.stderr)
        print(
            f"{len(findings)} vendored rule match(es), {len(failing)} failing "
            f"({len(missing)} repo(s) unavailable)"
        )
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
