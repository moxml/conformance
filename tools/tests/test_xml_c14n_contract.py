#!/usr/bin/env python3
"""Contract tests for the XML canonicalization vectors
(moxml/conformance#1/#2): W3C specification bytes vs canon W1.1 comparison
form, and the profile/spec-bytes and selection/xpath-subset capabilities.

Run from the repository root:
    PYTHONPATH=tools python3 -m unittest discover -s tools/tests -v
"""
import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools"))

try:
    from lxml import etree  # noqa: F401

    HAVE_LXML = True
except ImportError:
    HAVE_LXML = False

W3C_33_EXPECTED = (
    b'<doc>\n'
    b'   <e1></e1>\n'
    b'   <e2></e2>\n'
    b'   <e3 id="elem3" name="elem3"></e3>\n'
    b'   <e4 id="elem4" name="elem4"></e4>\n'
    b'   <e5 xmlns="http://example.org" xmlns:a="http://www.w3.org" xmlns:b="http://www.ietf.org" attr="I\'m" attr2="all" b:attr="sorted" a:attr="out"></e5>\n'
    b'   <e6 xmlns:a="http://www.w3.org">\n'
    b'      <e7 xmlns="http://www.ietf.org">\n'
    b'         <e8 xmlns="">\n'
    b'            <e9 xmlns:a="http://www.ietf.org" attr="default"></e9>\n'
    b'         </e8>\n'
    b'      </e7>\n'
    b'   </e6>\n'
    b'</doc>'
)


class XmlC14nContractTest(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads(
            (REPO_ROOT / "manifests/xml-c14n.json").read_text(encoding="utf-8")
        )
        self.cases = {case["id"]: case for case in self.manifest["cases"]}
        self.readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

    def expected_bytes(self, case_id):
        case = self.cases[case_id]
        return (REPO_ROOT / case["expected"]["output"]["path"]).read_bytes()

    def test_w3c_example_3_3_is_the_specification_canonical_form(self):
        case = self.cases["xml-c14n/w3c-example-3-3-start-end-tags"]
        actual = self.expected_bytes("xml-c14n/w3c-example-3-3-start-end-tags")
        self.assertEqual(actual, W3C_33_EXPECTED)
        self.assertIn(b'attr="default"', actual)
        self.assertIn(b"<doc>\n   <e1></e1>", actual)
        self.assertIn("profile/spec-bytes", case["capabilities"])
        self.assertIn("spec/c14n-1.1", case["capabilities"])
        self.assertIn("W3C", case["spec"]["standard"])

    def test_canon_comparison_form_pins_the_normalized_bytes(self):
        case = self.cases["xml-c14n/canon-comparison-start-end-tags"]
        actual = self.expected_bytes("xml-c14n/canon-comparison-start-end-tags")
        self.assertNotIn(b'attr="default"', actual)
        self.assertTrue(actual.startswith(b"<doc><e1></e1>"))
        self.assertIn("spec/canon-c14n-w1.1", case["capabilities"])
        self.assertNotIn("profile/spec-bytes", case["capabilities"])
        self.assertIn("W1.1", case["spec"]["standard"])
        self.assertIn("canon XML canonical form", case["spec"]["standard"])

    def test_w3c_example_3_1_requires_spec_bytes(self):
        case = self.cases["xml-c14n/w3c-example-3-1-pis-comments"]
        self.assertIn("profile/spec-bytes", case["capabilities"])
        actual = self.expected_bytes("xml-c14n/w3c-example-3-1-pis-comments")
        self.assertTrue(actual.endswith(b"<?pi-without-data?>"))
        self.assertNotIn(b"<!-- Comment", actual)

    def test_xpath_selection_cases_require_the_selection_capability(self):
        xpath_cases = [
            cid
            for cid, case in self.cases.items()
            if (case.get("options") or {}).get("xpath")
        ]
        self.assertGreaterEqual(len(xpath_cases), 3)
        for cid in xpath_cases:
            self.assertIn(
                "selection/xpath-subset",
                self.cases[cid]["capabilities"],
                cid,
            )

    def test_readme_documents_the_two_canonical_forms_and_capabilities(self):
        for needle in [
            "profile/spec-bytes",
            "spec/canon-c14n-w1.1",
            "selection/xpath-subset",
            "### XML canonicalization: W3C specification bytes vs canon W1.1",
            "canon-comparison-start-end-tags",
        ]:
            self.assertIn(needle, self.readme)

    def test_index_counts_match_the_manifest(self):
        corpus = json.loads((REPO_ROOT / "corpus.json").read_text(encoding="utf-8"))
        family = next(f for f in corpus["families"] if f["id"] == "xml-c14n")
        self.assertEqual(family["case_count"], len(self.manifest["cases"]))
        self.assertEqual(family["hazard_count"], 0)

    @unittest.skipUnless(HAVE_LXML, "lxml is not installed")
    def test_libxml2_reproduces_the_w3c_example_bytes(self):
        import io

        raw = (
            REPO_ROOT
            / "vectors/xml-c14n/w3c-example-3-3-start-end-tags/input.xml"
        ).read_bytes()
        parser = etree.XMLParser(
            load_dtd=True, attribute_defaults=True, no_network=True, resolve_entities=False
        )
        tree = etree.parse(io.BytesIO(raw), parser)
        self.assertEqual(
            etree.tostring(tree, method="c14n", with_comments=False), W3C_33_EXPECTED
        )


if __name__ == "__main__":
    unittest.main()
