#!/usr/bin/env python3
"""Tests for the consumer conformance pin checker (moxml/conformance#2/#3)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools"))

import check_conformance_pins as check  # noqa: E402


class PinCheckerTest(unittest.TestCase):
    def pins(self, ref="abcdef1234567890abcdef1234567890abcdef12"):
        return {"corpus": {"ref": ref}}

    def test_all_present_and_matching(self):
        class Source:
            def read(self, repo, path):
                return 'CONFORMANCE_REF="${CONFORMANCE_REF:-abcdef1234567890abcdef1234567890abcdef12}"\n'
        findings, skipped = check.check(self.pins(), Source())
        self.assertEqual(findings, [])
        self.assertEqual(skipped, [])

    def test_mismatch_and_missing_pin(self):
        class Source:
            def read(self, repo, path):
                if repo == "moxml/canon-ts":
                    return 'CONFORMANCE_REF="${CONFORMANCE_REF:-0000000000000000000000000000000000000000}"\n'
                if repo == "moxml/canon-py" and path == "scripts/fetch-conformance-corpus.sh":
                    return 'CONFORMANCE_REF="${CONFORMANCE_REF:-0000000000000000000000000000000000000000}"\n'
                if repo == "moxml/canon":
                    return "#!/usr/bin/env bash\n"
                return 'CORPUS_REF="${CORPUS_REF:-abcdef1234567890abcdef1234567890abcdef12}"\n'
        findings, skipped = check.check(self.pins(), Source())
        details = {(f["repo"], f["path"], f["kind"]) for f in findings}
        self.assertIn(("moxml/canon-ts", "scripts/fetch-wasm.sh", "pin"), details)
        self.assertIn(("moxml/canon", "scripts/fetch-parity-matrix.sh", "pin"), details)
        self.assertIn(("moxml/canon", "scripts/fetch-conformance-views.sh", "pin"), details)
        self.assertIn(("moxml/canon", "scripts/fetch-conformance-corpus.sh", "pin"), details)
        self.assertIn(("moxml/canon-py", "scripts/fetch-conformance-corpus.sh", "pin"), details)

    def test_missing_file_is_skipped(self):
        class Source:
            def read(self, repo, path):
                return None
        findings, skipped = check.check(self.pins(), Source())
        self.assertEqual(findings, [])
        self.assertEqual(len(skipped), sum(len(v) for v in check.CONSUMERS.values()))

    def test_cli_local_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for repo, files in check.CONSUMERS.items():
                name = repo.split("/", 1)[1]
                for rel in files:
                    path = root / name / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(
                        'CONFORMANCE_REF="${CONFORMANCE_REF:-deadbeef}"\n',
                        encoding="utf-8",
                    )
            pins = root / "pins.json"
            pins.write_text(json.dumps({"corpus": {"ref": "deadbeef"}}), encoding="utf-8")
            self.assertEqual(
                check.main(["--root", str(root), "--pins", str(pins)]), 0
            )


if __name__ == "__main__":
    unittest.main()
