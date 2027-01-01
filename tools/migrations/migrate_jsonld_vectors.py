#!/usr/bin/env python3
"""Migrate the W3C JSON-LD 1.1 toRdf evaluation subset into the corpus
`jsonld11` family (moxml/conformance#2).

Source: moxml/canon-rs tests/fixtures/jsonld (curated W3C json-ld-api
toRdf subset, commit fd4f7eb41f679fb73a54923143c473c3a1d06093): 78 tests
(64 positive, 14 negative), with the four offline context documents
supplied as `context:<url>` inputs. Expected outputs are the RDFC-1.0
canonical N-Quads of the suite's expected `.nq` files.

Existing seed cases (t0001, t0003, t0006, te01-keyword-redefinition) keep
their ids.

Usage:
    python3 tools/migrations/migrate_jsonld_vectors.py --source DIR --corpus .
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

FAMILY = "jsonld11"
BASE_IRI = "https://w3c.github.io/json-ld-api/tests/"
PROVENANCE = {
    "source": "W3C json-ld-api toRdf evaluation test suite subset",
    "url": "https://github.com/w3c/json-ld-api",
    "commit": "fd4f7eb41f679fb73a54923143c473c3a1d06093",
}
LICENSE = "W3C-Test-Suite-License OR W3C-3-Clause-BSD"
CAPS = ["format/jsonld", "spec/jsonld-1.1", "spec/rdfc-1.0", "operation/canonicalize"]
SEED_NAMES = {
    "#t0001": "t0001",
    "#t0003": "t0003",
    "#t0006": "t0006",
    "#ter01": "te01-keyword-redefinition",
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


def rdfc_canonicalize_many(texts: list[str]) -> list[str]:
    script = (
        'require "canon"; require "json"; '
        "data = JSON.parse(STDIN.read); "
        "out = data.map { |t| Canon::Rdfc.canonicalize(t) }; "
        "$stdout.write(JSON.generate(out))"
    )
    proc = subprocess.run(
        ["ruby", "-e", script],
        input=json.dumps(texts),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", required=True)
    parser.add_argument("--corpus", default=".")
    args = parser.parse_args(argv)
    root = Path(args.corpus).resolve()
    src = Path(args.source).resolve()
    suite = json.loads((src / "manifest.json").read_text(encoding="utf-8"))
    tests = suite["tests"]

    context_files = sorted(src.rglob("*context*.jsonld"))
    contexts = [
        (
            BASE_IRI + path.relative_to(src).as_posix(),
            path.read_bytes(),
            path.relative_to(src).as_posix().replace("/", "__"),
        )
        for path in context_files
    ]

    positives = [t for t in tests if "expect" in t]
    expected_raw = [(src / t["expect"]).read_text(encoding="utf-8") for t in positives]
    canonical_expected = rdfc_canonicalize_many(expected_raw)
    canonical_by_test = {
        t["id"]: text for t, text in zip(positives, canonical_expected)
    }

    manifest_path = root / "manifests" / f"{FAMILY}.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    generated_names = []
    for test in tests:
        name = SEED_NAMES.get(test["id"], test["id"].lstrip("#"))
        generated_names.append(name)
    if len(generated_names) != len(set(generated_names)):
        print("error: duplicate jsonld11 case names", file=sys.stderr)
        return 1
    for name in generated_names:
        target = root / "vectors" / FAMILY / name
        if target.is_dir():
            shutil.rmtree(target)

    generated = []
    for test in tests:
        name = SEED_NAMES.get(test["id"], test["id"].lstrip("#"))
        input_path = src / test["input"]
        inputs = {
            "input": vector(root, name, input_path.name, input_path.read_bytes(),
                            "application/ld+json")
        }
        for url, raw, filename in contexts:
            inputs[f"context:{url}"] = vector(root, name, filename, raw,
                                              "application/ld+json")
        option = test.get("option") or {}
        options = {"format": "jsonld", "base": BASE_IRI + test["input"]}
        if option.get("rdfDirection"):
            options["rdfDirection"] = option["rdfDirection"]
        if option.get("expandContext"):
            ctx_path = src / option["expandContext"]
            ctx_name = ctx_path.relative_to(src).as_posix().replace("/", "__")
            inputs["expand_context"] = vector(root, name, ctx_name,
                                              ctx_path.read_bytes(), "application/ld+json")
        if "expect" in test:
            expected = {"output": vector(root, name, "expected.nq",
                                          canonical_by_test[test["id"]].encode("utf-8"),
                                          "application/n-quads")}
            normalization = "expected output stored as its RDFC-1.0 canonical N-Quads form"
            notes = f"W3C json-ld-api toRdf evaluation test {test['id']} ({test.get('name', '')})"
        else:
            expected = {"error": {"kind": "refusal", "code": "jsonld_error"}}
            normalization = None
            notes = (f"W3C json-ld-api toRdf negative test {test['id']} "
                     f"({test.get('name', '')}; expect_error: {test.get('expect_error', '')})")
        entry = {
            "id": f"{FAMILY}/{name}",
            "operation": "canonicalize",
            "spec": {"standard": "W3C JSON-LD 1.1 Processing Algorithms and API; W3C RDFC-1.0",
                     "section": f"§8.1 toRdf ({test.get('name', '')})",
                     "url": "https://www.w3.org/TR/json-ld11-api/"},
            "inputs": inputs,
            "expected": expected,
            "options": options,
            "capabilities": sorted(CAPS),
            "hazard": False,
            "provenance": dict(PROVENANCE),
            "license": LICENSE,
            "notes": notes[:400],
        }
        if normalization:
            entry["normalization"] = normalization
        generated.append(entry)

    cases = sorted(generated, key=lambda c: c["id"])
    manifest["cases"] = cases
    manifest["description"] = (
        "W3C JSON-LD 1.1 toRdf evaluation subset (78 tests: 64 positive, 14 "
        "negative) migrated from the shared canon/canon-rs jsonld fixture "
        "(moxml/conformance#2), with the offline context documents supplied "
        "as context:<url> inputs; expected outputs are RDFC-1.0 canonical "
        "N-Quads."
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
    print(f"migrated jsonld11: {len(cases)} cases ({len(positives)} positive, "
          f"{len(tests) - len(positives)} negative), {len(contexts)} context documents")
    return 0


if __name__ == "__main__":
    sys.exit(main())
