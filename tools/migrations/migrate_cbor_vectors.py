#!/usr/bin/env python3
"""Migrate the cross-runtime CBOR deterministic-encoding rows from the
canon conformance corpus into the corpus `cbor` family
(moxml/conformance#2).

Source: moxml/canon-rs tests/fixtures/conformance.json section
`cbor_canonical` (24 RFC 8949 §4.2.1 rows). Existing seed cases keep their
ids; `cbor/digest-map-ab` is preserved.

Usage:
    python3 tools/migrations/migrate_cbor_vectors.py --source PATH/conformance.json --corpus .
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

FAMILY = "cbor"
SPEC = {
    "standard": "RFC 8949 (CBOR)",
    "section": "§4.2.1 (Core Deterministic Encoding Requirements)",
    "url": "https://www.rfc-editor.org/rfc/rfc8949.html#name-core-deterministic-encoding",
}
CAPS = ["format/cbor", "spec/rfc8949", "operation/canonicalize"]
NORMALIZING = {"map-ordering-rfc-4-2-1", "nonpreferred-uint-23", "indefinite-map",
               "float-nan", "map-key-order"}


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
    rows = json.loads(Path(args.source).read_text(encoding="utf-8"))["cbor_canonical"]
    manifest_path = root / "manifests" / f"{FAMILY}.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    preserved = [c for c in manifest["cases"] if c["id"] == "cbor/digest-map-ab"]
    if len(preserved) != 1:
        print("error: cbor/digest-map-ab seed missing", file=sys.stderr)
        return 1

    for name in rows:
        target = root / "vectors" / FAMILY / name
        if target.is_dir():
            shutil.rmtree(target)

    generated = []
    for name, row in rows.items():
        is_appendix = name not in NORMALIZING and name not in ("map-ordering-rfc-4-2-1",)
        provenance = {
            "source": ("RFC 8949 Appendix A vector; canon contract vector "
                       f"(conformance.json cbor_canonical/{name})"
                       if name not in ("map-ordering-rfc-4-2-1", "nonpreferred-uint-23",
                                       "indefinite-map", "map-key-order", "float-nan")
                       else "RFC 8949 §4.2.1 normalization vector; canon contract vector "
                            f"(conformance.json cbor_canonical/{name})"),
            "note": f"input_hex {row['input_hex']}; canonical_hex {row['canonical_hex']}; digest {row['digest']}",
        }
        entry = {
            "id": f"{FAMILY}/{name}",
            "operation": "canonicalize",
            "spec": SPEC,
            "inputs": {"input": vector(root, name, "input.cbor",
                                       bytes.fromhex(row["input_hex"]), "application/cbor")},
            "expected": {"output": vector(root, name, "expected.cbor",
                                          bytes.fromhex(row["canonical_hex"]),
                                          "application/cbor")},
            "options": {"format": "cbor"},
            "capabilities": sorted(CAPS),
            "hazard": False,
            "provenance": provenance,
            "license": "BSD-2-Clause",
        }
        if name in NORMALIZING:
            entry["normalization"] = (
                "non-preferred encodings (indefinite lengths, non-shortest "
                "integer/length arguments, non-preferred floats) normalize to "
                "the deterministic encoding"
            )
        generated.append(entry)

    cases = sorted(generated + preserved, key=lambda c: c["id"])
    manifest["cases"] = cases
    manifest["description"] = (
        "RFC 8949 §4.2 deterministic CBOR vectors migrated from the shared "
        "cross-runtime conformance corpus (moxml/conformance#2): 24 canonical "
        "encoding rows plus the canonical digest seed."
    )
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                             encoding="utf-8")
    corpus_path = root / "corpus.json"
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
    for family in corpus["families"]:
        if family["id"] == FAMILY:
            family["case_count"] = len(cases)
            family["operations"] = sorted({c["operation"] for c in cases})
    corpus_path.write_text(json.dumps(corpus, indent=2, ensure_ascii=False) + "\n",
                           encoding="utf-8")
    print(f"migrated cbor: {len(generated)} rows + digest seed = {len(cases)} cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())
