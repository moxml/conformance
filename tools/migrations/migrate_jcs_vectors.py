#!/usr/bin/env python3
"""Migrate the shared JCS conformance vector file (RFC 8785 / OSTERA TS
1000) into the corpus `jcs` family (moxml/conformance#2).

Source: moxml/canon-rs tests/fixtures/jcs_vectors/vectors.json (byte-identical
to moxml/canon spec/fixtures/jcs_vectors/vectors.json, schema
`canon-jcs-vectors/1`, 80 cases).

The 12 existing seed cases (moxml/conformance#1) are re-emitted under the
same ids so downstream pins are unchanged; the remaining 68 cases are added.
The digest seed case `jcs/digest-worked-example` is preserved.

Usage:
    python3 tools/migrations/migrate_jcs_vectors.py --source PATH/vectors.json --corpus .
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

FAMILY = "jcs"
JCS_CAPS = ["format/json", "spec/rfc8785", "spec/oster-ts-1000"]

# Source vector id -> existing corpus case id (moxml/conformance#1 seeds).
SEED_IDS = {
    "worked-example": "worked-example",
    "property-sorting": "property-sorting",
    "utf16-astral-before-fffd": "utf16-astral-before-fffd",
    "annex-zero": "annex-zero",
    "annex-minus-zero": "annex-minus-zero",
    "annex-max-pos-int": "annex-max-pos-int",
    "refuse-duplicate-key": "refuse-duplicate-key",
    "refuse-lone-high-surrogate": "refuse-lone-high-surrogate",
    "refuse-nonfinite-overflow": "refuse-nonfinite-overflow",
    "refuse-integer-beyond-double": "refuse-integer-beyond-double",
    "refuse-invalid-utf8-ff": "refuse-invalid-utf8",
    "annex-nan": "refuse-number-nan",
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_vector(root: Path, case: str, name: str, data: bytes, media: str) -> dict:
    rel = f"vectors/{FAMILY}/{case}/{name}"
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {"path": rel, "sha256": sha(data), "bytes": len(data),
            "media_type": media, "encoding": "base64"}


def convert_case(root: Path, vector: dict) -> dict:
    src_id = vector["id"]
    case = SEED_IDS.get(src_id, src_id)
    kind = vector["kind"]
    spec = {"standard": vector.get("spec", "RFC 8785 + OSTERA TS 1000 v1.0"),
            "section": vector.get("source", kind)}
    provenance = {"source": f"moxml JCS conformance vectors ({src_id})"}
    note_parts = []
    if vector.get("source"):
        note_parts.append(vector["source"])
    if vector.get("note"):
        note_parts.append(vector["note"])
    if vector.get("expected_hex"):
        note_parts.append(f"expected_hex {vector['expected_hex']}")
    if note_parts:
        provenance["note"] = "; ".join(note_parts)[:400]
    caps = list(JCS_CAPS) + ["operation/canonicalize"]

    if kind == "canonicalize":
        inputs = {"input": write_vector(root, case, "input.json",
                                        vector["input"].encode("utf-8"),
                                        "application/json")}
        expected = {"output": write_vector(root, case, "expected.json",
                                            vector["expected"].encode("utf-8"),
                                            "application/json")}
        options = {"format": "json", "lane": "jcs"}
        entry_extra = {}
    elif kind == "canonicalize_number":
        inputs = {"input": write_vector(root, case, "input.bits",
                                        bytes.fromhex(vector["bits"]),
                                        "application/octet-stream")}
        expected = {"output": write_vector(root, case, "expected.json",
                                            vector["expected"].encode("utf-8"),
                                            "application/json")}
        options = {"format": "json", "lane": "jcs", "input_kind": "ieee754-double-bits"}
        entry_extra = {"normalization": "input.bits is the big-endian IEEE 754 binary64 bit pattern; the canonical output is its ECMA-262 Number::toString serialization"}
    elif kind == "refuse_json":
        inputs = {"input": write_vector(root, case, "input.json",
                                        vector["input"].encode("utf-8"),
                                        "application/json")}
        expected = {"error": {"kind": "refusal", "code": vector["error_kind"]}}
        options = {"format": "json", "lane": "jcs"}
        entry_extra = {}
    elif kind == "refuse_bytes":
        inputs = {"input": write_vector(root, case, "input.json",
                                        bytes.fromhex(vector["input_hex"]),
                                        "application/json")}
        expected = {"error": {"kind": "refusal", "code": vector["error_kind"]}}
        options = {"format": "json", "lane": "jcs"}
        entry_extra = {}
    elif kind == "refuse_number":
        inputs = {"input": write_vector(root, case, "input.bits",
                                        bytes.fromhex(vector["bits"]),
                                        "application/octet-stream")}
        expected = {"error": {"kind": "refusal", "code": vector["error_kind"]}}
        options = {"format": "json", "lane": "jcs", "input_kind": "ieee754-double-bits"}
        entry_extra = {"normalization": "input.bits is a big-endian IEEE 754 binary64 bit pattern; NaN and Infinity must be refused"}
    else:
        raise ValueError(f"unknown JCS vector kind {kind!r} for {src_id}")

    entry = {
        "id": f"{FAMILY}/{case}",
        "operation": "canonicalize",
        "spec": spec,
        "inputs": inputs,
        "expected": expected,
        "options": options,
        "capabilities": sorted(set(caps)),
        "hazard": False,
        "provenance": provenance,
        "license": "BSD-2-Clause",
        "notes": f"source kind: {kind}",
    }
    entry.update(entry_extra)
    return entry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", required=True,
                        help="path to canon-rs tests/fixtures/jcs_vectors/vectors.json")
    parser.add_argument("--corpus", default=".", help="corpus root")
    args = parser.parse_args(argv)
    root = Path(args.corpus).resolve()
    vectors = json.loads(Path(args.source).read_text(encoding="utf-8"))
    if vectors.get("schema") != "canon-jcs-vectors/1":
        print(f"unexpected vector schema {vectors.get('schema')!r}", file=sys.stderr)
        return 1

    manifest_path = root / "manifests" / f"{FAMILY}.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    preserved = [c for c in manifest["cases"] if c["id"] == "jcs/digest-worked-example"]
    if len(preserved) != 1:
        print("error: jcs/digest-worked-example seed case missing", file=sys.stderr)
        return 1

    migrating_names = {SEED_IDS.get(v["id"], v["id"]) for v in vectors["cases"]}
    # Remove stale vector directories for the migrated cases before rewriting.
    for case_name in migrating_names:
        target = root / "vectors" / FAMILY / case_name
        if target.is_dir():
            shutil.rmtree(target)
    generated = [convert_case(root, vector) for vector in vectors["cases"]]

    cases = sorted(generated + preserved, key=lambda c: c["id"])
    ids = [c["id"] for c in cases]
    if len(ids) != len(set(ids)):
        print("error: duplicate jcs case ids after migration", file=sys.stderr)
        return 1
    manifest["cases"] = cases
    manifest["description"] = (
        "JSON Canonicalization Scheme vectors (RFC 8785 + OSTERA TS 1000 "
        "v1.0) migrated from the shared canon/canon-rs jcs_vectors fixture "
        "file (moxml/conformance#2)."
    )
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                             encoding="utf-8")

    corpus_path = root / "corpus.json"
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
    for family in corpus["families"]:
        if family["id"] == FAMILY:
            family["case_count"] = len(cases)
            family["hazard_count"] = sum(1 for c in cases if c["hazard"])
            family["operations"] = sorted({c["operation"] for c in cases})
    corpus_path.write_text(json.dumps(corpus, indent=2, ensure_ascii=False) + "\n",
                           encoding="utf-8")
    print(f"migrated {len(vectors['cases'])} JCS vectors; jcs family now {len(cases)} cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())
