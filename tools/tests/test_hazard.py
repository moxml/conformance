#!/usr/bin/env python3
"""Unit tests for the hazard vector family and the limit-name mapping
(moxml/conformance#5).

Run from the repository root:
    PYTHONPATH=tools python3 -m unittest discover -s tools/tests -v
"""
import json
import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools"))

import conformance_runner as runner  # noqa: E402

CAPABILITY_PATTERN = re.compile(r"^[a-z][a-z0-9-]*/[A-Za-z0-9._+-]+$")

EXPECTED_HAZARD_CLASSES = {
    "entity-expansion",
    "external-entities",
    "depth",
    "size",
    "node-count",
    "duplicate-keys",
    "non-finite",
    "integer-range",
    "utf8",
    "yaml-alias",
    "multidoc",
    "cbor",
    "rdfc-poison",
    "rdfc-depth",
    "rdfc-work-budget",
    "jsonld-depth",
    "package-zip-bomb",
    "package-unsafe-entry",
    "stream-buffer",
}


class HazardFamilyTest(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads(
            (REPO_ROOT / "manifests/hazard.json").read_text(encoding="utf-8")
        )
        self.cases = {case["id"]: case for case in self.manifest["cases"]}
        self.readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

    def test_all_cases_are_bounded_hazard_vectors(self):
        self.assertGreaterEqual(len(self.cases), 30)
        for cid, case in self.cases.items():
            self.assertTrue(case["hazard"], cid)
            limits = case.get("limits") or {}
            self.assertGreater(limits.get("max_seconds", 0), 0, cid)
            self.assertLessEqual(limits["max_seconds"], 60, cid)
            self.assertGreater(limits.get("max_memory_bytes", 0), 0, cid)
            self.assertTrue(
                "error" in case["expected"] or "output" in case["expected"], cid
            )

    def test_expected_error_codes_are_documented_in_the_readme(self):
        for cid, case in self.cases.items():
            expected = case["expected"]
            if "error" not in expected:
                continue
            error = expected["error"]
            self.assertIn(error["kind"], ("limit", "refusal"), cid)
            self.assertIn(f"`{error['code']}`", self.readme, f"{cid}: {error['code']}")
            if error["kind"] == "limit":
                self.assertIn("limit_type", error, cid)
                row = [
                    line
                    for line in self.readme.splitlines()
                    if f"| `{error['code']}` | `{error['limit_type']}` |" in line
                ]
                self.assertTrue(
                    row, f"{cid}: no mapping-table row for {error['code']}"
                )
            else:
                self.assertNotIn("limit_type", error, cid)

    def test_limit_types_are_snake_case(self):
        for cid, case in self.cases.items():
            error = case["expected"].get("error", {})
            if "limit_type" in error:
                self.assertRegex(error["limit_type"], r"^[a-z][a-z0-9_]*$", cid)

    def test_hazard_capability_tokens_cover_every_class(self):
        seen = set()
        for cid, case in self.cases.items():
            hazard_caps = [
                cap for cap in case["capabilities"] if cap.startswith("hazard/")
            ]
            self.assertTrue(hazard_caps, f"{cid}: no hazard/<class> capability")
            for cap in case["capabilities"]:
                self.assertRegex(cap, CAPABILITY_PATTERN, f"{cid}: {cap}")
            for cap in hazard_caps:
                klass = cap.split("/", 1)[1]
                seen.add(klass)
                self.assertIn(f"`{klass}`", self.readme, f"{cid}: class {klass}")
            self.assertIn(f"operation/{case['operation']}", case["capabilities"], cid)
        self.assertEqual(seen, EXPECTED_HAZARD_CLASSES)

    def test_required_classes_are_actually_present(self):
        ids = set(self.cases)
        for required in [
            "hazard/xml-billion-laughs",
            "hazard/xml-external-entity",
            "hazard/xml-depth-bomb",
            "hazard/xml-size-limit",
            "hazard/json-depth-bomb",
            "hazard/yaml-alias-bomb",
            "hazard/yaml-multidoc-bomb",
            "hazard/toml-depth-bomb",
            "hazard/cbor-depth-bomb",
            "hazard/html-depth-bomb",
            "hazard/rdfc-poison-clique",
            "hazard/rdfc-deep-blank-node-chain",
            "hazard/rdfc-collision-blowup",
            "hazard/jsonld-depth-bomb",
            "hazard/package-zip-bomb-ratio",
            "hazard/package-part-count-bomb",
            "hazard/package-uncompressed-size-bomb",
            "hazard/package-path-traversal",
            "hazard/package-overlapping-entries",
            "hazard/stream-max-buffer-bytes",
        ]:
            self.assertIn(required, ids)

    def test_external_entity_vectors_assert_non_resolution(self):
        xxe = self.cases["hazard/xml-external-entity"]
        self.assertEqual(xxe["expected"]["output"]["bytes"], len(b"<r>&amp;xxe;</r>"))
        self.assertIn("`external-entities`", self.readme)
        self.assertIn(
            "hazard/external-entities", xxe["capabilities"]
        )

    def test_stream_buffer_blocker_is_explicit(self):
        case = self.cases["hazard/stream-max-buffer-bytes"]
        self.assertEqual(case["expected"]["error"]["code"], "MOXML_MAX_BUFFER_BYTES")
        self.assertEqual(case["expected"]["error"]["limit_type"], "stream_buffer")
        self.assertIn("hazard/stream-buffer", case["capabilities"])
        self.assertIn("Tracked blockers", self.readme)
        self.assertIn("hazard/stream-buffer", self.readme)
        self.assertIn("MOXML_MAX_BUFFER_BYTES", self.readme)

    def test_readme_mapping_table_covers_engine_moxml_canon(self):
        for needle in [
            "### Engine → moxml → canon limit-name mapping",
            "LEPTRIS_SAX_MAX_DEPTH",
            "LEPTRIS_IL_MAX_DEPTH",
            "max_entity_expansion",
            "max_buffer_bytes",
            "CANON_MAX_PACKAGE_COMPRESSION_RATIO",
            "CANON_MAX_RDFC_ITERATIONS",
        ]:
            self.assertIn(needle, self.readme)

    def test_hazard_family_is_indexed(self):
        index = json.loads((REPO_ROOT / "corpus.json").read_text(encoding="utf-8"))
        family = next(f for f in index["families"] if f["id"] == "hazard")
        self.assertEqual(family["case_count"], len(self.cases))
        self.assertEqual(family["hazard_count"], len(self.cases))
        self.assertEqual(sorted(family["operations"]), ["canonicalize", "parse"])

    def test_corpus_validates(self):
        try:
            import jsonschema  # noqa: F401

            require = True
        except ImportError:
            require = False
        self.assertEqual(runner.validate_corpus(REPO_ROOT, require_schema=require), [])


if __name__ == "__main__":
    unittest.main()
