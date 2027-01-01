#!/usr/bin/env python3
"""Migrate the W3C RDFC-1.0 test suite into the corpus `rdfc10` family
(moxml/conformance#2).

Source: moxml/canon-rs tests/fixtures/rdfc10 (W3C rdf-canon commit
5ffaaa13c0e19a2a2f9e60d0ecd9efaf3edab633): 63 SHA-256 evaluation vectors,
20 issued-identifiers-map vectors, the test074 poison-clique negative
(already present as hazard/rdfc-poison-clique), and the test075 SHA-384
suite files (kept so the suite view is complete; gated by the
spec/rdfc-1.0-sha384 capability because RDFC-1.0 specifies SHA-256).

Existing seed cases (test003, test020, test057, test076,
spec-example-unique-hashes, digest-test003) keep their ids.

Usage:
    python3 tools/migrations/migrate_rdfc10_vectors.py --source DIR --corpus .
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

FAMILY = "rdfc10"
SPEC = {
    "standard": "W3C RDF Dataset Canonicalization 1.0 (RDFC-1.0)",
    "section": "§4 (RDFC-1.0 algorithm)",
    "url": "https://www.w3.org/TR/rdf-canon/",
}
PROVENANCE = {
    "source": "W3C rdf-canon RDFC-1.0 test suite (tests/rdfc10)",
    "url": "https://github.com/w3c/rdf-canon",
    "commit": "5ffaaa13c0e19a2a2f9e60d0ecd9efaf3edab633",
}
LICENSE = "W3C-Test-Suite-License OR W3C-3-Clause-BSD"
CAPS = ["format/nquads", "spec/rdfc-1.0", "operation/canonicalize"]
SKIP = {"test074"}
SHA384_CAP = "spec/rdfc-1.0-sha384"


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
    src = Path(args.source).resolve()
    manifest_path = root / "manifests" / f"{FAMILY}.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    preserved_names = {
        "spec-example-unique-hashes",
        "digest-test003",
        "canonical-nquads-literal-escaping",
        "canonical-nquads-iri-escaping",
    }
    preserved = [
        c for c in manifest["cases"]
        if c["id"].split("/", 1)[1] in preserved_names
    ]

    test_ids = sorted(
        path.name[: -len("-in.nq")] for path in src.glob("test*-in.nq")
    )
    generated = []
    for test in test_ids:
        if test in SKIP:
            continue
        in_bytes = (src / f"{test}-in.nq").read_bytes()
        out_file = src / f"{test}-rdfc10.nq"
        map_file = src / f"{test}-rdfc10map.json"
        if not out_file.is_file():
            continue
        target = root / "vectors" / FAMILY / test
        if target.is_dir():
            shutil.rmtree(target)
        caps = list(CAPS)
        if test == "test075":
            caps.append(SHA384_CAP)
            notes = (
                "W3C RDFC-1.0 evaluation test test075 (SHA-384 variant, upstream "
                "manifest hashAlgorithm=SHA384; out of the SHA-256 RDFC-1.0 contract)"
            )
        else:
            notes = f"W3C RDFC-1.0 evaluation test {test} (-in.nq -> -rdfc10.nq)"
        generated.append({
            "id": f"{FAMILY}/{test}",
            "operation": "canonicalize",
            "spec": SPEC,
            "inputs": {"input": vector(root, test, "input.nq", in_bytes, "application/n-quads")},
            "expected": {"output": vector(root, test, "expected.nq",
                                          out_file.read_bytes(), "application/n-quads")},
            "options": {"format": "nquads"},
            "capabilities": sorted(caps),
            "hazard": False,
            "provenance": dict(PROVENANCE),
            "license": LICENSE,
            "notes": notes,
        })
        if map_file.is_file():
            map_case = f"{test}-identifiers-map"
            target = root / "vectors" / FAMILY / map_case
            if target.is_dir():
                shutil.rmtree(target)
            map_caps = list(CAPS)
            if test == "test075":
                map_caps.append(SHA384_CAP)
                map_notes = (
                    "W3C RDFC-1.0 issued-identifiers-map test test075 "
                    "(SHA-384 variant; out of the SHA-256 contract)"
                )
            else:
                map_notes = f"W3C RDFC-1.0 issued-identifiers-map test {test}"
            generated.append({
                "id": f"{FAMILY}/{map_case}",
                "operation": "canonicalize",
                "spec": {"standard": "W3C RDF Dataset Canonicalization 1.0 (RDFC-1.0)",
                         "section": "§4.4.2 issued identifiers map",
                         "url": "https://www.w3.org/TR/rdf-canon/"},
                "inputs": {"input": vector(root, map_case, "input.nq", in_bytes,
                                           "application/n-quads")},
                "expected": {"output": vector(root, map_case, "expected-map.json",
                                              map_file.read_bytes(), "application/json")},
                "options": {"format": "nquads", "output": "identifiers-map"},
                "capabilities": sorted(map_caps),
                "hazard": False,
                "compare": "json",
                "provenance": dict(PROVENANCE),
                "license": LICENSE,
                "notes": map_notes,
            })

    cases = sorted(generated + preserved, key=lambda c: c["id"])
    manifest["cases"] = cases
    manifest["description"] = (
        "W3C RDF Dataset Canonicalization 1.0 (RDFC-1.0) evaluation vectors "
        "migrated from the shared canon/canon-rs rdfc10 suite "
        "(moxml/conformance#2): 63 SHA-256 evaluation cases, 20 issued-"
        "identifiers-map cases, the Recommendation §4.4.2 example and the "
        "digest seed. test074 (poison clique) is hazard/rdfc-poison-clique. "
        "The test075 evaluation and issued-identifiers-map files (SHA-384 "
        "variant in the upstream suite manifest) are carried so the suite "
        "view is complete and are gated by the spec/rdfc-1.0-sha384 "
        "capability; RDFC-1.0 specifies SHA-256, so SHA-256 implementations "
        "skip them."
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
    print(f"migrated rdfc10: {len(generated)} generated + {len(preserved)} preserved = {len(cases)} cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())
