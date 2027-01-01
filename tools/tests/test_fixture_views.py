#!/usr/bin/env python3
"""Tests for the corpus-derived consumer fixture views (moxml/conformance#2).

Run from the repository root:
    PYTHONPATH=tools python3 -m unittest discover -s tools/tests -v
"""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools"))

import export_fixture_views as views  # noqa: E402

TEMPLATES = REPO_ROOT / "tools" / "fixture_views"


def tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    entries = sorted(
        (p.relative_to(root).as_posix(), p)
        for p in root.rglob("*")
        if p.is_file()
    )
    for rel, path in entries:
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


class JcsViewTest(unittest.TestCase):
    def test_jcs_view_is_complete_and_byte_stable(self):
        payload = views.build_jcs(REPO_ROOT, TEMPLATES)
        self.assertEqual(
            hashlib.sha256(payload).hexdigest(),
            "bbdc9ddaaabb2d0ced4592783ccab7c4e584fc5924ab19f898538e10a7bafd47",
        )
        document = json.loads(payload)
        self.assertEqual(document["schema"], "canon-jcs-vectors/1")
        self.assertEqual(
            len(document["provenance"]["oster_ts_1000"]["pdf_sha512"]), 128
        )
        cases = document["cases"]
        self.assertEqual(len(cases), 80)
        self.assertEqual(len({c["id"] for c in cases}), 80)
        kinds = {}
        for case in cases:
            kinds[case["kind"]] = kinds.get(case["kind"], 0) + 1
            self.assertIn("spec", case)
            self.assertIn("source", case)
        self.assertEqual(
            kinds,
            {
                "canonicalize": 25,
                "canonicalize_number": 30,
                "refuse_number": 4,
                "refuse_json": 15,
                "refuse_bytes": 6,
            },
        )
        self.assertEqual(
            {c["error_kind"] for c in cases if "error_kind" in c},
            {
                "duplicate_key",
                "integer_out_of_range",
                "invalid_utf8",
                "lone_surrogate",
                "non_finite",
            },
        )
        worked = cases[0]
        self.assertEqual(worked["id"], "worked-example")
        self.assertEqual(worked["expected_hex"], worked["expected"].encode().hex())
        self.assertIn("note", worked)
        self.assertTrue(worked["note"].endswith("both publications."))
        # Source ids (the fixture's own identifiers) round-trip intact.
        ids = {c["id"] for c in cases}
        self.assertIn("refuse-invalid-utf8-ff", ids)
        self.assertIn("annex-nan", ids)


class AgentPayloadViewTest(unittest.TestCase):
    def test_agent_payload_view_is_complete_and_byte_stable(self):
        payload = views.build_agent_payload(REPO_ROOT, TEMPLATES)
        self.assertEqual(
            hashlib.sha256(payload).hexdigest(),
            "f9fb700429406289c95fa872902ef5f910588df44fa66bc07dfc95a1e2da10f2",
        )
        document = json.loads(payload)
        self.assertEqual(document["schema"], "canon-agent-payload-vectors/1")
        self.assertEqual(document["provenance"], "PROVENANCE.md")
        sections = [
            "jcs_vectors", "jcs_number_vectors", "jcs_number_text_vectors",
            "jcs_refusals", "jwk_thumbprints", "payloads", "jws_vectors",
            "cbor_vectors", "cbor_refusals",
        ]
        self.assertEqual(list(document.keys())[3:], sections)
        self.assertEqual(
            {name: len(document[name]) for name in sections},
            {
                "jcs_vectors": 5,
                "jcs_number_vectors": 24,
                "jcs_number_text_vectors": 12,
                "jcs_refusals": 15,
                "jwk_thumbprints": 4,
                "payloads": 4,
                "jws_vectors": 4,
                "cbor_vectors": 4,
                "cbor_refusals": 3,
            },
        )
        self.assertEqual(
            [p["kind"] for p in document["payloads"]],
            ["a2a_agent_card", "vernot_envelope", "x402_receipt", "scitt_statement"],
        )
        self.assertTrue(all(p["synthetic"] for p in document["payloads"]))
        self.assertEqual(document["jwk_thumbprints"][0]["id"], "rfc7638-3.1-rsa")
        for entry in document["jws_vectors"]:
            header = views.b64url_decode(entry["signing_input"].split(".", 1)[0])
            self.assertEqual(entry["header_canonical"], header.decode("utf-8"))
            if "payload_canonical" in entry:
                payload_bytes = views.b64url_decode(
                    entry["signing_input"].split(".", 1)[1]
                )
                self.assertEqual(
                    entry["payload_canonical"], payload_bytes.decode("utf-8")
                )
        for entry in document["cbor_vectors"]:
            canonical = bytes.fromhex(entry["canonical_hex"])
            self.assertEqual(entry["sha256"], hashlib.sha256(canonical).hexdigest())
        self.assertEqual(document["jcs_refusals"][0]["input_type"], "json_text")
        self.assertIn(
            "bytes",
            {entry["input_type"] for entry in document["jcs_refusals"]},
        )
        self.assertIn(
            "float",
            {entry["input_type"] for entry in document["jcs_refusals"]},
        )


class Rdfc10ViewTest(unittest.TestCase):
    def test_rdfc10_view_is_complete_and_byte_stable(self):
        outputs = views.build_rdfc10(REPO_ROOT, TEMPLATES)
        self.assertEqual(len(outputs), 153)
        inputs = sorted(k for k in outputs if k.endswith("-in.nq"))
        expected = sorted(k for k in outputs if k.endswith("-rdfc10.nq"))
        maps = sorted(k for k in outputs if k.endswith("-rdfc10map.json"))
        self.assertEqual(len(inputs), 65)
        self.assertEqual(len(expected), 64)
        self.assertEqual(len(maps), 21)
        for name in ("manifest.csv", "LICENCE.md", "PROVENANCE.md"):
            self.assertEqual(
                outputs[name], (TEMPLATES / "rdfc10" / name).read_bytes()
            )
        # test074 is the hazard poison-clique vector and carries no output.
        hazard = views.family_cases(views.load_manifest(REPO_ROOT, "hazard"))
        self.assertEqual(
            outputs["test074-in.nq"],
            views.read_vector(REPO_ROOT, hazard["rdfc-poison-clique"]["inputs"]["input"]),
        )
        self.assertNotIn("test074-rdfc10.nq", outputs)
        self.assertNotIn("test074-rdfc10map.json", outputs)
        # test075 is the SHA-384 suite file; it is present and gated.
        manifest = views.load_manifest(REPO_ROOT, "rdfc10")
        gated = {
            c["id"]: c
            for c in manifest["cases"]
            if "spec/rdfc-1.0-sha384" in c["capabilities"]
        }
        self.assertEqual(
            sorted(gated), ["rdfc10/test075", "rdfc10/test075-identifiers-map"]
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, payload in outputs.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(payload)
            self.assertEqual(
                tree_digest(root),
                "c0ad772fdcd96aee8cb741000244f7f13b253f3fb6ab98843884bb85e42dca80",
            )


class JsonldViewTest(unittest.TestCase):
    def test_jsonld_view_is_complete_and_byte_stable(self):
        outputs = views.build_jsonld(REPO_ROOT, TEMPLATES)
        self.assertEqual(len(outputs), 166)
        manifest = json.loads(outputs["manifest.json"])
        self.assertEqual(manifest["baseIri"], "https://w3c.github.io/json-ld-api/tests/")
        self.assertEqual(len(manifest["tests"]), 78)
        positive = [t for t in manifest["tests"] if "expect" in t]
        negative = [t for t in manifest["tests"] if "expect_error" in t]
        self.assertEqual(len(positive), 64)
        self.assertEqual(len(negative), 14)
        self.assertEqual(len({t["id"] for t in manifest["tests"]}), 78)
        draft = json.loads(outputs["draft12/manifest.json"])
        self.assertEqual(len(draft["tests"]), 8)
        self.assertEqual(
            sorted(
                t["ledger_family"] for t in draft["tests"] if "ledger_family" in t
            ),
            ["container_null"] + ["graph_container_array"] * 4,
        )
        self.assertEqual(
            [t["id"] for t in draft["tests"]],
            ["#t0135", "#t0200", "#t0201", "#t0202", "#t0203",
             "#tc039", "#tc040", "#tpr44"],
        )
        # Derived expected outputs are the corpus canonical N-Quads.
        cases = views.family_cases(views.load_manifest(REPO_ROOT, "jsonld11"))
        for test in manifest["tests"]:
            if "expect" not in test:
                continue
            case = next(
                c for c in cases.values()
                if c["options"]["base"] == manifest["baseIri"] + test["input"]
            )
            self.assertEqual(
                outputs[test["expect"]],
                views.read_vector(REPO_ROOT, case["expected"]["output"]),
                test["id"],
            )
        for url_key in ("c031/c031-context.jsonld", "c031-context.jsonld",
                        "e077-context.jsonld", "e126-context.jsonld"):
            self.assertIn("toRdf/" + url_key, outputs)
        for name in ("LICENSE.md", "PROVENANCE.md"):
            self.assertEqual(outputs[name], (TEMPLATES / "jsonld" / name).read_bytes())
        self.assertEqual(
            hashlib.sha256(outputs["manifest.json"]).hexdigest(),
            "64d8959e3e086ce7ef2c0df362cb3770c30fe5912a32007fd48d67199c5971e2",
        )
        self.assertEqual(
            hashlib.sha256(outputs["draft12/manifest.json"]).hexdigest(),
            "fe3a1994a03ece3c7d6ee430e362b7f79aa5ee5abe05cc2e31f5f8cea89033a4",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, payload in outputs.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(payload)
            self.assertEqual(
                tree_digest(root),
                "ea15c4e7c4af9eec338f9b8c12f72e6a6bf75f57949af2e4e5986f91995f2916",
            )


class CliTest(unittest.TestCase):
    def test_write_then_check_and_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = [
                "--corpus", str(REPO_ROOT),
                "--jcs-file", str(root / "jcs_vectors/vectors.json"),
                "--agent-payload-file", str(root / "agent_payload/vectors.json"),
                "--rdfc10-dir", str(root / "rdfc10"),
                "--jsonld-dir", str(root / "jsonld"),
            ]
            self.assertEqual(views.main(args), 0)
            self.assertEqual(views.main(args + ["--check"]), 0)
            (root / "jsonld/manifest.json").write_text("{}", encoding="utf-8")
            self.assertEqual(views.main(args + ["--check"]), 1)

    def test_requires_a_target(self):
        self.assertEqual(views.main(["--corpus", str(REPO_ROOT)]), 2)


if __name__ == "__main__":
    unittest.main()
