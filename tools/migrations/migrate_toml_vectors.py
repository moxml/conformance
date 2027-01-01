#!/usr/bin/env python3
"""Create the `toml` family from the cross-runtime TOML canonical-form
rows in the canon conformance corpus (moxml/conformance#2).

Source: moxml/canon-rs tests/fixtures/conformance.json section
`toml_canonical` (12 TOML 1.1 canonical-form rows: 9 canonical outputs,
3 refusal rows).

Usage:
    python3 tools/migrations/migrate_toml_vectors.py --source PATH/conformance.json --corpus .
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

FAMILY = "toml"
SPEC = {
    "standard": "TOML 1.1",
    "section": "canonical form (sorted keys, [table] sections, canonical strings and numbers)",
    "url": "https://toml.io/en/v1.1.0",
}
CAPS = ["format/toml", "spec/toml-1.1", "operation/canonicalize"]
ERROR_CODES = {
    "duplicate-key": "duplicate_key",
    "unterminated-string": "malformed_toml",
    "integer-out-of-range": "malformed_toml",
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def vector(root: Path, case: str, name: str, data: bytes, media: str) -> dict:
    rel = f"vectors/{FAMILY}/{case}/{name}"
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {"path": rel, "sha256": sha(data), "bytes": len(data),
            "media_type": media, "encoding": "base64"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", required=True)
    parser.add_argument("--corpus", default=".")
    args = parser.parse_args(argv)
    root = Path(args.corpus).resolve()
    rows = json.loads(Path(args.source).read_text(encoding="utf-8"))["toml_canonical"]

    target = root / "vectors" / FAMILY
    if target.is_dir():
        shutil.rmtree(target)

    cases = []
    for name, row in rows.items():
        entry = {
            "id": f"{FAMILY}/{name}",
            "operation": "canonicalize",
            "spec": SPEC,
            "inputs": {"input": vector(root, name, "input.toml",
                                       row["input"].encode("utf-8"), "application/toml")},
            "options": {"format": "toml"},
            "capabilities": sorted(CAPS),
            "hazard": False,
            "provenance": {
                "source": f"canon cross-runtime contract vector (conformance.json toml_canonical/{name})",
            },
            "license": "BSD-2-Clause",
        }
        if row.get("error"):
            entry["expected"] = {
                "error": {"kind": "refusal", "code": ERROR_CODES[name]}
            }
            entry["notes"] = "malformed TOML input must be refused"
        else:
            entry["expected"] = {
                "output": vector(root, name, "expected.toml",
                                 row["canonical"].encode("utf-8"), "application/toml")
            }
            if row.get("digest"):
                entry["notes"] = f"canonical digest {row['digest']}"
        cases.append(entry)

    cases.sort(key=lambda c: c["id"])
    manifest = {
        "schema": "moxml-conformance-manifest/1",
        "family": FAMILY,
        "corpus_version": json.loads((root / "corpus.json").read_text(encoding="utf-8"))["version"],
        "title": "TOML 1.1 canonical form",
        "description": (
            "TOML 1.1 canonical-form vectors migrated from the shared "
            "cross-runtime conformance corpus (moxml/conformance#2): 9 "
            "canonical outputs and 3 refusal rows."
        ),
        "spec": SPEC,
        "provenance": {
            "source": "canon cross-runtime contract vectors (conformance.json toml_canonical)",
            "note": "Generated from the published Ruby canon cross-runtime corpus; canon TOML runs on the optional teptris engine.",
        },
        "license": "BSD-2-Clause",
        "cases": cases,
    }
    (root / "manifests" / f"{FAMILY}.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    corpus_path = root / "corpus.json"
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
    corpus["families"] = [f for f in corpus["families"] if f["id"] != FAMILY]
    corpus["families"].append({
        "id": FAMILY,
        "title": manifest["title"],
        "manifest": f"manifests/{FAMILY}.json",
        "case_count": len(cases),
        "hazard_count": 0,
        "operations": ["canonicalize"],
        "spec": SPEC["standard"],
    })
    corpus["families"].sort(key=lambda f: f["id"])
    corpus_path.write_text(json.dumps(corpus, indent=2, ensure_ascii=False) + "\n",
                           encoding="utf-8")
    print(f"created toml family: {len(cases)} cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())
