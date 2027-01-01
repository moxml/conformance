#!/usr/bin/env python3
"""Unit tests for the standards-horizon registry generator (moxml/conformance#4).

Run from the repository root:
    PYTHONPATH=tools python3 -m unittest discover -s tools/tests -v
"""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools"))
sys.path.insert(0, str(REPO_ROOT / "tools" / "tests"))

import conformance_runner as runner  # noqa: E402
import generate_horizon_coverage as horizon  # noqa: E402

try:
    import jsonschema  # noqa: F401

    HAVE_JSONSCHEMA = True
except ImportError:
    HAVE_JSONSCHEMA = False


def quiet(func, *args, **kwargs):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = func(*args, **kwargs)
    return code, out.getvalue(), err.getvalue()


class HorizonRegistryTest(unittest.TestCase):
    def setUp(self):
        self.registry_path = REPO_ROOT / "registry" / "standards-horizon.json"
        self.registry = json.loads(self.registry_path.read_text(encoding="utf-8"))
        self.corpus = runner.Corpus(REPO_ROOT)

    def test_registry_validates_and_check_is_clean(self):
        code, out, err = quiet(
            horizon.main,
            ["--check", "--today", "2027-01-01"]
            + (["--require-schema"] if HAVE_JSONSCHEMA else []),
        )
        self.assertEqual(code, 0, err)
        self.assertIn("15 entries", out)

    def test_seed_entries_present(self):
        ids = {entry["id"] for entry in self.registry["entries"]}
        for expected in [
            "rfc-8785-jcs",
            "ostera-ts-1000",
            "w3c-json-ld-1-2",
            "cbor-ld-1-0",
            "rdfc-1-0",
            "rdf-1-2",
            "c2pa-2-2",
            "scitt-rfc-9942-9943",
            "w3c-data-integrity-eddsa-jcs-2022",
            "a2a-signed-receipts-agent-card",
            "ietf-draft-durga-pquip-pqc-agentic-delegation",
            "xades-en-319-132-1",
            "en-16931-1-2026",
            "factur-x-1-10-zugferd-2-6",
            "eu-ai-act-annex-iii-i",
        ]:
            self.assertIn(expected, ids)

    def test_coverage_report_matches_corpus(self):
        coverage = json.loads(
            (REPO_ROOT / horizon.COVERAGE_REL).read_text(encoding="utf-8")
        )
        entries, errors = horizon.compute_coverage(self.registry, self.corpus)
        self.assertEqual(errors, [])
        self.assertEqual(coverage["schema"], horizon.COVERAGE_SCHEMA)
        self.assertEqual(coverage["corpus"]["digest"], self.corpus.corpus_digest())
        self.assertEqual(coverage["summary"]["entries"], 15)
        self.assertEqual(coverage["summary"]["covered"], 3)
        self.assertEqual(coverage["summary"]["partial"], 6)
        self.assertEqual(coverage["summary"]["none"], 6)
        by_id = {entry["id"]: entry for entry in coverage["entries"]}
        cases_by_family = {}
        for entry in self.corpus.cases:
            cases_by_family[entry["family"]] = cases_by_family.get(entry["family"], 0) + 1
        self.assertEqual(
            by_id["rfc-8785-jcs"]["corpus"]["case_count"], cases_by_family["jcs"]
        )
        self.assertEqual(
            by_id["rfc-8785-jcs"]["corpus"]["case_count"], 91
        )
        self.assertEqual(by_id["ostera-ts-1000"]["corpus"]["coverage"], "covered")
        self.assertEqual(by_id["rdfc-1-0"]["corpus"]["coverage"], "covered")
        self.assertEqual(by_id["c2pa-2-2"]["corpus"]["coverage"], "partial")
        self.assertEqual(by_id["w3c-json-ld-1-2"]["corpus"]["coverage"], "partial")
        self.assertIn("jsonld12", by_id["w3c-json-ld-1-2"]["corpus"]["families"])
        self.assertEqual(by_id["eu-ai-act-annex-iii-i"]["corpus"]["coverage"], "none")
        # deadlines are sorted by date then id
        deadlines = coverage["deadlines"]
        keys = [(item["date"], item["id"], item["kind"]) for item in deadlines]
        self.assertEqual(keys, sorted(keys))
        dates = [item["date"] for item in deadlines]
        self.assertIn("2027-02-23", dates)
        self.assertIn("2027-10-01", dates)
        self.assertIn("2028-09-30", dates)
        self.assertIn("2027-12-02", dates)
        self.assertIn("2028-08-02", dates)
        # the generated entries mirror compute_coverage
        self.assertEqual(
            [entry["id"] for entry in coverage["entries"]],
            [entry["id"] for entry in entries],
        )

    def test_docs_page_lists_all_entries(self):
        docs = (REPO_ROOT / horizon.DOCS_REL).read_text(encoding="utf-8")
        for entry in self.registry["entries"]:
            self.assertIn(f"`{entry['id']}`", docs)
        self.assertIn("## Deadlines", docs)
        self.assertIn("do not edit by hand", docs)

    def test_declared_coverage_mismatch_is_reported(self):
        registry = json.loads(json.dumps(self.registry))
        entry = next(e for e in registry["entries"] if e["id"] == "rdfc-1-0")
        entry["corpus"]["coverage"] = "covered"
        entry["corpus"]["gaps"] = ["pretend gap"]
        _, errors = horizon.compute_coverage(registry, self.corpus)
        self.assertTrue(any("rdfc-1-0" in error for error in errors), errors)

    def test_unknown_corpus_family_is_reported(self):
        registry = json.loads(json.dumps(self.registry))
        entry = next(e for e in registry["entries"] if e["id"] == "rdfc-1-0")
        entry["corpus"]["families"] = ["does-not-exist"]
        _, errors = horizon.compute_coverage(registry, self.corpus)
        self.assertTrue(
            any("does-not-exist" in error for error in errors), errors
        )

    def test_overdue_review_is_reported(self):
        self.assertEqual(
            horizon.review_errors(self.registry, date(2027, 4, 1)), []
        )
        overdue = horizon.review_errors(self.registry, date(2027, 4, 2))
        self.assertTrue(any("overdue" in error for error in overdue), overdue)

    def test_check_fails_on_drift_and_overdue(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "corpus"
            shutil.copytree(
                REPO_ROOT,
                target,
                ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"),
            )
            code, _, _ = quiet(
                horizon.main,
                ["--corpus", str(target), "--check", "--today", "2027-01-01"],
            )
            self.assertEqual(code, 0)
            docs = target / horizon.DOCS_REL
            docs.write_text(docs.read_text(encoding="utf-8") + "\nstale edit\n",
                            encoding="utf-8")
            code, _, err = quiet(
                horizon.main,
                ["--corpus", str(target), "--check", "--today", "2027-01-01"],
            )
            self.assertEqual(code, 1)
            self.assertIn("DRIFT", err)
            code, _, err = quiet(
                horizon.main,
                ["--corpus", str(target), "--check", "--today", "2027-12-31"],
            )
            self.assertEqual(code, 1)
            self.assertIn("overdue", err)


if __name__ == "__main__":
    unittest.main()
