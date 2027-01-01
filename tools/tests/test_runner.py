#!/usr/bin/env python3
"""Unit tests for the conformance runner, adapter protocol and report digest.

Run from the repository root:
    PYTHONPATH=tools python3 -m unittest discover -s tools/tests -v
"""
import base64
import hashlib
import json
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools"))

import conformance_runner as runner  # noqa: E402

FAKE_ADAPTER = Path(__file__).resolve().parent / "fixtures" / "fake_adapter.py"
RUNNER_CLI = REPO_ROOT / "tools" / "conformance_runner.py"

try:
    import jsonschema  # noqa: F401

    HAVE_JSONSCHEMA = True
except ImportError:
    HAVE_JSONSCHEMA = False


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class MiniCorpus:
    """Builds a throwaway corpus exercising the runner's code paths."""

    def __init__(self, root: Path):
        self.root = root
        (root / "manifests").mkdir(parents=True, exist_ok=True)
        schema_src = REPO_ROOT / "schema"
        schema_dst = root / "schema"
        if not schema_dst.exists():
            schema_dst.symlink_to(schema_src, target_is_directory=True)
        self.cases = []

    def add(self, name, *, operation="canonicalize", input_bytes=b"hello",
            expected_bytes=b"hello", error=None, compare=None,
            capabilities=("format/text", "operation/canonicalize"),
            hazard=False, limits=None, options=None):
        case = f"demo/{name}"
        vdir = self.root / "vectors" / "demo" / name
        vdir.mkdir(parents=True, exist_ok=True)
        (vdir / "input.txt").write_bytes(input_bytes)
        inputs = {
            "input": {
                "path": f"vectors/demo/{name}/input.txt",
                "sha256": sha(input_bytes),
                "bytes": len(input_bytes),
                "media_type": "text/plain",
            }
        }
        if error is not None:
            expected = {"error": error}
        else:
            (vdir / "expected.txt").write_bytes(expected_bytes)
            expected = {
                "output": {
                    "path": f"vectors/demo/{name}/expected.txt",
                    "sha256": sha(expected_bytes),
                    "bytes": len(expected_bytes),
                    "media_type": "text/plain",
                }
            }
        entry = {
            "id": case,
            "operation": operation,
            "spec": "test specification §1",
            "inputs": inputs,
            "expected": expected,
            "capabilities": list(capabilities),
            "hazard": hazard,
            "provenance": {"source": "unit test fixture"},
        }
        if compare:
            entry["compare"] = compare
        if limits:
            entry["limits"] = limits
        if options:
            entry["options"] = options
        self.cases.append(entry)
        return case

    def write(self):
        manifest = {
            "schema": "moxml-conformance-manifest/1",
            "family": "demo",
            "corpus_version": "0.0.1",
            "title": "runner self-test fixtures",
            "spec": "test specification §1",
            "provenance": {"source": "unit test fixture"},
            "license": "BSD-2-Clause",
            "cases": self.cases,
        }
        (self.root / "manifests" / "demo.json").write_text(
            json.dumps(manifest, indent=2) + "\n"
        )
        ops = sorted({case["operation"] for case in self.cases})
        index = {
            "schema": "moxml-conformance-corpus/1",
            "version": "0.0.1",
            "title": "runner self-test corpus",
            "families": [
                {
                    "id": "demo",
                    "title": "runner self-test fixtures",
                    "manifest": "manifests/demo.json",
                    "case_count": len(self.cases),
                    "hazard_count": sum(1 for c in self.cases if c["hazard"]),
                    "operations": ops,
                }
            ],
        }
        (self.root / "corpus.json").write_text(json.dumps(index, indent=2) + "\n")


def run_cli(*args, timeout=60):
    return subprocess.run(
        [sys.executable, str(RUNNER_CLI), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


class ReferenceCorpusTest(unittest.TestCase):
    def test_reference_corpus_validates(self):
        errors = runner.validate_corpus(REPO_ROOT, require_schema=HAVE_JSONSCHEMA)
        self.assertEqual(errors, [])

    def test_corpus_digest_is_stable_and_prefixed(self):
        corpus = runner.Corpus(REPO_ROOT)
        first = corpus.corpus_digest()
        second = runner.Corpus(REPO_ROOT).corpus_digest()
        self.assertEqual(first, second)
        self.assertRegex(first, r"^sha256:[0-9a-f]{64}$")


class ValidationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.corpus = MiniCorpus(self.root)
        self.corpus.add("pass")
        self.corpus.write()

    def tearDown(self):
        self.tmp.cleanup()

    def test_valid_mini_corpus(self):
        self.assertEqual(
            runner.validate_corpus(self.root, require_schema=HAVE_JSONSCHEMA), []
        )

    def test_bad_sha_is_reported(self):
        path = self.root / "vectors/demo/pass/input.txt"
        path.write_bytes(b"tampered")
        errors = runner.validate_corpus(self.root)
        self.assertTrue(any("sha256" in error for error in errors), errors)

    def test_missing_expected_file_is_reported(self):
        (self.root / "vectors/demo/pass/expected.txt").unlink()
        errors = runner.validate_corpus(self.root)
        self.assertTrue(any("missing" in error for error in errors), errors)

    def test_orphan_vector_file_is_reported(self):
        (self.root / "vectors/demo/pass/orphan.txt").write_bytes(b"x")
        errors = runner.validate_corpus(self.root)
        self.assertTrue(any("not referenced" in error for error in errors), errors)

    def test_duplicate_case_id_is_reported(self):
        self.corpus.add("pass", input_bytes=b"again", expected_bytes=b"again")
        self.corpus.write()
        errors = runner.validate_corpus(self.root)
        self.assertTrue(any("duplicate case id" in error for error in errors), errors)

    @unittest.skipUnless(HAVE_JSONSCHEMA, "jsonschema is not installed")
    def test_schema_violation_is_reported(self):
        manifest_path = self.root / "manifests/demo.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["cases"][0]["operation"] = "not-an-operation"
        manifest_path.write_text(json.dumps(manifest))
        errors = runner.validate_corpus(self.root, require_schema=True)
        self.assertTrue(errors)
        self.assertTrue(any("manifests/demo.json" in error for error in errors))


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.adapter = f"{sys.executable} {shlex.quote(str(FAKE_ADAPTER))}"

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, corpus, *extra):
        report_path = self.root / "report.json"
        proc = run_cli(
            "--corpus", str(corpus), "run", "--adapter", self.adapter,
            "--out", str(report_path), *extra,
        )
        report = json.loads(report_path.read_text()) if report_path.is_file() else None
        return proc, report

    def test_pass_skip_and_comparisons(self):
        corpus = MiniCorpus(self.root / "corpus")
        corpus.add("pass")
        corpus.add(
            "error-pass",
            error={"kind": "refusal", "code": "duplicate_key"},
        )
        corpus.add(
            "limit-pass",
            error={
                "kind": "limit",
                "code": "CANON_MAX_DEPTH",
                "limit_type": "document_depth",
            },
        )
        corpus.add("json-compare", expected_bytes=b'{"a": [1, 2], "b": 2}',
                   compare="json")
        corpus.add("digest-compare", input_bytes=b"abcdef", expected_bytes=b"abcdef",
                   compare="digest", operation="digest")
        corpus.add(
            "skip",
            input_bytes=b"abc",
            capabilities=("format/cbor", "operation/canonicalize"),
        )
        corpus.write()
        proc, report = self._run(corpus.root)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        statuses = {item["id"].split("/")[1]: item["status"] for item in report["results"]}
        self.assertEqual(
            statuses,
            {
                "pass": "pass",
                "error-pass": "pass",
                "limit-pass": "pass",
                "json-compare": "pass",
                "digest-compare": "pass",
                "skip": "skip",
            },
        )
        skip = next(r for r in report["results"] if r["id"] == "demo/skip")
        self.assertIn("missing capability: format/cbor", skip["reason"])
        self.assertEqual(
            report["summary"],
            {"total": 6, "passed": 5, "failed": 0, "skipped": 1},
        )
        self.assertEqual(report["implementation"]["name"], "fake-self-test")
        self.assertEqual(report["corpus"]["tag"], "v0.0.1")
        self.assertEqual(report["report_digest"], runner.compute_report_digest(report))
        if HAVE_JSONSCHEMA:
            schema = json.loads(
                (REPO_ROOT / "schema/conformance-report.schema.json").read_text()
            )
            jsonschema.validate(report, schema)

    def test_failures_timeout_crash_and_restart(self):
        corpus = MiniCorpus(self.root / "corpus")
        corpus.add("pass")
        corpus.add("fail", expected_bytes=b"expected")
        corpus.add(
            "error-fail", input_bytes=b"x",
            error={"kind": "refusal", "code": "duplicate_key"},
        )
        corpus.add("unsupported")
        corpus.add("timeout", input_bytes=b"x", expected_bytes=b"x",
                   hazard=True, limits={"max_seconds": 0.3})
        corpus.add("crash", input_bytes=b"x", expected_bytes=b"x")
        corpus.add("after-restart")
        corpus.write()
        proc, report = self._run(corpus.root)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        by_name = {r["id"].split("/")[1]: r for r in report["results"]}
        self.assertEqual(by_name["pass"]["status"], "pass")
        self.assertEqual(by_name["fail"]["status"], "fail")
        self.assertIn("output mismatch", by_name["fail"]["reason"])
        self.assertEqual(by_name["error-fail"]["status"], "fail")
        self.assertIn("error code mismatch", by_name["error-fail"]["reason"])
        self.assertEqual(by_name["unsupported"]["status"], "fail")
        self.assertIn("unsupported", by_name["unsupported"]["reason"])
        self.assertEqual(by_name["timeout"]["status"], "fail")
        self.assertIn("timeout after 0.3s", by_name["timeout"]["reason"])
        self.assertEqual(by_name["crash"]["status"], "fail")
        self.assertIn("adapter exited", by_name["crash"]["reason"])
        # the runner restarted the adapter after the crash and continued
        self.assertEqual(by_name["after-restart"]["status"], "pass")
        self.assertEqual(report["summary"], {"total": 7, "passed": 2, "failed": 5, "skipped": 0})

    def test_fail_on_skip_treats_skips_as_failure(self):
        corpus = MiniCorpus(self.root / "corpus")
        corpus.add("skip", capabilities=("format/cbor", "operation/canonicalize"))
        corpus.write()
        proc, report = self._run(corpus.root)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc, report = self._run(corpus.root, "--fail-on-skip")
        self.assertEqual(proc.returncode, 1, proc.stderr)

    def test_hazard_exclusion_and_selection(self):
        corpus = MiniCorpus(self.root / "corpus")
        corpus.add("pass")
        corpus.add("hazard", hazard=True, limits={"max_seconds": 5},
                   input_bytes=b"x", expected_bytes=b"x")
        corpus.write()
        proc, report = self._run(corpus.root, "--hazards", "exclude")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(report["summary"]["total"], 1)
        proc, report = self._run(corpus.root, "--hazards", "only")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(report["summary"]["total"], 1)
        self.assertEqual(report["results"][0]["id"], "demo/hazard")

    def test_report_digest_is_stable_across_runs_and_binds_status(self):
        corpus = MiniCorpus(self.root / "corpus")
        corpus.add("pass")
        corpus.write()
        _, first = self._run(corpus.root)
        _, second = self._run(corpus.root)
        self.assertEqual(first["report_digest"], second["report_digest"])
        mutated = json.loads(json.dumps(first))
        mutated["results"][0]["status"] = "fail"
        self.assertNotEqual(
            runner.compute_report_digest(mutated), first["report_digest"]
        )

    def test_invalid_corpus_exits_2(self):
        corpus = MiniCorpus(self.root / "corpus")
        corpus.add("pass")
        corpus.write()
        (self.root / "corpus/vectors/demo/pass/expected.txt").write_bytes(b"tampered")
        proc, report = self._run(corpus.root)
        self.assertEqual(proc.returncode, 2)
        self.assertIsNone(report)

    def test_list_is_filterable(self):
        corpus = MiniCorpus(self.root / "corpus")
        corpus.add("pass")
        corpus.add("digest", operation="digest", capabilities=("operation/digest",))
        corpus.write()
        proc = run_cli("--corpus", str(corpus.root), "list", "--operation", "digest", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rows = json.loads(proc.stdout)
        self.assertEqual([row["id"] for row in rows], ["demo/digest"])


if __name__ == "__main__":
    unittest.main()
