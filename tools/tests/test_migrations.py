#!/usr/bin/env python3
"""Tests for the corpus migration (moxml/conformance#2) and the
duplicate-copy guard.

Run from the repository root:
    PYTHONPATH=tools python3 -m unittest discover -s tools/tests -v
"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools"))

import check_no_vendored_vectors as guard  # noqa: E402
import conformance_runner as runner  # noqa: E402

try:
    import jsonschema  # noqa: F401

    HAVE_JSONSCHEMA = True
except ImportError:
    HAVE_JSONSCHEMA = False


def load_manifest(family):
    return json.loads(
        (REPO_ROOT / "manifests" / f"{family}.json").read_text(encoding="utf-8")
    )


def quiet(func, *args, **kwargs):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = func(*args, **kwargs)
    return code, out.getvalue(), err.getvalue()


class MigrationInvariantsTest(unittest.TestCase):
    def setUp(self):
        self.corpus = runner.Corpus(REPO_ROOT)

    def test_corpus_validates(self):
        self.assertEqual(
            runner.validate_corpus(REPO_ROOT, require_schema=HAVE_JSONSCHEMA), []
        )

    def test_jcs_family_covers_the_full_vector_file(self):
        manifest = load_manifest("jcs")
        cases = manifest["cases"]
        self.assertEqual(len(cases), 91)  # 80 source vectors + digest seed + 10 ledger rows
        ids = {c["id"] for c in cases}
        self.assertIn("jcs/digest-worked-example", ids)
        self.assertIn("jcs/worked-example", ids)
        self.assertIn("jcs/refuse-invalid-utf8", ids)  # seed id preserved
        self.assertIn("jcs/refuse-invalid-utf8-overlong", ids)
        self.assertIn("jcs/refuse-number-nan", ids)
        # cross-runtime ledger rows (moxml/conformance#2)
        for ledger_id in ("jcs/rfc8785-example", "jcs/numbers", "jcs/pi-key",
                          "jcs/escapes", "jcs/empty-object", "jcs/empty-array",
                          "jcs/astral-keys"):
            self.assertIn(ledger_id, ids)
        # every seed-documented source kind is represented
        notes = " ".join(c.get("notes", "") for c in cases)
        for kind in ("canonicalize", "canonicalize_number", "refuse_json",
                     "refuse_bytes", "refuse_number"):
            self.assertIn(f"source kind: {kind}", notes)
        # number vectors carry the IEEE 754 bit-pattern input kind
        bits_cases = [c for c in cases if (c.get("options") or {}).get("input_kind")]
        self.assertEqual(len(bits_cases), 30 + 4)  # 30 canonicalize_number + 4 refuse_number

    def test_signing_preimages_family_covers_agent_payload_vectors(self):
        manifest = load_manifest("signing-preimages")
        cases = manifest["cases"]
        self.assertEqual(len(cases), 83)
        ids = {c["id"] for c in cases}
        # seeds preserved
        self.assertIn("signing-preimages/a2a-agent-card-preimage", ids)
        self.assertIn("signing-preimages/rfc7638-rsa-thumbprint", ids)
        self.assertIn("signing-preimages/cose-protected-header-es256", ids)
        by_op = {}
        for case in cases:
            by_op.setdefault(case["operation"], 0)
            by_op[case["operation"]] += 1
        self.assertEqual(
            by_op, {"preimage": 17, "canonicalize": 58, "digest": 8}
        )
        preimage_kinds = {}
        for case in cases:
            if case["operation"] == "preimage":
                kind = case["options"]["kind"]
                preimage_kinds[kind] = preimage_kinds.get(kind, 0) + 1
        self.assertEqual(
            preimage_kinds,
            {"jcs": 9, "jws_signing_input": 4, "jwk_thumbprint_preimage": 4},
        )
        digest_kinds = {}
        for case in cases:
            if case["operation"] == "digest":
                kind = case["options"]["kind"]
                digest_kinds[kind] = digest_kinds.get(kind, 0) + 1
        self.assertEqual(digest_kinds, {"jwk_thumbprint": 4, "jcs_digest": 4})

    def test_rdfc10_family_covers_w3c_suite(self):
        manifest = load_manifest("rdfc10")
        cases = manifest["cases"]
        self.assertEqual(len(cases), 89)
        maps = [c for c in cases if (c.get("options") or {}).get("output") == "identifiers-map"]
        self.assertEqual(len(maps), 21)
        self.assertTrue(all(c["compare"] == "json" for c in maps))
        eval_cases = [c for c in cases if c["id"] not in {
            "rdfc10/spec-example-unique-hashes", "rdfc10/digest-test003"} and not (c.get("options") or {}).get("output")]
        self.assertEqual(len(eval_cases), 66)  # 63 W3C SHA-256 + test075 + 2 ledger N-Quads escaping rows
        ids = {c["id"] for c in cases}
        self.assertNotIn("rdfc10/test074", ids)  # hazard/rdfc-poison-clique
        self.assertIn("rdfc10/test075", ids)
        self.assertIn("rdfc10/test075-identifiers-map", ids)
        gated = {
            c["id"] for c in cases
            if "spec/rdfc-1.0-sha384" in c["capabilities"]
        }
        self.assertEqual(
            gated, {"rdfc10/test075", "rdfc10/test075-identifiers-map"}
        )
        self.assertIn("rdfc10/canonical-nquads-literal-escaping", ids)
        self.assertIn("rdfc10/canonical-nquads-iri-escaping", ids)
        self.assertIn("spec/rdfc-1.0-sha384", manifest["description"])

    def test_jsonld11_family_covers_w3c_subset(self):
        manifest = load_manifest("jsonld11")
        cases = manifest["cases"]
        self.assertEqual(len(cases), 78)
        negative = [c for c in cases if "error" in c["expected"]]
        positive = [c for c in cases if "output" in c["expected"]]
        self.assertEqual(len(negative), 14)
        self.assertEqual(len(positive), 64)
        self.assertTrue(all(c["expected"]["error"]["code"] == "jsonld_error" for c in negative))
        # contexts supplied as context:<url> inputs; ids preserved for seeds
        ids = {c["id"] for c in cases}
        for seed in ("jsonld11/t0001", "jsonld11/t0003", "jsonld11/t0006",
                     "jsonld11/te01-keyword-redefinition"):
            self.assertIn(seed, ids)
        first = next(c for c in cases if c["id"] == "jsonld11/t0001")
        context_keys = [k for k in first["inputs"] if k.startswith("context:")]
        self.assertEqual(len(context_keys), 4)
        self.assertTrue(any(k.endswith(".jsonld") for k in context_keys))

    def test_cbor_family_covers_all_deterministic_rows(self):
        manifest = load_manifest("cbor")
        self.assertEqual(len(manifest["cases"]), 25)  # 24 rows + digest seed
        ids = {c["id"] for c in manifest["cases"]}
        self.assertIn("cbor/uint-23", ids)
        self.assertIn("cbor/float-inf", ids)
        self.assertIn("cbor/digest-map-ab", ids)

    def test_toml_family_created_from_cross_runtime_rows(self):
        manifest = load_manifest("toml")
        cases = manifest["cases"]
        self.assertEqual(len(cases), 12)
        errors = {c["id"]: c["expected"]["error"]["code"] for c in cases if "error" in c["expected"]}
        self.assertEqual(
            errors,
            {
                "toml/duplicate-key": "duplicate_key",
                "toml/unterminated-string": "malformed_toml",
                "toml/integer-out-of-range": "malformed_toml",
            },
        )
        self.assertEqual(len([c for c in cases if "output" in c["expected"]]), 9)
        for case in cases:
            self.assertIn("spec/toml-1.1", case["capabilities"])

    def test_family_index_matches_manifests(self):
        index = json.loads((REPO_ROOT / "corpus.json").read_text(encoding="utf-8"))
        families = {f["id"]: f for f in index["families"]}
        self.assertEqual(
            sorted(families),
            ["cbor", "diffs", "digests", "equivalence", "hazard",
             "html-canonical", "jcs", "json-formatter", "jsonld11",
             "jsonld12", "patch", "rdfc10", "semantic-diff",
             "signing-preimages", "toml", "xml-c14n", "yaml-canon"],
        )
        for family_id in families:
            manifest = load_manifest(family_id)
            self.assertEqual(families[family_id]["case_count"], len(manifest["cases"]))


class VendoredGuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "canon-rs/tests/fixtures/jcs_vectors").mkdir(parents=True)
        (self.root / "canon-rs/tests/fixtures/jcs_vectors/vectors.json").write_text("{}")
        (self.root / "canon-rs/tests/fixtures/rdfc10").mkdir(parents=True)
        (self.root / "canon-rs/tests/fixtures/rdfc10/test001-in.nq").write_text("x")
        (self.root / "canon-ts").mkdir()
        (self.root / "canon-ts/package.json").write_text("{}")
        self.rules = {
            "schema": "moxml-vendored-vectors/1",
            "repos": {
                "moxml/canon-rs": [
                    {"path": "tests/fixtures/jcs_vectors/vectors.json", "family": "jcs", "wired": False},
                    {"path": "tests/fixtures/rdfc10", "family": "rdfc10", "wired": False},
                ],
                "moxml/canon-ts": [
                    {"path": "test/parity-matrix.json", "family": "parity-matrix", "wired": False},
                ],
            },
        }
        self.rules_path = self.root / "rules.json"
        self.rules_path.write_text(json.dumps(self.rules))

    def tearDown(self):
        self.tmp.cleanup()

    def test_audit_lists_remaining_vendored_copies(self):
        code, out, _ = quiet(
            guard.main, ["--rules", str(self.rules_path), "--root", str(self.root)]
        )
        self.assertEqual(code, 0, out)  # audit mode: unwired findings do not fail
        self.assertIn("VENDORED [pending] moxml/canon-rs: tests/fixtures/jcs_vectors/vectors.json", out)
        self.assertIn("tests/fixtures/rdfc10", out)
        self.assertNotIn("canon-ts", out)  # no vendored copy left

    def test_enforce_fails_on_any_vendored_copy(self):
        code, out, _ = quiet(
            guard.main,
            ["--rules", str(self.rules_path), "--root", str(self.root), "--enforce"],
        )
        self.assertEqual(code, 1)
        self.assertIn("2 failing", out)

    def test_wired_rule_fails_audit(self):
        rules = json.loads(json.dumps(self.rules))
        rules["repos"]["moxml/canon-rs"][0]["wired"] = True
        self.rules_path.write_text(json.dumps(rules))
        code, out, _ = quiet(
            guard.main, ["--rules", str(self.rules_path), "--root", str(self.root)]
        )
        self.assertEqual(code, 1)
        self.assertIn("VENDORED [WIRED]", out)

    def test_clean_repo_passes_audit(self):
        rules = {
            "schema": "moxml-vendored-vectors/1",
            "repos": {"moxml/canon-ts": [{"path": "test/parity-matrix.json", "wired": True}]},
        }
        self.rules_path.write_text(json.dumps(rules))
        code, out, _ = quiet(
            guard.main, ["--rules", str(self.rules_path), "--root", str(self.root)]
        )
        self.assertEqual(code, 0, out)
        self.assertIn("0 vendored rule match", out)

    def test_single_repo_enforce(self):
        repo_root = self.root / "canon-rs"
        code, _, _ = quiet(
            guard.main,
            ["--rules", str(self.rules_path), "--root", str(repo_root),
             "--repo", "moxml/canon-rs", "--enforce", "--json"],
        )
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
