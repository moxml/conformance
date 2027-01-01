#!/usr/bin/env python3
"""Tests for the legacy cross-runtime ledger view exporter
(tools/export_legacy_views.py, moxml/conformance#2).

Run from the repository root:
    PYTHONPATH=tools python3 -m unittest discover -s tools/tests -v
"""
import json
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

import sys

sys.path.insert(0, str(REPO_ROOT / "tools"))

import export_legacy_views as exporter  # noqa: E402


class LegacyViewsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conformance, cls.html = exporter.build_views(REPO_ROOT)

    def test_section_row_counts(self):
        counts = {key: len(value) for key, value in self.conformance.items() if key != "patch"}
        self.assertEqual(counts, {
            "xml_c14n": 60,
            "digest_stability": 3,
            "digests": 9,
            "jcs": 14,
            "json_formatter": 13,
            "yaml_canon": 18,
            "xml_equivalence": 25,
            "yaml_equivalence": 15,
            "json_equivalence": 12,
            "json_diffs": 7,
            "yaml_diffs": 5,
            "xml_excl_c14n": 71,
            "xml_c14n_subset": 47,
            "streaming_digests": 63,
            "semantic_diff": 40,
            "cbor_canonical": 24,
            "rdfc_canonical": 13,
            "toml_canonical": 12,
        })
        self.assertEqual(
            {key: len(value) for key, value in self.conformance["patch"].items()},
            {"patch_generate": 33, "patch_apply": 37, "merge_apply": 12,
             "merge_generate": 7},
        )
        self.assertEqual({key: len(value) for key, value in self.html.items()},
                         {"html_canon": 37, "html_equivalence": 17})

    def test_xml_c14n_rows_and_digests(self):
        row = self.conformance["xml_c14n"]["attribute-order:false"]
        self.assertEqual(row["canonical"], '<r a="1" b="2"></r>')
        self.assertEqual(
            row["digest"],
            "c26e858d13007de4510422bd23a80bd7fd6bababd661a242586896ab2fae7023",
        )
        kept = self.conformance["xml_c14n"]["comment-in-element-kept:true"]
        self.assertNotIn("digest", kept)
        dropped = self.conformance["xml_c14n"]["comment-default:false"]
        self.assertIn("digest", dropped)
        self.assertEqual(self.conformance["xml_c14n"]["w3c-example-3.3"]["digest"],
                         "a0124555a29ba42e6459a55bc392ecf32b0e3c40f3a1506c3c84988d6a60c395")
        self.assertIs(self.conformance["xml_c14n"]["relative-uri-error"]["error"], True)

    def test_jcs_aliases_and_ledger_refusal(self):
        jcs = self.conformance["jcs"]
        self.assertEqual(jcs["rfc8785-example"]["canonical"],
                         '{"literals":[null,true,false],"numbers":[333333333.3333333,1e+30,4.5,0.002,1e-27],"string":"\u20ac$\\u000f\\nA\'B\\"\\\\\\\\\\"/"}')
        self.assertEqual(jcs["astral-keys"]["error"], "JSON::ParserError")
        self.assertEqual(jcs["reject-big-int"]["error"], "Canon::Json::JCS::Error")
        self.assertEqual(jcs["reject-duplicate"]["input"], '{"a":1,"a":2}')
        self.assertEqual(jcs["reject-lone-surrogate"]["error"], "JSON::ParserError")

    def test_digest_and_formatter_sections(self):
        self.assertEqual(
            self.conformance["digest_stability"]["xml"]["digest"],
            "13ede3b15b4c588ac41b7ee4ea5f9653ee1a99ca9ab8b2a71758e7ed44d111ac",
        )
        self.assertEqual(self.conformance["digests"]["xml-attribute-order"]["format"], "xml")
        self.assertEqual(self.conformance["digests"]["json-jcs"]["lane"], "jcs")
        self.assertEqual(len(self.conformance["streaming_digests"]), 63)
        formatter = self.conformance["json_formatter"]["0"]
        self.assertEqual(formatter["form"], '{\n  "a": 1,\n  "b": 2\n}')
        self.assertEqual(formatter["digest"],
                         "c81ded0f93b4c797225630516d7e3e02ada5e65cd20b7e91736767d4496793d3")
        self.assertEqual(self.conformance["yaml_canon"]["bad-yaml"]["error"],
                         "Canon::ValidationError")

    def test_equivalence_diff_and_semantic_rows(self):
        eq = self.conformance["xml_equivalence"]["identical"]
        self.assertEqual(sorted(eq["results"]),
                         ["content_only", "default", "rendered", "spec_friendly", "strict"])
        html_eq = self.html["html_equivalence"]["text-ws"]
        self.assertEqual(sorted(html_eq["results"]),
                         ["content_only", "default", "html4", "html5", "rendered",
                          "spec_friendly", "strict"])
        diff = self.conformance["json_diffs"]["value"]
        self.assertEqual(diff["differences"],
                         [{"path": "key", "code": "unequal_primitives", "dimension": None}])
        semantic = self.conformance["semantic_diff"]["xml-update-text"]
        self.assertEqual(semantic["operations"][0]["type"], "update")
        matches = semantic["matches"]
        self.assertEqual(matches, sorted(matches, key=lambda m: (m["a"], m["b"])))
        self.assertIn("match", self.conformance["semantic_diff"]["xml-comment-ignore"])

    def test_patch_rows(self):
        patch = self.conformance["patch"]
        self.assertEqual(
            patch["merge_generate"]["json-null-target"]["error"],
            "RFC 7396 cannot represent a null value",
        )
        self.assertEqual(patch["merge_generate"]["json-null-target"]["error_kind"],
                         "unrepresentable")
        self.assertEqual(
            patch["patch_apply"]["json-not-array"]["patch"], {"op": "add"}
        )
        self.assertIsInstance(
            patch["patch_apply"]["xml-apply-positions"]["patch"], str
        )
        self.assertEqual(
            patch["patch_apply"]["xml-apply-positions"]["result"],
            "<r><z></z><x></x><b></b><y></y></r>",
        )

    def test_binary_sections(self):
        cbor = self.conformance["cbor_canonical"]["uint-0"]
        self.assertEqual((cbor["input_hex"], cbor["canonical_hex"]),
                         ("00", "00"))
        self.assertEqual(
            cbor["digest"],
            "6e340b9cffb37a989ca544e6bb780a2c78901d3fb33738768511a30617afa01d",
        )
        self.assertIs(self.conformance["rdfc_canonical"]["test074-poison-clique"]["error"],
                      True)
        self.assertEqual(
            self.conformance["rdfc_canonical"]["test003"]["digest"],
            "30184874c972fe137cd54a93b2bfd5d44ce1d4f3cc3783213928ec68a3004bc3",
        )
        self.assertEqual(
            self.conformance["toml_canonical"]["duplicate-key"],
            {"input": "a = 1\na = 2\n", "error": True},
        )

    def test_c14n_fixture_reconstruction(self):
        views = exporter.build_c14n_views(REPO_ROOT)
        self.assertEqual(
            sorted(views),
            [
                "example-3.1-pis-comments.canonical.xml",
                "example-3.1-pis-comments.input.xml",
                "example-3.3-start-end-tags.canonical.xml",
                "example-3.3-start-end-tags.input.xml",
            ],
        )
        canonical_31 = views["example-3.1-pis-comments.canonical.xml"]
        self.assertTrue(canonical_31.endswith(b"<?pi-without-data?>\n"))
        self.assertTrue(
            views["example-3.3-start-end-tags.canonical.xml"].startswith(
                b"<doc><e1></e1><e2></e2>"
            )
        )
        self.assertEqual(
            views["example-3.3-start-end-tags.canonical.xml"],
            (REPO_ROOT / "vectors/xml-c14n/canon-comparison-start-end-tags/expected.xml").read_bytes(),
        )

    def test_check_mode_detects_stale_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            self.assertEqual(
                exporter.main(["--corpus", str(REPO_ROOT), "--out-dir", str(out_dir)]), 0
            )
            self.assertEqual(
                exporter.main(["--corpus", str(REPO_ROOT), "--out-dir", str(out_dir),
                               "--check"]), 0
            )
            target = out_dir / "conformance.json"
            data = json.loads(target.read_text(encoding="utf-8"))
            data["jcs"]["rfc8785-example"]["canonical"] = "tampered"
            target.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(
                exporter.main(["--corpus", str(REPO_ROOT), "--out-dir", str(out_dir),
                               "--check"]), 1
            )


if __name__ == "__main__":
    unittest.main()
