#!/usr/bin/env python3
"""Produce a compatibility claim and badge from a conformance report.

Implements the claim procedure of moxml/conformance#6. A claim is bound to
the corpus tag + digest, the implementation identity + digest, the claim's
capability/family scope and the conformance report digest.

Levels:
  1  corpus-tested            zero failures; capability skips allowed
  2  family-conformant        every case of each --family passed (no skips)
  3  full-corpus-conformant   every case of every corpus family passed
                              (zero skips; requires --corpus to verify the
                              report covers the whole corpus)

Usage:
    make_claim.py REPORT.json --level 2 --family jcs --corpus . \\
        --out claim.json --badge jcs-badge.svg
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parent))

import conformance_runner as runner  # noqa: E402
import verify_report  # noqa: E402

CLAIM_SCHEMA = "moxml-compatibility-claim/1"
COLORS = {
    1: ("corpus-tested", "yellow", "#dfb317"),
    2: ("family-conformant", "green", "#97ca00"),
    3: ("full-corpus-conformant", "brightgreen", "#4c1"),
}


def badge_svg(label: str, message: str, color_hex: str) -> str:
    label_w = 6 * len(label) + 10
    msg_w = 6 * len(message) + 10
    total = label_w + msg_w
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total}" height="20" '
        f'role="img" aria-label="{escape(label)}: {escape(message)}">\n'
        f"  <title>{escape(label)}: {escape(message)}</title>\n"
        '  <linearGradient id="s" x2="0" y2="100%"><stop offset="0" '
        'stop-color="#bbb" stop-opacity=".1"/><stop offset="1" stop-opacity=".1"/></linearGradient>\n'
        f'  <clipPath id="r"><rect width="{total}" height="20" rx="3" fill="#fff"/></clipPath>\n'
        f'  <g clip-path="url(#r)"><rect width="{label_w}" height="20" fill="#555"/>'
        f'<rect x="{label_w}" width="{msg_w}" height="20" fill="{color_hex}"/>'
        f'<rect width="{total}" height="20" fill="url(#s)"/></g>\n'
        '  <g fill="#fff" text-anchor="middle" font-family="Verdana,Geneva,'
        'DejaVu Sans,sans-serif" font-size="11">\n'
        f'    <text x="{label_w / 2:.1f}" y="14">{escape(label)}</text>\n'
        f'    <text x="{label_w + msg_w / 2:.1f}" y="14">{escape(message)}</text>\n'
        "  </g>\n"
        "</svg>\n"
    )


def build_claim(
    report: dict,
    level: int,
    families: list[str],
    corpus_dir: Path | None,
    implementation_digest: str | None,
    issued: date,
) -> tuple[dict | None, list[str]]:
    errors = verify_report.verify(report, corpus_dir, strict=False, required_caps=[])
    if errors:
        return None, errors
    results = report.get("results", [])
    if not results:
        return None, ["report has no results"]
    implementation = dict(report.get("implementation", {}))
    digest = implementation_digest or implementation.get("digest")
    if not digest:
        return None, [
            "the report's implementation has no digest; declare one from the "
            "adapter or pass --implementation-digest sha256:<hex>"
        ]
    if not digest.startswith("sha256:") or len(digest) != 7 + 64:
        return None, [f"implementation digest {digest!r} is not sha256:<64 hex>"]
    implementation["digest"] = digest
    for field in ("name", "version", "language"):
        if not implementation.get(field):
            return None, [f"implementation metadata lacks {field!r}"]
    implementation = {
        key: implementation[key]
        for key in ("name", "version", "language", "digest")
    }

    summary = report["summary"]
    corpus = report["corpus"]
    tag = corpus["tag"]
    level_name, color_name, color_hex = COLORS[level]
    report_families = sorted({item["family"] for item in results})

    if level == 1:
        claimed_families = report_families
        claim = f"corpus-tested {summary['passed']}/{summary['total']} {tag}"
        label = "corpus-tested"
        message = f"{summary['passed']}/{summary['total']} {tag}"
    elif level == 2:
        if not families:
            return None, ["level 2 requires at least one --family"]
        claimed_families = sorted(set(families))
        missing = [f for f in claimed_families if f not in report_families]
        if missing:
            return None, [f"claimed family not in report: {', '.join(missing)}"]
        not_passed = [
            f"{item['id']} ({item['status']})"
            for item in results
            if item["family"] in claimed_families and item["status"] != "pass"
        ]
        if not_passed:
            return None, [
                "level 2 requires every case of the claimed families to pass; "
                "not passed: " + ", ".join(not_passed)
            ]
        claim = f"canon-conformant {','.join(claimed_families)} {tag}"
        label = f"canon-conformant {','.join(claimed_families)}"
        message = tag
    else:
        if corpus_dir is None:
            return None, ["level 3 requires --corpus to verify full corpus coverage"]
        corpus_model = runner.Corpus(corpus_dir)
        all_families = sorted(f["id"] for f in corpus_model.families)
        if report_families != all_families:
            return None, [
                "level 3 requires the report to cover every corpus family; "
                f"report has {report_families}, corpus has {all_families}"
            ]
        not_passed = [
            f"{item['id']} ({item['status']})"
            for item in results
            if item["status"] != "pass"
        ]
        if not_passed or summary["skipped"]:
            detail = (
                ", ".join(not_passed[:10])
                if not_passed
                else f"{summary['skipped']} skipped"
            )
            return None, [
                "level 3 requires every case to pass with zero skips; "
                f"not passed: {detail}"
            ]
        claimed_families = all_families
        claim = f"canon-conformant corpus {tag}"
        label = "canon-conformant corpus"
        message = tag

    claim_doc = {
        "schema": CLAIM_SCHEMA,
        "claim": claim,
        "level": level,
        "level_name": level_name,
        "corpus": {
            "repo": "moxml/conformance",
            "tag": tag,
            "version": corpus["version"],
            "digest": corpus["digest"],
        },
        "implementation": implementation,
        "capabilities": sorted(report.get("capabilities", [])),
        "families": claimed_families,
        "cases": dict(summary),
        "report_digest": report["report_digest"],
        "report_schema": report["schema"],
        "issued": issued.isoformat(),
        "badge": {
            "label": label,
            "message": message,
            "color": color_name,
            "svg": f"badge-{claim.replace(' ', '-').replace('/', '-')}.svg",
            "shields": {
                "schemaVersion": 1,
                "label": label,
                "message": message,
                "color": color_name,
            },
        },
    }
    return claim_doc, []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("report", help="path to the conformance report JSON")
    parser.add_argument("--level", type=int, choices=(1, 2, 3), required=True)
    parser.add_argument("--family", action="append", default=[],
                        help="claimed family (level 2; repeatable)")
    parser.add_argument("--corpus", help="corpus root (for digest binding and level 3 coverage)")
    parser.add_argument("--implementation-digest",
                        help="sha256:<hex> implementation artifact digest (override/require)")
    parser.add_argument("--out", help="claim JSON output path (default stdout)")
    parser.add_argument("--badge", help="write the badge SVG to this path")
    parser.add_argument("--today", help="override the issued date (YYYY-MM-DD)")
    args = parser.parse_args(argv)
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    issued = date.fromisoformat(args.today) if args.today else date.today()
    claim, errors = build_claim(
        report,
        args.level,
        args.family,
        Path(args.corpus).resolve() if args.corpus else None,
        args.implementation_digest,
        issued,
    )
    if errors:
        for error in errors:
            print(f"FAIL: {error}", file=sys.stderr)
        return 1
    text = json.dumps(claim, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    if args.badge:
        _, _, color_hex = COLORS[args.level]
        Path(args.badge).write_text(
            badge_svg(claim["badge"]["label"], claim["badge"]["message"], color_hex),
            encoding="utf-8",
        )
    print(f"claim: {claim['claim']} (level {claim['level']} {claim['level_name']})",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
