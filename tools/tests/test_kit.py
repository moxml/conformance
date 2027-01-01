#!/usr/bin/env python3
"""Unit tests for the external conformance kit (moxml/conformance#6):
claim levels/binding/badges, the pre-produced outputs adapter, the lxml
non-canon adapter and the kit build (zipapp).

Run from the repository root:
    PYTHONPATH=tools python3 -m unittest discover -s tools/tests -v
"""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools"))
sys.path.insert(0, str(REPO_ROOT / "tools" / "tests"))

import build_kit  # noqa: E402
import conformance_runner as runner  # noqa: E402
import make_claim  # noqa: E402

try:
    import jsonschema  # noqa: F401

    HAVE_JSONSCHEMA = True
except ImportError:
    HAVE_JSONSCHEMA = False

try:
    from lxml import etree  # noqa: F401

    HAVE_LXML = True
except ImportError:
    HAVE_LXML = False


def result(case_id, family, status):
    return {
        "id": case_id,
        "family": family,
        "operation": "canonicalize",
        "status": status,
        "reason": None if status == "pass" else "fixture",
        "hazard": False,
        "spec": "fixture §1",
        "capabilities": ["format/text", "operation/canonicalize"],
        "elapsed_ms": 1.0,
    }


def synthetic_report(results, *, corpus_digest=None, impl_digest="sha256:" + "b" * 64):
    summary = {
        "total": len(results),
        "passed": sum(1 for r in results if r["status"] == "pass"),
        "failed": sum(1 for r in results if r["status"] == "fail"),
        "skipped": sum(1 for r in results if r["status"] == "skip"),
    }
    report = {
        "schema": "moxml-conformance-report/1",
        "generated_at": "2027-01-01T00:00:00Z",
        "corpus": {
            "tag": "v0.0.1",
            "version": "0.0.1",
            "digest": corpus_digest or "sha256:" + "c" * 64,
        },
        "runner": {"name": runner.RUNNER_NAME, "version": runner.RUNNER_VERSION},
        "implementation": {
            "name": "fixture-impl",
            "version": "1.2.3",
            "language": "python",
            "digest": impl_digest,
        },
        "capabilities": ["format/text", "operation/canonicalize"],
        "selection": {
            "families": [],
            "operations": [],
            "capabilities": [],
            "hazards": "include",
            "timeout_seconds": 15.0,
        },
        "summary": summary,
        "results": results,
    }
    report["report_digest"] = runner.compute_report_digest(report)
    return report


class ClaimTest(unittest.TestCase):
    def build(self, report, level, families=None, corpus=None, digest=None):
        return make_claim.build_claim(
            report,
            level,
            families or [],
            corpus,
            digest,
            make_claim.date(2027, 1, 1),
        )

    def test_level1_accepts_skips_and_binds_identities(self):
        report = synthetic_report(
            [result("demo/pass", "demo", "pass"), result("demo/skip", "demo", "skip")]
        )
        claim, errors = self.build(report, 1)
        self.assertEqual(errors, [])
        self.assertEqual(claim["level"], 1)
        self.assertEqual(claim["level_name"], "corpus-tested")
        self.assertEqual(claim["claim"], "corpus-tested 1/2 v0.0.1")
        self.assertEqual(claim["implementation"]["digest"], "sha256:" + "b" * 64)
        self.assertEqual(claim["report_digest"], report["report_digest"])
        self.assertEqual(claim["corpus"]["digest"], report["corpus"]["digest"])
        self.assertEqual(claim["badge"]["color"], "yellow")
        self.assertEqual(claim["badge"]["shields"]["schemaVersion"], 1)
        if HAVE_JSONSCHEMA:
            schema = json.loads(
                (REPO_ROOT / "schema/compatibility-claim.schema.json").read_text()
            )
            jsonschema.validate(claim, schema)

    def test_level1_rejects_failures(self):
        report = synthetic_report([result("demo/fail", "demo", "fail")])
        claim, errors = self.build(report, 1)
        self.assertIsNone(claim)
        self.assertTrue(errors)

    def test_level2_requires_all_cases_of_claimed_families_to_pass(self):
        results = [
            result("a/one", "a", "pass"),
            result("b/one", "b", "pass"),
            result("b/two", "b", "skip"),
        ]
        report = synthetic_report(results)
        claim, errors = self.build(report, 2, ["a"])
        self.assertEqual(errors, [])
        self.assertEqual(claim["claim"], "canon-conformant a v0.0.1")
        self.assertEqual(claim["level_name"], "family-conformant")
        self.assertEqual(claim["badge"]["color"], "green")
        self.assertEqual(claim["families"], ["a"])
        # b has a skip, so a family claim for b is refused
        claim, errors = self.build(report, 2, ["b"])
        self.assertIsNone(claim)
        self.assertTrue(any("not passed" in e for e in errors), errors)
        # level 2 needs an explicit family
        claim, errors = self.build(report, 2, [])
        self.assertIsNone(claim)

    def test_level3_requires_full_corpus_zero_skips(self):
        with tempfile.TemporaryDirectory() as tmp:
            from test_runner import MiniCorpus

            corpus_root = Path(tmp) / "corpus"
            corpus = MiniCorpus(corpus_root)
            corpus.add("pass")
            corpus.write()
            digest = runner.Corpus(corpus_root).corpus_digest()
            full = synthetic_report(
                [result("demo/pass", "demo", "pass")], corpus_digest=digest
            )
            claim, errors = self.build(full, 3, corpus=corpus_root)
            self.assertEqual(errors, [])
            self.assertEqual(claim["claim"], "canon-conformant corpus v0.0.1")
            self.assertEqual(claim["level_name"], "full-corpus-conformant")
            self.assertEqual(claim["badge"]["color"], "brightgreen")
            # a skip blocks the full-corpus claim
            skipped = synthetic_report(
                [result("demo/pass", "demo", "pass"),
                 result("demo/other", "demo", "skip")],
                corpus_digest=digest,
            )
            claim, errors = self.build(skipped, 3, corpus=corpus_root)
            self.assertIsNone(claim)
            self.assertTrue(errors)
            # missing corpus cannot verify full coverage
            claim, errors = self.build(full, 3)
            self.assertIsNone(claim)
            self.assertTrue(any("--corpus" in e for e in errors), errors)
            # a report that does not cover every family cannot claim level 3
            partial = synthetic_report(
                [result("other/pass", "other", "pass")], corpus_digest=digest
            )
            claim, errors = self.build(partial, 3, corpus=corpus_root)
            self.assertIsNone(claim)
            self.assertTrue(any("every corpus family" in e for e in errors), errors)

    def test_implementation_digest_required_and_validated(self):
        report = synthetic_report([result("demo/pass", "demo", "pass")])
        report["implementation"].pop("digest")
        report["report_digest"] = runner.compute_report_digest(report)
        claim, errors = self.build(report, 1)
        self.assertIsNone(claim)
        self.assertTrue(any("digest" in e for e in errors), errors)
        claim, errors = self.build(report, 1, digest="sha256:" + "d" * 64)
        self.assertEqual(errors, [])
        self.assertEqual(claim["implementation"]["digest"], "sha256:" + "d" * 64)
        claim, errors = self.build(report, 1, digest="md5:abcd")
        self.assertIsNone(claim)

    def test_badge_svg_and_cli(self):
        report = synthetic_report([result("demo/pass", "demo", "pass")])
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "report.json"
            report_path.write_text(json.dumps(report), encoding="utf-8")
            out = Path(tmp) / "claim.json"
            badge = Path(tmp) / "badge.svg"
            code, _, err = _quiet(
                make_claim.main,
                [str(report_path), "--level", "1", "--out", str(out),
                 "--badge", str(badge), "--today", "2027-01-01"],
            )
            self.assertEqual(code, 0, err)
            claim = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(claim["claim"], "corpus-tested 1/1 v0.0.1")
            svg = badge.read_text(encoding="utf-8")
            self.assertIn("<svg", svg)
            self.assertIn("corpus-tested", svg)
            self.assertIn("1/1 v0.0.1", svg)
            # a failing level request exits 1
            code, _, _ = _quiet(
                make_claim.main, [str(report_path), "--level", "2"]
            )
            self.assertEqual(code, 1)


def _quiet(func, *args, **kwargs):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = func(*args, **kwargs)
    return code, out.getvalue(), err.getvalue()


class AdapterTest(unittest.TestCase):
    def test_preproduced_adapter_scores_offline_outputs(self):
        from test_runner import MiniCorpus

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            corpus = MiniCorpus(root / "corpus")
            corpus.add("pass")
            corpus.add("error-pass", input_bytes=b"x",
                       error={"kind": "refusal", "code": "duplicate_key"})
            corpus.add("missing", input_bytes=b"x", expected_bytes=b"x")
            corpus.write()
            outputs = root / "outputs"
            outputs.mkdir()
            (outputs / "adapter.json").write_text(
                json.dumps(
                    {
                        "implementation": {
                            "name": "offline-impl",
                            "version": "9.9.9",
                            "language": "go",
                            "digest": "sha256:" + "e" * 64,
                        },
                        "capabilities": ["format/text", "operation/canonicalize"],
                    }
                )
            )
            (outputs / "demo__pass.bin").write_bytes(b"hello")
            (outputs / "demo__error-pass.error.json").write_text(
                json.dumps({"code": "duplicate_key", "message": "dup"})
            )
            report_path = root / "report.json"
            adapter = (
                f"{sys.executable} "
                f"{REPO_ROOT / 'kit/adapters/preproduced_adapter.py'} "
                f"--outputs {outputs}"
            )
            proc = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "tools/conformance_runner.py"),
                    "--corpus",
                    str(root / "corpus"),
                    "run",
                    "--adapter",
                    adapter,
                    "--out",
                    str(report_path),
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 1, proc.stderr)
            report = json.loads(report_path.read_text())
            statuses = {r["id"].split("/")[1]: r["status"] for r in report["results"]}
            self.assertEqual(
                statuses, {"pass": "pass", "error-pass": "pass", "missing": "fail"}
            )
            self.assertEqual(report["implementation"]["name"], "offline-impl")
            self.assertEqual(report["implementation"]["digest"], "sha256:" + "e" * 64)

    @unittest.skipUnless(HAVE_LXML, "lxml is not installed")
    def test_lxml_adapter_initialize_and_execute(self):
        lines = [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "execute",
                    "params": {
                        "case": {
                            "id": "demo/xml",
                            "family": "demo",
                            "operation": "canonicalize",
                            "inputs": {
                                "input": {
                                    "media_type": "application/xml",
                                    "data_b64": "PHIgYj0iMiIgYT0iMSIvPg==",
                                }
                            },
                            "options": {"format": "xml", "mode": "c14n"},
                            "hazard": False,
                        }
                    },
                }
            ),
            # subset mode is not claimed: adapter answers unsupported
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "execute",
                    "params": {
                        "case": {
                            "id": "demo/subset",
                            "family": "demo",
                            "operation": "canonicalize",
                            "inputs": {
                                "input": {
                                    "media_type": "application/xml",
                                    "data_b64": "PHIvPg==",
                                }
                            },
                            "options": {"format": "xml", "mode": "subset", "xpath": "//r"},
                            "hazard": False,
                        }
                    },
                }
            ),
            json.dumps({"jsonrpc": "2.0", "id": 4, "method": "shutdown", "params": {}}),
        ]
        proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "kit/adapters/lxml_c14n_adapter.py")],
            input="\n".join(lines) + "\n",
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        responses = {
            json.loads(line)["id"]: json.loads(line).get("result")
            for line in proc.stdout.splitlines()
            if line.strip()
        }
        init = responses[1]
        self.assertEqual(init["protocol"], "moxml-conformance-adapter/1")
        self.assertEqual(init["implementation"]["name"], "lxml-libxml2-c14n")
        self.assertRegex(init["implementation"]["digest"], r"^sha256:[0-9a-f]{64}$")
        self.assertIn("spec/c14n-1.1", init["capabilities"])
        self.assertNotIn("spec/c14n-subset", init["capabilities"])
        import base64

        ok = responses[2]
        self.assertEqual(ok["status"], "ok")
        self.assertEqual(
            base64.b64decode(ok["output_b64"]), b'<r a="1" b="2"></r>'
        )
        self.assertEqual(responses[3]["status"], "unsupported")


class BuildKitTest(unittest.TestCase):
    def test_build_produces_standalone_runner_and_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "kit"
            built = build_kit.build(out_dir)
            names = {p.name for p in built}
            self.assertIn("conformance-runner.pyz", names)
            self.assertIn("conformance-report.schema.json", names)
            self.assertIn("compatibility-claim.schema.json", names)
            self.assertIn("README.md", names)
            self.assertTrue((out_dir / "adapters/canon_ruby.rb").is_file())
            self.assertTrue((out_dir / "adapters/lxml_c14n_adapter.py").is_file())
            self.assertTrue((out_dir / "adapters/preproduced_adapter.py").is_file())
            tarballs = list(out_dir.glob("conformance-kit-*.tar.gz"))
            self.assertEqual(len(tarballs), 1)
            # the zipapp runs without the repository or canon
            version = subprocess.run(
                [sys.executable, str(out_dir / "conformance-runner.pyz"), "--version"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(version.returncode, 0, version.stderr)
            self.assertIn(runner.RUNNER_NAME, version.stdout)
            listing = subprocess.run(
                [
                    sys.executable,
                    str(out_dir / "conformance-runner.pyz"),
                    "--corpus",
                    str(REPO_ROOT),
                    "list",
                    "--family",
                    "jcs",
                    "--json",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(listing.returncode, 0, listing.stderr)
            rows = json.loads(listing.stdout)
            self.assertGreaterEqual(len(rows), 13)
            self.assertTrue(all(r["family"] == "jcs" for r in rows))


if __name__ == "__main__":
    unittest.main()
