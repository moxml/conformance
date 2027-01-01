#!/usr/bin/env python3
"""Unit tests for the version registry, parity-matrix generator and skew
checker (moxml/conformance#3).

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
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools"))

import check_skew  # noqa: E402
import generate_parity_matrix as parity  # noqa: E402
import update_registry_releases as releases  # noqa: E402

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


def mini_registry():
    return {
        "schema": "moxml-versions/1",
        "description": "skew test fixture",
        "updated": "2027-01-01",
        "corpus": {
            "repo": "moxml/conformance",
            "version": "0.1.0",
            "tag": "v0.1.0",
            "tag_status": "released",
        },
        "packages": [
            {
                "id": "dep-rs",
                "name": "dep",
                "kind": "canon-runtime",
                "language": "rust",
                "repo": "moxml/dep",
                "package": {"registry": "crates.io", "name": "dep"},
                "version": "1.2.0",
                "released_status": "current",
                "released_version": "1.2.0",
                "corpus_tag": "v0.1.0",
                "manifests": [
                    {"path": "Cargo.toml", "field": "cargo-package-version"}
                ],
            },
            {
                "id": "consumer-py",
                "name": "consumer",
                "kind": "canon-runtime",
                "language": "rust",
                "repo": "moxml/consumer",
                "package": {"registry": "crates.io", "name": "consumer"},
                "version": "0.1.0",
                "released_status": "current",
                "released_version": "0.1.0",
                "corpus_tag": "v0.1.0",
                "manifests": [
                    {"path": "Cargo.toml", "field": "cargo-package-version"}
                ],
            },
            {
                "id": "consumer-ruby",
                "name": "consumer-ruby",
                "kind": "canon-runtime",
                "language": "ruby",
                "repo": "moxml/consumer-ruby",
                "package": {"registry": "rubygems", "name": "consumer-ruby"},
                "version": "0.3.0",
                "released_status": "current",
                "released_version": "0.3.0",
                "corpus_tag": "v0.1.0",
                "manifests": [
                    {"path": "lib/consumer/version.rb", "field": "ruby-version-constant"}
                ],
            },
        ],
        "pins": [
            {
                "id": "consumer-py-dep",
                "consumer": "consumer-py",
                "dependency": "dep-rs",
                "kind": "cargo-dependency",
                "policy": "exact-current",
                "file": "Cargo.toml",
                "lockfile": "Cargo.lock",
            },
            {
                "id": "consumer-ruby-dep",
                "consumer": "consumer-ruby",
                "dependency": "dep-rs",
                "kind": "gemspec-dependency",
                "policy": "range-satisfied-by-current",
                "file": "consumer.gemspec",
            },
        ],
    }


class FixtureRepos:
    def __init__(self, root: Path):
        self.root = root
        self.write("dep/Cargo.toml", '[package]\nname = "dep"\nversion = "1.2.0"\n')
        self.write("consumer/Cargo.toml", '[package]\nname = "consumer"\nversion = "0.1.0"\n\n[dependencies]\ndep = { version = "1.2.0", features = [] }\n')
        self.write("consumer/Cargo.lock", '[[package]]\nname = "dep"\nversion = "1.2.0"\n')
        self.write("consumer-ruby/lib/consumer/version.rb", 'module Consumer\n  VERSION = "0.3.0"\nend\n')
        self.write("consumer-ruby/consumer.gemspec", 'spec.add_dependency "dep", "~> 1.2"\n')

    def write(self, rel: str, text: str):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


class SkewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.repos = FixtureRepos(self.root / "repos")
        self.registry = mini_registry()

    def tearDown(self):
        self.tmp.cleanup()

    def test_clean_checkout_has_no_findings(self):
        findings, skipped = check_skew.check(
            self.registry, check_skew.LocalSource(self.repos.root)
        )
        self.assertEqual(findings, [])
        self.assertEqual(skipped, [])

    def test_stale_exact_pin_and_lock_are_findings(self):
        self.repos.write(
            "consumer/Cargo.toml",
            '[package]\nname = "consumer"\nversion = "0.1.0"\n\n[dependencies]\ndep = { version = "1.1.0", features = [] }\n',
        )
        self.repos.write("consumer/Cargo.lock", '[[package]]\nname = "dep"\nversion = "1.1.0"\n')
        findings, _ = check_skew.check(
            self.registry, check_skew.LocalSource(self.repos.root)
        )
        details = " ".join(f["detail"] for f in findings)
        self.assertIn("stale pin", details)
        self.assertIn("stale lock", details)
        self.assertEqual({f["id"] for f in findings}, {"consumer-py-dep"})

    def test_source_version_drift_is_a_finding(self):
        self.repos.write(
            "dep/Cargo.toml", '[package]\nname = "dep"\nversion = "1.3.0"\n'
        )
        findings, _ = check_skew.check(
            self.registry, check_skew.LocalSource(self.repos.root)
        )
        self.assertTrue(
            any(f["kind"] == "version" and f["id"] == "dep-rs" for f in findings),
            findings,
        )

    def test_unsatisfied_range_is_a_finding(self):
        self.repos.write(
            "consumer-ruby/consumer.gemspec",
            'spec.add_dependency "dep", "~> 2.0"\n',
        )
        findings, _ = check_skew.check(
            self.registry, check_skew.LocalSource(self.repos.root)
        )
        self.assertTrue(
            any(f["id"] == "consumer-ruby-dep" for f in findings), findings
        )

    def test_missing_repo_is_skipped_unless_strict(self):
        empty = self.root / "empty"
        empty.mkdir()
        findings, skipped = check_skew.check(
            self.registry, check_skew.LocalSource(empty)
        )
        self.assertEqual(findings, [])
        self.assertTrue(skipped)

    def test_cli_exit_codes(self):
        registry_path = self.root / "versions.json"
        registry_path.write_text(json.dumps(self.registry), encoding="utf-8")
        code, out, _ = quiet(
            check_skew.main,
            ["--registry", str(registry_path), "--root", str(self.repos.root)],
        )
        self.assertEqual(code, 0, out)
        self.repos.write(
            "consumer/Cargo.toml",
            '[package]\nname = "consumer"\nversion = "0.1.0"\n\n[dependencies]\ndep = { version = "1.1.0" }\n',
        )
        code, out, _ = quiet(
            check_skew.main,
            ["--registry", str(registry_path), "--root", str(self.repos.root)],
        )
        self.assertEqual(code, 1)
        self.assertIn("SKEW", out)


class PolicyTest(unittest.TestCase):
    def test_ruby_pessimistic(self):
        self.assertTrue(check_skew.satisfies_ruby("~> 1.10.1", "1.10.34.0"))
        self.assertTrue(check_skew.satisfies_ruby("~> 0.6.114", "0.6.127.0"))
        self.assertTrue(check_skew.satisfies_ruby("~> 0.6.56", "0.6.98"))
        self.assertTrue(check_skew.satisfies_ruby(None, "9.9"))
        self.assertTrue(check_skew.satisfies_ruby("", "9.9"))
        self.assertFalse(check_skew.satisfies_ruby("~> 1.10.1", "1.11.0"))
        self.assertFalse(check_skew.satisfies_ruby("~> 1.10.1", "1.9.9"))
        self.assertFalse(check_skew.satisfies_ruby("~> 0.6.114", "0.7.0"))

    def test_cargo_caret(self):
        self.assertTrue(check_skew.satisfies_cargo("1.10.1", "1.10.37"))
        self.assertTrue(check_skew.satisfies_cargo("0.6.113", "0.6.128"))
        self.assertTrue(check_skew.satisfies_cargo("0.4.4", "0.4.11"))
        self.assertTrue(check_skew.satisfies_cargo("1.0.0", "1.0.0"))
        self.assertTrue(check_skew.satisfies_cargo("=1.2.0", "1.2.0"))
        self.assertFalse(check_skew.satisfies_cargo("1.10.1", "2.0.0"))
        self.assertFalse(check_skew.satisfies_cargo("0.6.113", "0.7.0"))
        self.assertFalse(check_skew.satisfies_cargo("0.4.4", "0.5.0"))
        self.assertFalse(check_skew.satisfies_cargo("1.10.10", "1.10.9"))

    def test_extractors(self):
        self.assertEqual(
            check_skew.extract_version(
                '[package]\nname = "x"\nversion = "0.1.2"\n', "cargo-package-version"
            ),
            "0.1.2",
        )
        self.assertEqual(
            check_skew.extract_version('{"name": "x", "version": "1.0.0"}',
                                       "package-json-version"),
            "1.0.0",
        )
        self.assertEqual(
            check_skew.extract_version(
                '[project]\nname = "x"\nversion = "0.4.0"\n', "pyproject-version"
            ),
            "0.4.0",
        )
        self.assertEqual(
            check_skew.extract_version(
                'module A\n  VERSION = "1.2.3.0".freeze\nend\n',
                "ruby-version-constant",
            ),
            "1.2.3.0",
        )
        self.assertEqual(
            check_skew.extract_version(
                'project(leptris\n    VERSION 1.10.34\n)\n', "cmake-project-version"
            ),
            "1.10.34",
        )
        self.assertEqual(
            check_skew.extract_pin(
                'dep = { version = "1.2.3", features = [] }', "cargo-dependency", "dep"
            ),
            "1.2.3",
        )
        self.assertEqual(
            check_skew.extract_pin('dep = "1.2.3"', "cargo-dependency", "dep"),
            "1.2.3",
        )
        self.assertEqual(
            check_skew.extract_pin(
                'spec.add_dependency "dep", "~> 1.2"', "gemspec-dependency", "dep"
            ),
            "~> 1.2",
        )
        self.assertEqual(
            check_skew.extract_pin(
                'spec.add_dependency "dep"', "gemspec-dependency", "dep"
            ),
            "",
        )
        self.assertEqual(
            check_skew.extract_pin(
                'CANON_RS_RELEASE="${CANON_RS_RELEASE:-v0.1.13}"',
                "wasm-release",
                "canon-rs",
            ),
            "v0.1.13",
        )


class ParityMatrixTest(unittest.TestCase):
    def setUp(self):
        self.versions = json.loads(
            (REPO_ROOT / "registry/versions.json").read_text(encoding="utf-8")
        )
        self.parity = json.loads(
            (REPO_ROOT / "registry/parity-matrix.json").read_text(encoding="utf-8")
        )

    def test_real_registry_validates_and_check_is_clean(self):
        errors = parity.validate_versions(
            self.versions, REPO_ROOT / "schema", require_schema=HAVE_JSONSCHEMA
        )
        self.assertEqual(errors, [])
        self.assertEqual(parity.validate_registry_coherence(self.versions), [])
        self.assertEqual(
            parity.validate_parity_source(self.parity, self.versions), []
        )
        code, out, err = quiet(
            parity.main,
            ["--check"] + (["--require-schema"] if HAVE_JSONSCHEMA else []),
        )
        self.assertEqual(code, 0, err)
        self.assertIn("up to date", out)

    def test_generated_runtime_versions_come_from_registry(self):
        generated = json.loads(
            (REPO_ROOT / "dist/parity-matrix.json").read_text(encoding="utf-8")
        )
        packages = {pkg["id"]: pkg for pkg in self.versions["packages"]}
        for runtime, pkg_id in parity.RUNTIME_PACKAGES.items():
            self.assertEqual(
                generated["runtimes"][runtime]["version"],
                packages[pkg_id]["version"],
            )
        self.assertEqual(
            generated["meta"]["corpus_tag"], self.versions["corpus"]["tag"]
        )
        self.assertEqual(
            generated["meta"]["source"], "moxml/conformance registry/parity-matrix.json"
        )

    def test_adoc_lists_every_operation_and_option(self):
        adoc = (REPO_ROOT / "dist/parity-matrix.adoc").read_text(encoding="utf-8")
        self.assertIn("= Cross-runtime API parity matrix", adoc)
        self.assertIn("rake parity:report", adoc)
        for operation in self.parity["operations"]:
            self.assertIn(f"=== {operation['name']} (`{operation['id']}`)", adoc)
            self.assertIn(f"| {operation['name']} (`{operation['id']}`) |", adoc)
        for option in self.parity["options"]:
            self.assertIn(f"=== {option['name']} (`{option['id']}`)", adoc)

    def test_pins_snippet_matches_registry(self):
        pins = json.loads((REPO_ROOT / "dist/pins.json").read_text(encoding="utf-8"))
        self.assertEqual(pins["schema"], parity.PINS_SCHEMA)
        self.assertEqual(len(pins["pins"]), len(self.versions["pins"]))
        by_id = {pin["id"]: pin for pin in pins["pins"]}
        self.assertEqual(by_id["canon-py-canon-rs"]["dependency_version"], "0.1.13")
        self.assertEqual(by_id["canon-py-canon-rs"]["snippet"], 'canon-rs = "0.1.13"')
        self.assertEqual(
            by_id["canon-ts-canon-rs"]["snippet"], "CANON_RS_RELEASE=v0.1.13"
        )
        corpus = self.versions["corpus"]
        expected_ref = (
            corpus["tag"]
            if corpus["tag_status"] == "released"
            else corpus["fallback_commit"]
        )
        self.assertEqual(pins["corpus"]["ref"], expected_ref)

    def test_released_status_coherence(self):
        broken = json.loads(json.dumps(self.versions))
        entry = next(p for p in broken["packages"] if p["id"] == "canon-ts")
        # Normalize the source version to the released one first so the
        # "behind" status is incoherent regardless of whether the live
        # registry currently records a pending release for canon-ts.
        entry["version"] = entry["released_version"]
        entry["released_status"] = "behind"
        errors = parity.validate_registry_coherence(broken)
        self.assertTrue(any("canon-ts" in error for error in errors), errors)
        unknown = json.loads(json.dumps(self.versions))
        unknown["pins"][0]["dependency"] = "nope"
        errors = parity.validate_registry_coherence(unknown)
        self.assertTrue(any("unknown dependency" in error for error in errors), errors)

    def test_check_fails_on_dist_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "repo"
            shutil.copytree(
                REPO_ROOT,
                target,
                ignore=shutil.ignore_patterns(
                    ".git", "__pycache__", "*.pyc", "vectors", "manifests", "docs"
                ),
            )
            code, _, err = quiet(parity.main, ["--root", str(target), "--check"])
            self.assertEqual(code, 0, err)
            adoc = target / parity.DIST_ADOC_REL
            adoc.write_text(adoc.read_text(encoding="utf-8") + "stale\n", encoding="utf-8")
            code, _, err = quiet(parity.main, ["--root", str(target), "--check"])
            self.assertEqual(code, 1)
            self.assertIn("DRIFT", err)


class ReleaseUpdateTest(unittest.TestCase):
    def test_reconcile_reports_and_updates_published_state(self):
        registry = mini_registry()
        registry["packages"].append(
            {
                "id": "consumer-py2",
                "name": "consumer2",
                "kind": "canon-runtime",
                "language": "python",
                "repo": "moxml/consumer2",
                "package": {"registry": "pypi", "name": "consumer2"},
                "version": "0.2.0",
                "released_status": "current",
                "released_version": "0.2.0",
                "corpus_tag": "v0.1.0",
                "manifests": [],
            }
        )
        published = {("crates.io", "dep"): "1.2.0", ("crates.io", "consumer"): "1.2.0",
                     ("pypi", "consumer2"): "0.1.0"}
        findings, updated = releases.reconcile(
            registry, lambda registry, name: published.get((registry, name))
        )
        by_id = {f["id"]: f for f in findings}
        self.assertNotIn("dep-rs", by_id)
        self.assertEqual(by_id["consumer-py"]["published"], "1.2.0 (ahead)")
        self.assertEqual(by_id["consumer-py2"]["published"], "0.1.0 (behind)")
        updated_pkg = {p["id"]: p for p in updated["packages"]}
        self.assertEqual(updated_pkg["consumer-py"]["released_version"], "1.2.0")
        self.assertEqual(updated_pkg["consumer-py"]["released_status"], "ahead")
        self.assertEqual(updated_pkg["consumer-py2"]["released_status"], "behind")
        # the input registry is not mutated
        original = {p["id"]: p for p in registry["packages"]}
        self.assertEqual(original["consumer-py"]["released_version"], "0.1.0")


if __name__ == "__main__":
    unittest.main()
