#!/usr/bin/env python3
"""Create the `jsonld12` family from the expected-pass cases of the vendored
W3C JSON-LD 1.2 draft toRdf delta subset (moxml/conformance#2).

Source: moxml/canon spec/fixtures/jsonld/draft12 (the delta subset vendored
in moxml/canon#529). The subset has 8 draft tests: 3 expected-pass tests
(upstream option ``specVersion: json-ld-1.1``) and 5 tests exercising new
JSON-LD 1.2 features that canon currently ledger-marks as known divergences
(``container_null`` 1, ``graph_container_array`` 4). All 8 tests are
migrated; the 5 new-feature tests require the ``spec/jsonld-1.2``
capability (so JSON-LD 1.1 implementations skip them) and record their
``ledger_family`` in the case notes for the canon fixture view.

Usage:
    python3 tools/migrations/migrate_jsonld12_draft.py \
        --source PATH/spec/fixtures/jsonld/draft12 \
        --corpus .
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

FAMILY = "jsonld12"
SOURCE_SUITE = "W3C JSON-LD 1.2 draft toRdf delta subset (moxml/canon#529)"
LICENSE = "W3C-Software-and-Document-License"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def slug(text: str) -> str:
    cleaned = text.lstrip("#").lower()
    cleaned = re.sub(r"[^a-z0-9._-]+", "-", cleaned).strip("-")
    if not cleaned:
        raise ValueError(f"cannot slug {text!r}")
    return cleaned


def vector(root: Path, case: str, name: str, data: bytes, media: str) -> dict:
    rel = f"vectors/{FAMILY}/{case}/{name}"
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {
        "path": rel,
        "sha256": sha(data),
        "bytes": len(data),
        "media_type": media,
        "encoding": "utf-8",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", required=True)
    parser.add_argument("--corpus", default=".")
    args = parser.parse_args(argv)
    root = Path(args.corpus).resolve()
    source = Path(args.source).resolve()
    manifest_in = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    base_iri = manifest_in["baseIri"]

    target = root / "vectors" / FAMILY
    if target.is_dir():
        shutil.rmtree(target)

    cases = []
    ledgered = []
    for entry in manifest_in["tests"]:
        ledger_family = entry.get("ledger_family")
        if ledger_family:
            ledgered.append((entry["id"], ledger_family))
        case_slug = slug(entry["id"])
        input_rel = entry["input"]
        input_name = Path(input_rel).name
        input_bytes = (source / input_rel).read_bytes()
        expected_bytes = (source / entry["expect"]).read_bytes()
        option = entry.get("option") or {}
        base = option.get("base") or f"{base_iri}{input_rel}"
        notes = []
        if ledger_family:
            notes.append(f"upstream ledger_family: {ledger_family}")
        if option.get("specVersion"):
            notes.append(f"upstream option specVersion: {option['specVersion']}")
        notes.append(f"upstream source: {entry['source']}")
        capabilities = [
            "format/jsonld", "operation/canonicalize",
            "spec/jsonld-1.2" if ledger_family else "spec/jsonld-1.1",
        ]
        cases.append({
            "id": f"{FAMILY}/{case_slug}",
            "operation": "canonicalize",
            "spec": {
                "standard": "W3C JSON-LD 1.2 draft delta subset (toRdf)",
                "section": f"{entry['name']} ({entry['id']})",
                "url": "https://w3c.github.io/json-ld-api/tests/",
            },
            "inputs": {
                "input": vector(root, case_slug, input_name, input_bytes,
                                "application/ld+json"),
            },
            "expected": {
                "output": vector(root, case_slug, "expected.nq",
                                 expected_bytes, "application/n-quads"),
            },
            "options": {"format": "jsonld", "base": base},
            "capabilities": sorted(capabilities),
            "hazard": False,
            "provenance": {
                "source": f"{SOURCE_SUITE}; upstream {entry['source']}",
            },
            "license": LICENSE,
            "notes": "; ".join(notes),
        })

    cases.sort(key=lambda case: case["id"])
    corpus_path = root / "corpus.json"
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
    manifest = {
        "schema": "moxml-conformance-manifest/1",
        "family": FAMILY,
        "corpus_version": corpus["version"],
        "title": "W3C JSON-LD 1.2 draft toRdf delta subset",
        "description": (
            "All 8 tests of the vendored W3C JSON-LD 1.2 draft toRdf delta "
            "subset (moxml/canon#529): 3 expected-pass tests (upstream "
            "specVersion json-ld-1.1) and 5 tests exercising new JSON-LD 1.2 "
            "features (container_null 1, graph_container_array 4; upstream "
            "ledgered canon divergences, tracked in moxml/canon-rs#68 and "
            "the standards-horizon registry). The 5 new-feature tests require "
            "the spec/jsonld-1.2 capability so JSON-LD 1.1 implementations "
            "skip them; their ledger_family is recorded in the case notes for "
            "the canon draft12 fixture view."
        ),
        "spec": {
            "standard": "W3C JSON-LD 1.2 draft toRdf delta subset",
            "section": "toRdf evaluation (expected-pass and gated new-feature cases)",
            "url": "https://w3c.github.io/json-ld-api/tests/",
        },
        "provenance": {
            "source": SOURCE_SUITE,
            "url": "https://github.com/w3c/json-ld-api",
            "note": "vendored in moxml/canon spec/fixtures/jsonld/draft12 (PR #529), retrieved 2026-12-31",
        },
        "license": LICENSE,
        "cases": cases,
    }
    (root / "manifests" / f"{FAMILY}.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    families = {entry["id"]: entry for entry in corpus["families"]}
    families[FAMILY] = {
        "id": FAMILY,
        "title": manifest["title"],
        "manifest": f"manifests/{FAMILY}.json",
        "case_count": len(cases),
        "hazard_count": 0,
        "operations": ["canonicalize"],
        "spec": manifest["spec"]["standard"],
    }
    corpus["families"] = [families[key] for key in sorted(families)]
    corpus_path.write_text(
        json.dumps(corpus, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(
        f"created {FAMILY} family: {len(cases)} cases; "
        f"gated new-feature cases: {ledgered}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
