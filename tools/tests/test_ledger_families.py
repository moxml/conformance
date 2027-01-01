#!/usr/bin/env python3
"""Tests for the cross-runtime conformance-ledger families migrated by
tools/migrations/migrate_conformance_ledger.py (moxml/conformance#2).

Run from the repository root:
    PYTHONPATH=tools python3 -m unittest discover -s tools/tests -v
"""
import json
import unittest
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def load_manifest(family):
    return json.loads(
        (REPO_ROOT / "manifests" / f"{family}.json").read_text(encoding="utf-8")
    )


def expected_json(case):
    return json.loads(
        (REPO_ROOT / case["expected"]["output"]["path"]).read_text(encoding="utf-8")
    )


class LedgerFamiliesTest(unittest.TestCase):
    def test_xml_c14n_matrix_is_complete(self):
        manifest = load_manifest("xml-c14n")
        cases = manifest["cases"]
        self.assertEqual(len(cases), 180)
        modes = Counter(case["options"].get("mode", "digest") for case in cases)
        self.assertEqual(
            modes, {"exclusive": 71, "c14n": 61, "subset": 47, "digest": 1}
        )
        errors = Counter(
            case["expected"]["error"]["code"]
            for case in cases
            if "error" in case["expected"]
        )
        self.assertEqual(
            errors, {"invalid_namespace_uri": 4, "invalid_xpath": 2}
        )
        # every XPath-selection case declares the selection capability
        xpath_cases = [case for case in cases if case["options"].get("xpath")]
        self.assertEqual(len(xpath_cases), 88)
        for case in xpath_cases:
            self.assertIn("selection/xpath-subset", case["capabilities"], case["id"])
        # the full exclusive and subset matrices are present
        exclusive_ids = {
            case["id"] for case in cases
            if case["options"].get("mode") == "exclusive"
        }
        self.assertIn("xml-c14n/exclusive-merlin-c14n-two-12", exclusive_ids)
        self.assertIn("xml-c14n/exclusive-predicate-function-error", exclusive_ids)
        self.assertIn("xml-c14n/subset-multiple-elements", {
            case["id"] for case in cases if case["options"].get("mode") == "subset"
        })
        # no duplicate seed rows were re-added under another id
        ids = {case["id"] for case in cases}
        self.assertNotIn("xml-c14n/c14n-attribute-order-false", ids)
        self.assertNotIn("xml-c14n/merlin-c14n-two-09", ids)
        self.assertNotIn("xml-c14n/single-element", ids)
        self.assertNotIn("xml-c14n/c14n-namespace-rewrite-false", ids)

    def test_digest_families(self):
        manifest = load_manifest("digests")
        cases = manifest["cases"]
        self.assertEqual(len(cases), 74)
        self.assertTrue(all(case["operation"] == "digest" for case in cases))
        self.assertTrue(all(case.get("compare") == "digest" for case in cases))
        streaming = [case for case in cases if case["options"].get("streaming")]
        stability = [
            case for case in cases
            if case["id"].split("/", 1)[1].startswith("stability-")
        ]
        self.assertEqual(len(streaming), 63)
        self.assertEqual(len(stability), 3)
        self.assertEqual(
            {case["options"]["format"] for case in stability},
            {"xml", "yaml", "json"},
        )
        for case in streaming:
            self.assertIn("lane/streaming", case["capabilities"], case["id"])
        for case in cases:
            if case["options"]["format"] == "json" and case["options"].get("lane") == "jcs":
                self.assertIn("spec/rfc8785", case["capabilities"], case["id"])
            else:
                self.assertTrue(
                    any(cap.startswith("spec/canon-") or cap == "spec/c14n-1.1"
                        for cap in case["capabilities"]),
                    case["id"],
                )
        # the xml-attribute-order digest row stays in xml-c14n only
        self.assertNotIn("digests/xml-attribute-order", {case["id"] for case in cases})
        self.assertIn("digests/streaming-xml-attribute-order", {
            case["id"] for case in cases
        })

    def test_formatter_families(self):
        json_manifest = load_manifest("json-formatter")
        self.assertEqual(len(json_manifest["cases"]), 13)
        for case in json_manifest["cases"]:
            self.assertEqual(case["options"], {"format": "json", "lane": "formatter"})
            self.assertIn("spec/canon-json-formatter", case["capabilities"])

        yaml_manifest = load_manifest("yaml-canon")
        self.assertEqual(len(yaml_manifest["cases"]), 18)
        errors = [case for case in yaml_manifest["cases"] if "error" in case["expected"]]
        self.assertEqual([case["id"] for case in errors], ["yaml-canon/bad-yaml"])
        self.assertEqual(
            errors[0]["expected"]["error"],
            {"kind": "refusal", "code": "malformed_yaml"},
        )
        self.assertEqual(
            len([case for case in yaml_manifest["cases"] if "output" in case["expected"]]),
            17,
        )

        html_manifest = load_manifest("html-canonical")
        self.assertEqual(len(html_manifest["cases"]), 37)
        for case in html_manifest["cases"]:
            self.assertEqual(case["options"], {"format": "html"})
            self.assertIn("spec/canon-html-canonical", case["capabilities"])

    def test_equivalence_family(self):
        manifest = load_manifest("equivalence")
        cases = manifest["cases"]
        self.assertEqual(len(cases), 69)
        self.assertEqual(
            Counter(case["options"]["format"] for case in cases),
            {"xml": 25, "yaml": 15, "json": 12, "html": 17},
        )
        for case in cases:
            self.assertEqual(case["operation"], "verify")
            self.assertEqual(case.get("compare"), "json")
            self.assertIn("spec/canon-equivalence", case["capabilities"])
            profiles = case["options"]["profiles"]
            self.assertEqual(profiles, sorted(profiles))
            result = expected_json(case)
            self.assertEqual(sorted(result), profiles, case["id"])
            self.assertTrue(all(isinstance(v, bool) for v in result.values()))
        html_profiles = {
            tuple(case["options"]["profiles"])
            for case in cases if case["options"]["format"] == "html"
        }
        self.assertEqual(
            html_profiles,
            {("content_only", "default", "html4", "html5", "rendered",
              "spec_friendly", "strict")},
        )

    def test_diffs_family(self):
        manifest = load_manifest("diffs")
        cases = manifest["cases"]
        self.assertEqual(len(cases), 12)
        self.assertEqual(
            Counter(case["options"]["format"] for case in cases),
            {"json": 7, "yaml": 5},
        )
        self.assertEqual(
            Counter(case["options"]["profile"] for case in cases),
            {"default": 10, "strict": 2},
        )
        for case in cases:
            self.assertEqual(case["operation"], "diff")
            self.assertEqual(case.get("compare"), "json")
            self.assertNotIn("algorithm", case["options"])
            self.assertIn("spec/canon-equivalence", case["capabilities"])
            result = expected_json(case)
            self.assertEqual(sorted(result), ["differences", "equivalent"])
            for difference in result["differences"]:
                self.assertEqual(
                    sorted(difference), ["code", "dimension", "path"]
                )

    def test_semantic_diff_family(self):
        manifest = load_manifest("semantic-diff")
        cases = manifest["cases"]
        self.assertEqual(len(cases), 40)
        self.assertEqual(
            Counter(case["options"]["format"] for case in cases),
            {"xml": 25, "json": 8, "yaml": 6, "html": 1},
        )
        self.assertEqual(
            Counter(case["options"]["profile"] for case in cases),
            {"default": 38, "strict": 1, "spec_friendly": 1},
        )
        self.assertEqual(
            sum(1 for case in cases if "match" in case["options"]), 2
        )
        for case in cases:
            self.assertEqual(case["operation"], "diff")
            self.assertEqual(case["options"]["algorithm"], "semantic")
            self.assertEqual(case.get("compare"), "json")
            result = expected_json(case)
            self.assertEqual(
                sorted(result),
                ["differences", "equivalent", "matches", "operations", "statistics"],
            )
            matches = result["matches"]
            self.assertEqual(
                matches, sorted(matches, key=lambda m: (m["a"], m["b"])), case["id"]
            )
            for operation in result["operations"]:
                self.assertNotIn(None, operation.values(), case["id"])


    def test_patch_family(self):
        manifest = load_manifest("patch")
        cases = manifest["cases"]
        self.assertEqual(len(cases), 89)
        self.assertEqual(
            Counter(case["operation"] for case in cases),
            {"patch": 70, "merge": 19},
        )
        self.assertEqual(
            Counter(case["options"]["kind"] for case in cases),
            {"generate": 33, "apply": 37, "merge_patch_apply": 12,
             "merge_patch_generate": 7},
        )
        self.assertEqual(
            Counter(case["options"]["format"] for case in cases),
            {"json": 41, "xml": 33, "yaml": 15},
        )
        errors = Counter(
            case["expected"]["error"]["code"]
            for case in cases if "error" in case["expected"]
        )
        self.assertEqual(errors, {"patch_error": 15, "unrepresentable": 4})
        for case in cases:
            if "error" in case["expected"]:
                error = case["expected"]["error"]
                self.assertEqual(error["kind"], "refusal")
                self.assertTrue(error.get("message_contains"), case["id"])
        xml_apply = next(
            case for case in cases if case["id"] == "patch/apply-xml-apply-positions"
        )
        self.assertIn("spec/canon-c14n-w1.1", xml_apply["capabilities"])
        self.assertEqual(
            (REPO_ROOT / xml_apply["expected"]["output"]["path"]).read_bytes(),
            b"<r><z></z><x></x><b></b><y></y></r>",
        )
        generated_xml = next(
            case for case in cases if case["id"] == "patch/generate-xml-text-replace"
        )
        self.assertNotIn("compare", generated_xml)
        self.assertIn("spec/rfc5261", generated_xml["capabilities"])
        generated_json = next(
            case for case in cases
            if case["id"] == "patch/generate-json-scalar-replace"
        )
        self.assertEqual(generated_json.get("compare"), "json")
        merge_generate = next(
            case for case in cases
            if case["id"] == "patch/merge-generate-json-null-target"
        )
        self.assertEqual(
            merge_generate["expected"]["error"]["code"], "unrepresentable"
        )


    def test_jsonld12_draft_family(self):
        manifest = load_manifest("jsonld12")
        cases = manifest["cases"]
        self.assertEqual(len(cases), 8)
        self.assertEqual(
            [case["id"] for case in cases],
            ["jsonld12/t0135", "jsonld12/t0200", "jsonld12/t0201",
             "jsonld12/t0202", "jsonld12/t0203", "jsonld12/tc039",
             "jsonld12/tc040", "jsonld12/tpr44"],
        )
        pass_ids = {"jsonld12/tc039", "jsonld12/tc040", "jsonld12/tpr44"}
        ledgered = {}
        for case in cases:
            self.assertEqual(case["operation"], "canonicalize")
            self.assertEqual(case["options"]["format"], "jsonld")
            self.assertTrue(
                case["options"]["base"].startswith(
                    "https://w3c.github.io/json-ld-api/tests/toRdf/"
                ),
                case["id"],
            )
            self.assertEqual(case["license"], "W3C-Software-and-Document-License")
            if case["id"] in pass_ids:
                self.assertIn("spec/jsonld-1.1", case["capabilities"])
                self.assertNotIn("spec/jsonld-1.2", case["capabilities"])
            else:
                self.assertIn("spec/jsonld-1.2", case["capabilities"])
                self.assertNotIn("spec/jsonld-1.1", case["capabilities"])
                marker = "upstream ledger_family: "
                self.assertIn(marker, case["notes"])
                ledgered[case["id"]] = case["notes"].split(marker, 1)[1].split("; ", 1)[0]
        self.assertEqual(
            ledgered,
            {
                "jsonld12/t0135": "container_null",
                "jsonld12/t0200": "graph_container_array",
                "jsonld12/t0201": "graph_container_array",
                "jsonld12/t0202": "graph_container_array",
                "jsonld12/t0203": "graph_container_array",
            },
        )
        self.assertIn("All 8 tests", manifest["description"])
        self.assertIn("container_null", manifest["description"])
        self.assertIn("graph_container_array", manifest["description"])
        self.assertIn("spec/jsonld-1.2", manifest["description"])


if __name__ == "__main__":
    unittest.main()
