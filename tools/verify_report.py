#!/usr/bin/env python3
"""Validate a conformance report and evaluate the release-gate contract.

Usage:
    verify_report.py REPORT.json [--corpus CORPUS_DIR] [--strict]
                                 [--require-capability CAP]...

Checks performed:
  * the report matches schema/conformance-report.schema.json (when the
    ``jsonschema`` package is installed);
  * report_digest equals the recomputed digest of the deterministic
    report projection (tools/conformance_runner.py:compute_report_digest);
  * summary counts agree with the per-case result statuses;
  * with --corpus: report.corpus.digest equals the on-disk corpus digest;
  * with --require-capability CAP (repeatable): every case requiring CAP
    passed (no skips for that capability);
  * with --strict: no case may be skipped.

Exit code 0 when the report passes the gate, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import conformance_runner as runner  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]


def verify(report: dict, corpus_dir: Path | None, strict: bool,
           required_caps: list[str]) -> list[str]:
    errors: list[str] = []
    try:
        import jsonschema
    except ImportError:
        jsonschema = None
    if jsonschema is not None:
        schema = json.loads(
            (REPO_ROOT / "schema" / "conformance-report.schema.json").read_text(
                encoding="utf-8"
            )
        )
        validator = jsonschema.Draft202012Validator(schema)
        for error in sorted(validator.iter_errors(report), key=lambda e: list(e.path)):
            path = "/".join(str(part) for part in error.path) or "<root>"
            errors.append(f"schema: {path}: {error.message}")
    else:
        print("warning: jsonschema is not installed; schema validation skipped",
              file=sys.stderr)

    if report.get("report_digest") != runner.compute_report_digest(report):
        errors.append(
            "report_digest does not match the recomputed deterministic projection"
        )

    results = report.get("results", [])
    summary = report.get("summary", {})
    expected_counts = {
        "total": len(results),
        "passed": sum(1 for r in results if r.get("status") == "pass"),
        "failed": sum(1 for r in results if r.get("status") == "fail"),
        "skipped": sum(1 for r in results if r.get("status") == "skip"),
    }
    if summary != expected_counts:
        errors.append(f"summary {summary} disagrees with results {expected_counts}")
    if expected_counts["failed"] > 0:
        errors.append(f"{expected_counts['failed']} case(s) failed")
    if strict and expected_counts["skipped"] > 0:
        errors.append(f"{expected_counts['skipped']} case(s) skipped (--strict)")

    for cap in required_caps:
        for result in results:
            if cap in (result.get("capabilities") or []) and result["status"] != "pass":
                errors.append(
                    f"{result['id']}: required capability {cap} not passed "
                    f"(status {result['status']})"
                )

    if corpus_dir is not None:
        corpus = runner.Corpus(corpus_dir)
        if report.get("corpus", {}).get("digest") != corpus.corpus_digest():
            errors.append(
                "report corpus digest does not match the corpus at "
                f"{corpus_dir}: report {report.get('corpus', {}).get('digest')}, "
                f"corpus {corpus.corpus_digest()}"
            )
        if report.get("corpus", {}).get("version") != corpus.version:
            errors.append(
                f"report corpus version {report.get('corpus', {}).get('version')} "
                f"!= corpus {corpus.version}"
            )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("report", help="path to the conformance report JSON")
    parser.add_argument("--corpus", help="corpus directory to bind the report to")
    parser.add_argument("--strict", action="store_true", help="skips fail the gate")
    parser.add_argument(
        "--require-capability",
        action="append",
        default=[],
        help="require every case declaring this capability to pass (repeatable)",
    )
    args = parser.parse_args(argv)
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    errors = verify(
        report,
        Path(args.corpus).resolve() if args.corpus else None,
        args.strict,
        args.require_capability,
    )
    summary = report.get("summary", {})
    if errors:
        for error in errors:
            print(f"FAIL: {error}", file=sys.stderr)
        return 1
    print(
        f"OK: {summary.get('passed')}/{summary.get('total')} passed, "
        f"{summary.get('failed')} failed, {summary.get('skipped')} skipped; "
        f"corpus {report.get('corpus', {}).get('tag')} "
        f"({report.get('corpus', {}).get('digest')}); "
        f"implementation {report.get('implementation', {}).get('name')} "
        f"{report.get('implementation', {}).get('version')}; "
        f"report {report.get('report_digest')}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
