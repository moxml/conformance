#!/usr/bin/env python3
"""Create the remaining cross-runtime conformance-ledger families and extend
`xml-c14n` from the canon conformance corpus (moxml/conformance#2).

Source: moxml/canon-rs tests/fixtures/conformance.json and
tests/fixtures/html_conformance.json.

Families created or extended:

* `xml-c14n` — extended with the full `xml_c14n`, `xml_excl_c14n` and
  `xml_c14n_subset` cross-runtime matrices (rows already carried by a seed
  case are skipped);
* `digests` — `digests` (whole-document), `digest_stability` and
  `streaming_digests` rows;
* `json-formatter` — `json_formatter` rows;
* `yaml-canon` — `yaml_canon` rows;
* `html-canonical` — `html_conformance.json` `html_canon` rows;
* `equivalence` — `xml_equivalence`, `yaml_equivalence`,
  `json_equivalence` and `html_equivalence` rows as per-profile boolean
  result maps (`verify` operation);
* `diffs` — `json_diffs` and `yaml_diffs` structured difference rows
  (`diff` operation);
* `semantic-diff` — `semantic_diff` rows (`diff` operation, semantic
  algorithm);
* `patch` — `patch_generate`, `patch_apply`, `merge_apply` and
  `merge_generate` rows (RFC 6902 / RFC 5261 / RFC 7396; `patch` and
  `merge` operations).

Usage:
    python3 tools/migrations/migrate_conformance_ledger.py \
        --source PATH/conformance.json \
        --html-source PATH/html_conformance.json \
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

MEDIA = {
    "json": "application/json",
    "xml": "application/xml",
    "yaml": "application/yaml",
    "html": "text/html",
}
EXT = {"json": "json", "xml": "xml", "yaml": "yaml", "html": "html"}

CANON_URL = "https://github.com/moxml/canon"

SPECS = {
    "digest": {
        "standard": "canon canonical digest contract",
        "section": "SHA-256 of the canonical form",
        "url": CANON_URL,
    },
    "json-formatter": {
        "standard": "canon JSON formatter",
        "section": "deterministic pretty-print form (Canon.format_json / digest_json)",
        "url": CANON_URL,
    },
    "yaml-canon": {
        "standard": "canon YAML canonical form",
        "section": "sorted-key YAML canonical serialization (Canon.format_yaml)",
        "url": CANON_URL,
    },
    "html-canonical": {
        "standard": "canon HTML canonical form",
        "section": "HTML5 parse and deterministic serialization (Canon.format_html)",
        "url": CANON_URL,
    },
    "equivalence": {
        "standard": "canon document equivalence",
        "section": "comparison profiles (default, strict, rendered, spec_friendly, content_only, html4, html5)",
        "url": CANON_URL,
    },
    "diffs": {
        "standard": "canon structured diff",
        "section": "comparison profile difference list (path, code, dimension)",
        "url": CANON_URL,
    },
    "semantic-diff": {
        "standard": "canon semantic tree diff",
        "section": "semantic tree diff result (operations, differences, statistics, matches)",
        "url": CANON_URL,
    },
}

XML_SPECS = {
    "c14n": {
        "standard": "W3C Canonical XML 1.1",
        "section": "\u00a72 canonical form (cross-runtime contract matrix)",
        "url": "https://www.w3.org/TR/xml-c14n11/",
    },
    "exclusive": {
        "standard": "W3C Exclusive XML Canonicalization 1.0",
        "section": "\u00a73 exclusive canonical form (cross-runtime contract matrix)",
        "url": "https://www.w3.org/TR/xml-exc-c14n/",
    },
    "subset": {
        "standard": "W3C Canonical XML 1.1",
        "section": "\u00a72.2 (node-set canonicalization with an XPath selection)",
        "url": "https://www.w3.org/TR/xml-c14n11/",
    },
}

XML_ERROR_CODES = {
    ("c14n", "relative-uri-error"): "invalid_namespace_uri",
    ("exclusive", "relative-uri-error"): "invalid_namespace_uri",
    ("exclusive", "relative-uri-subset-error"): "invalid_namespace_uri",
    ("exclusive", "predicate-parse-error"): "invalid_xpath",
    ("exclusive", "predicate-function-error"): "invalid_xpath",
    ("subset", "relative-uri-error"): "invalid_namespace_uri",
}

DIGEST_SPEC_BY_FORMAT = {
    "json": "spec/canon-json-formatter",
    "xml": "spec/c14n-1.1",
    "yaml": "spec/canon-yaml-canonical",
    "html": "spec/canon-html-canonical",
}

NEW_FAMILIES = [
    "digests",
    "json-formatter",
    "yaml-canon",
    "html-canonical",
    "equivalence",
    "diffs",
    "semantic-diff",
    "patch",
]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def slug(text: str) -> str:
    cleaned = text.lower().replace(":", "-")
    cleaned = re.sub(r"[^a-z0-9._-]+", "-", cleaned).strip("-")
    if not cleaned:
        raise ValueError(f"cannot slug {text!r}")
    return cleaned


def vector(root: Path, family: str, case: str, name: str, data: bytes,
           media: str) -> dict:
    rel = f"vectors/{family}/{case}/{name}"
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


def digest_ref(expected: bytes, row_digest: str | None) -> dict | None:
    if not row_digest:
        return None
    if sha(expected) != row_digest:
        return None
    return {"algorithm": "sha-256", "value": row_digest}


def write_manifest(root: Path, family: str, manifest: dict) -> None:
    path = root / "manifests" / f"{family}.json"
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")


def update_corpus_index(root: Path, entries: dict[str, dict]) -> None:
    corpus_path = root / "corpus.json"
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
    families = {entry["id"]: entry for entry in corpus["families"]}
    families.update(entries)
    corpus["families"] = [families[key] for key in sorted(families)]
    corpus_path.write_text(
        json.dumps(corpus, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def family_entry(family: str, title: str, manifest: dict) -> dict:
    operations = sorted({case["operation"] for case in manifest["cases"]})
    return {
        "id": family,
        "title": title,
        "manifest": f"manifests/{family}.json",
        "case_count": len(manifest["cases"]),
        "hazard_count": sum(1 for case in manifest["cases"] if case.get("hazard")),
        "operations": operations,
        "spec": manifest["spec"]["standard"],
    }


def build_new_manifest(root: Path, family: str, title: str, description: str,
                       spec: dict, provenance: dict, cases: list[dict]) -> dict:
    corpus_version = json.loads(
        (root / "corpus.json").read_text(encoding="utf-8")
    )["version"]
    cases = sorted(cases, key=lambda case: case["id"])
    manifest = {
        "schema": "moxml-conformance-manifest/1",
        "family": family,
        "corpus_version": corpus_version,
        "title": title,
        "description": description,
        "spec": spec,
        "provenance": provenance,
        "license": "BSD-2-Clause",
        "cases": cases,
    }
    write_manifest(root, family, manifest)
    return manifest


# ---------------------------------------------------------------------------
# xml-c14n extension
# ---------------------------------------------------------------------------


def extend_xml_c14n(root: Path, ledger: dict) -> list[str]:
    manifest_path = root / "manifests" / "xml-c14n.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    existing = {case["id"]: case for case in manifest["cases"]}

    fingerprints = {}
    for case in manifest["cases"]:
        if case["operation"] != "canonicalize":
            continue
        inp = (root / case["inputs"]["input"]["path"]).read_bytes()
        if "output" in case["expected"]:
            out_sha = sha((root / case["expected"]["output"]["path"]).read_bytes())
        elif "error" in case["expected"]:
            out_sha = None
        else:
            continue
        key = (
            json.dumps(case.get("options", {}), sort_keys=True),
            sha(inp),
            out_sha,
        )
        fingerprints[key] = case["id"]

    sections = [
        ("xml_c14n", "c14n"),
        ("xml_excl_c14n", "exclusive"),
        ("xml_c14n_subset", "subset"),
    ]
    added = []
    skipped = []
    for section, mode in sections:
        for name, row in ledger[section].items():
            options = {
                "format": "xml",
                "mode": mode,
                "with_comments": bool(row.get("with_comments", False)),
            }
            if mode == "exclusive":
                if "inclusive_ns_prefixes" in row:
                    options["inclusive_ns_prefixes"] = row["inclusive_ns_prefixes"]
                if row.get("xpath"):
                    options["xpath"] = row["xpath"]
            elif mode == "subset":
                options["xpath"] = row["xpath"]

            canonical = row.get("canonical")
            if row.get("error"):
                fingerprint = (
                    json.dumps(options, sort_keys=True),
                    sha(row["input"].encode("utf-8")),
                    None,
                )
                if fingerprint in fingerprints:
                    skipped.append((section, name, fingerprints[fingerprint]))
                    continue
                code = XML_ERROR_CODES.get((mode, name))
                if code is None:
                    raise ValueError(f"no refusal code for {section}/{name}")
            else:
                fingerprint = (
                    json.dumps(options, sort_keys=True),
                    sha(row["input"].encode("utf-8")),
                    sha(canonical.encode("utf-8")),
                )
                if fingerprint in fingerprints:
                    skipped.append((section, name, fingerprints[fingerprint]))
                    continue

            case_slug = f"{mode}-{slug(name)}"
            case_id = f"xml-c14n/{case_slug}"
            if case_id in existing:
                raise ValueError(f"case id collision: {case_id}")
            caps = ["format/xml", "operation/canonicalize"]
            if mode == "exclusive":
                caps.append("spec/exc-c14n")
                if row.get("xpath"):
                    caps.append("selection/xpath-subset")
            elif mode == "subset":
                caps.extend(["selection/xpath-subset", "spec/c14n-subset"])
            else:
                caps.append("spec/c14n-1.1")
            # The cross-runtime ledger pins canon's W1.1 comparison-form
            # output (blank-run normalization, document-level comment/PI
            # ordering, exclusive defaults), so an implementation emits
            # those bytes only when it claims spec/canon-c14n-w1.1; a
            # W3C specification-bytes implementation skips the row instead
            # of reporting a spurious failure.
            caps.append("spec/canon-c14n-w1.1")
            entry = {
                "id": case_id,
                "operation": "canonicalize",
                "spec": XML_SPECS[mode],
                "inputs": {
                    "input": vector(root, "xml-c14n", case_slug, "input.xml",
                                    row["input"].encode("utf-8"), "application/xml"),
                },
                "options": options,
                "capabilities": sorted(caps),
                "hazard": False,
                "provenance": {
                    "source": f"canon cross-runtime contract vector (conformance.json {section}/{name})",
                },
                "license": "BSD-2-Clause",
            }
            if row.get("error"):
                entry["expected"] = {
                    "error": {"kind": "refusal", "code": code},
                }
                entry["notes"] = "malformed namespace URI or XPath selection must be refused"
            else:
                expected_bytes = canonical.encode("utf-8")
                expected = {
                    "output": vector(root, "xml-c14n", case_slug, "expected.xml",
                                     expected_bytes, "application/xml"),
                }
                ref = digest_ref(expected_bytes, row.get("digest"))
                if ref:
                    expected["digest"] = ref
                entry["expected"] = expected
            existing[case_id] = entry
            added.append(case_id)

    manifest["cases"] = sorted(existing.values(), key=lambda case: case["id"])
    manifest["description"] = (
        "W3C Canonical XML 1.0/1.1 examples, the canon W1.1 comparison form, "
        "and the complete cross-runtime XML C14N matrix:"
        " canonical, Exclusive C14N and XPath-subset rows migrated from the "
        "canon conformance ledger (moxml/conformance#2). Rows already carried "
        "by a seed case are not duplicated."
    )
    write_manifest(root, "xml-c14n", manifest)
    print(f"xml-c14n: added {len(added)} cases, skipped {len(skipped)} rows already carried by seed cases")
    for section, name, existing_id in skipped:
        print(f"  skipped {section}/{name} -> {existing_id}")
    return manifest


# ---------------------------------------------------------------------------
# digests
# ---------------------------------------------------------------------------


def build_digests(root: Path, ledger: dict) -> dict:
    cases = []
    skipped = []
    duplicate_digest = "xml-c14n/digest-attribute-order"

    def make(case_id_slug: str, fmt: str, source: str, input_bytes: bytes,
             digest: str, options: dict, streaming: bool) -> dict:
        options = dict(options)
        if streaming:
            options["streaming"] = True
        caps = [f"format/{fmt}", "operation/digest"]
        if fmt == "json" and options.get("lane") == "jcs":
            caps.extend(["spec/rfc8785", "spec/oster-ts-1000"])
        else:
            caps.append(DIGEST_SPEC_BY_FORMAT[fmt])
        if streaming:
            caps.append("lane/streaming")
        case_slug = slug(case_id_slug)
        return {
            "id": f"digests/{case_slug}",
            "operation": "digest",
            "spec": SPECS["digest"],
            "inputs": {
                "input": vector(root, "digests", case_slug,
                                f"input.{EXT[fmt]}", input_bytes, MEDIA[fmt]),
            },
            "options": options,
            "expected": {
                "output": vector(root, "digests", case_slug, "expected.sha256",
                                 digest.encode("utf-8"), "text/plain"),
            },
            "compare": "digest",
            "capabilities": sorted(caps),
            "hazard": False,
            "provenance": {
                "source": f"canon cross-runtime contract vector (conformance.json {source})",
            },
            "license": "BSD-2-Clause",
        }

    for name, row in ledger["digests"].items():
        if name == "xml-attribute-order":
            skipped.append((f"digests/{name}", duplicate_digest))
            continue
        fmt = row["format"]
        options = {"format": fmt}
        if row.get("lane"):
            options["lane"] = row["lane"]
        cases.append(make(name, fmt, f"digests/{name}",
                          row["input"].encode("utf-8"), row["digest"],
                          options, False))

    for name, row in ledger["digest_stability"].items():
        fmt = name
        cases.append(make(f"stability-{name}", fmt, f"digest_stability/{name}",
                          row["doc"].encode("utf-8"), row["digest"],
                          {"format": fmt}, False))

    for name, row in ledger["streaming_digests"].items():
        fmt = row["format"]
        options = {"format": fmt}
        if row.get("lane"):
            options["lane"] = row["lane"]
        cases.append(make(f"streaming-{name}", fmt,
                          f"streaming_digests/{name}",
                          row["input"].encode("utf-8"), row["digest"],
                          options, True))

    ids = [case["id"] for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate digest case ids")
    manifest = build_new_manifest(
        root,
        "digests",
        "Cross-format canonical digests (whole-document, stability and streaming lanes)",
        "Cross-runtime canonical digest vectors migrated from the canon "
        "conformance ledger (moxml/conformance#2): 8 whole-document digests, "
        "3 digest-stability pins and 63 streaming-lane digests. The "
        "digests/xml-attribute-order row is carried by "
        "xml-c14n/digest-attribute-order.",
        SPECS["digest"],
        {
            "source": "canon cross-runtime contract vectors (conformance.json digests, digest_stability, streaming_digests)",
            "note": "Digest output is lowercase hex compared with compare=digest; streaming rows run the streaming digest lane (lane/streaming).",
        },
        cases,
    )
    if skipped:
        print(f"digests: skipped {skipped}")
    return manifest


# ---------------------------------------------------------------------------
# json-formatter, yaml-canon, html-canonical
# ---------------------------------------------------------------------------


def build_json_formatter(root: Path, ledger: dict) -> dict:
    cases = []
    for name, row in ledger["json_formatter"].items():
        case_slug = slug(name)
        input_bytes = row["input"].encode("utf-8")
        form_bytes = row["form"].encode("utf-8")
        expected = {
            "output": vector(root, "json-formatter", case_slug, "expected.json",
                             form_bytes, "application/json"),
        }
        ref = digest_ref(form_bytes, row.get("digest"))
        if ref:
            expected["digest"] = ref
        cases.append({
            "id": f"json-formatter/{case_slug}",
            "operation": "canonicalize",
            "spec": SPECS["json-formatter"],
            "inputs": {
                "input": vector(root, "json-formatter", case_slug, "input.json",
                                input_bytes, "application/json"),
            },
            "options": {"format": "json", "lane": "formatter"},
            "expected": expected,
            "capabilities": sorted([
                "format/json", "operation/canonicalize", "spec/canon-json-formatter",
            ]),
            "hazard": False,
            "provenance": {
                "source": f"canon cross-runtime contract vector (conformance.json json_formatter/{name})",
            },
            "license": "BSD-2-Clause",
        })
    return build_new_manifest(
        root,
        "json-formatter",
        "canon JSON pretty-print formatter",
        "Cross-runtime JSON formatter vectors migrated from the canon "
        "conformance ledger (moxml/conformance#2): 13 formatted JSON forms "
        "with their canonical digests.",
        SPECS["json-formatter"],
        {"source": "canon cross-runtime contract vectors (conformance.json json_formatter)"},
        cases,
    )


def build_yaml_canon(root: Path, ledger: dict) -> dict:
    cases = []
    for name, row in ledger["yaml_canon"].items():
        case_slug = slug(name)
        input_bytes = row["input"].encode("utf-8")
        entry = {
            "id": f"yaml-canon/{case_slug}",
            "operation": "canonicalize",
            "spec": SPECS["yaml-canon"],
            "inputs": {
                "input": vector(root, "yaml-canon", case_slug, "input.yaml",
                                input_bytes, "application/yaml"),
            },
            "options": {"format": "yaml"},
            "capabilities": sorted([
                "format/yaml", "operation/canonicalize",
                "spec/canon-yaml-canonical",
            ]),
            "hazard": False,
            "provenance": {
                "source": f"canon cross-runtime contract vector (conformance.json yaml_canon/{name})",
            },
            "license": "BSD-2-Clause",
        }
        if row.get("error"):
            entry["expected"] = {
                "error": {"kind": "refusal", "code": "malformed_yaml"},
            }
            entry["notes"] = "malformed YAML input must be refused"
        else:
            form_bytes = row["form"].encode("utf-8")
            expected = {
                "output": vector(root, "yaml-canon", case_slug, "expected.yaml",
                                 form_bytes, "application/yaml"),
            }
            ref = digest_ref(form_bytes, row.get("digest"))
            if ref:
                expected["digest"] = ref
            entry["expected"] = expected
        cases.append(entry)
    return build_new_manifest(
        root,
        "yaml-canon",
        "canon YAML canonical form",
        "Cross-runtime YAML canonical-form vectors migrated from the canon "
        "conformance ledger (moxml/conformance#2): 17 canonical YAML forms "
        "and 1 refusal row.",
        SPECS["yaml-canon"],
        {"source": "canon cross-runtime contract vectors (conformance.json yaml_canon)"},
        cases,
    )


def build_html_canonical(root: Path, html: dict) -> dict:
    cases = []
    for name, row in html["html_canon"].items():
        case_slug = slug(name)
        cases.append({
            "id": f"html-canonical/{case_slug}",
            "operation": "canonicalize",
            "spec": SPECS["html-canonical"],
            "inputs": {
                "input": vector(root, "html-canonical", case_slug, "input.html",
                                row["input"].encode("utf-8"), "text/html"),
            },
            "options": {"format": "html"},
            "expected": {
                "output": vector(root, "html-canonical", case_slug,
                                 "expected.html", row["form"].encode("utf-8"),
                                 "text/html"),
            },
            "capabilities": sorted([
                "format/html", "operation/canonicalize",
                "spec/canon-html-canonical",
            ]),
            "hazard": False,
            "provenance": {
                "source": f"canon cross-runtime contract vector (html_conformance.json html_canon/{name})",
            },
            "license": "BSD-2-Clause",
        })
    return build_new_manifest(
        root,
        "html-canonical",
        "canon HTML canonical form",
        "Cross-runtime HTML canonical-form vectors migrated from the canon "
        "HTML conformance ledger (moxml/conformance#2): 37 canonical HTML "
        "forms.",
        SPECS["html-canonical"],
        {"source": "canon cross-runtime HTML contract vectors (html_conformance.json html_canon)"},
        cases,
    )


# ---------------------------------------------------------------------------
# equivalence
# ---------------------------------------------------------------------------


def build_equivalence(root: Path, ledger: dict, html: dict) -> dict:
    cases = []
    sources = [
        ("xml_equivalence", "xml", ledger, "conformance.json"),
        ("yaml_equivalence", "yaml", ledger, "conformance.json"),
        ("json_equivalence", "json", ledger, "conformance.json"),
        ("html_equivalence", "html", html, "html_conformance.json"),
    ]
    for section, fmt, data, source_file in sources:
        seen = set()
        for name, row in data[section].items():
            case_slug = f"{fmt}-{slug(name)}"
            if case_slug in seen:
                raise ValueError(f"duplicate equivalence slug {case_slug}")
            seen.add(case_slug)
            results = row["results"]
            expected_bytes = (
                json.dumps(results, indent=2, sort_keys=True, ensure_ascii=False)
                + "\n"
            ).encode("utf-8")
            cases.append({
                "id": f"equivalence/{case_slug}",
                "operation": "verify",
                "spec": SPECS["equivalence"],
                "inputs": {
                    "a": vector(root, "equivalence", case_slug,
                                f"input-a.{EXT[fmt]}", row["a"].encode("utf-8"),
                                MEDIA[fmt]),
                    "b": vector(root, "equivalence", case_slug,
                                f"input-b.{EXT[fmt]}", row["b"].encode("utf-8"),
                                MEDIA[fmt]),
                },
                "options": {
                    "format": fmt,
                    "profiles": sorted(results),
                },
                "expected": {
                    "output": vector(root, "equivalence", case_slug,
                                     "expected.json", expected_bytes,
                                     "application/json"),
                },
                "compare": "json",
                "capabilities": sorted([
                    f"format/{fmt}", "operation/verify", "spec/canon-equivalence",
                ]),
                "hazard": False,
                "provenance": {
                    "source": f"canon cross-runtime contract vector ({source_file} {section}/{name})",
                },
                "license": "BSD-2-Clause",
            })
    return build_new_manifest(
        root,
        "equivalence",
        "Cross-format document equivalence profiles (XML, YAML, JSON, HTML)",
        "Cross-runtime equivalence vectors migrated from the canon conformance "
        "ledger (moxml/conformance#2): 25 XML, 15 YAML, 12 JSON and 17 HTML "
        "pairs, each pinning the boolean result under every named comparison "
        "profile as a JSON result map.",
        SPECS["equivalence"],
        {
            "source": "canon cross-runtime contract vectors (conformance.json xml/yaml/json_equivalence; html_conformance.json html_equivalence)",
            "note": "verify outputs a JSON object mapping each profile name in options.profiles to canon's equivalence result.",
        },
        cases,
    )


# ---------------------------------------------------------------------------
# diffs and semantic-diff
# ---------------------------------------------------------------------------


def build_diffs(root: Path, ledger: dict) -> dict:
    cases = []
    for section, fmt in [("json_diffs", "json"), ("yaml_diffs", "yaml")]:
        for name, row in ledger[section].items():
            case_slug = f"{fmt}-{slug(name)}"
            expected_obj = {
                "equivalent": row["equivalent"],
                "differences": row["differences"],
            }
            expected_bytes = (
                json.dumps(expected_obj, indent=2, sort_keys=True,
                           ensure_ascii=False) + "\n"
            ).encode("utf-8")
            cases.append({
                "id": f"diffs/{case_slug}",
                "operation": "diff",
                "spec": SPECS["diffs"],
                "inputs": {
                    "a": vector(root, "diffs", case_slug,
                                f"input-a.{EXT[fmt]}", row["a"].encode("utf-8"),
                                MEDIA[fmt]),
                    "b": vector(root, "diffs", case_slug,
                                f"input-b.{EXT[fmt]}", row["b"].encode("utf-8"),
                                MEDIA[fmt]),
                },
                "options": {"format": fmt, "profile": row["profile"]},
                "expected": {
                    "output": vector(root, "diffs", case_slug, "expected.json",
                                     expected_bytes, "application/json"),
                },
                "compare": "json",
                "capabilities": sorted([
                    f"format/{fmt}", "operation/diff", "spec/canon-equivalence",
                ]),
                "hazard": False,
                "provenance": {
                    "source": f"canon cross-runtime contract vector (conformance.json {section}/{name})",
                },
                "license": "BSD-2-Clause",
            })
    return build_new_manifest(
        root,
        "diffs",
        "Structured document differences (JSON and YAML comparison profiles)",
        "Cross-runtime structured-diff vectors migrated from the canon "
        "conformance ledger (moxml/conformance#2): 7 JSON and 5 YAML "
        "comparison rows pinning the equivalent flag and the ordered "
        "(path, code, dimension) difference list.",
        SPECS["diffs"],
        {"source": "canon cross-runtime contract vectors (conformance.json json_diffs, yaml_diffs)"},
        cases,
    )


def build_semantic_diff(root: Path, ledger: dict) -> dict:
    cases = []
    for name, row in ledger["semantic_diff"].items():
        fmt = row["format"]
        case_slug = slug(name)
        matches = sorted(row["matches"], key=lambda m: (m["a"], m["b"]))
        expected_obj = {
            "equivalent": row["equivalent"],
            "operations": row["operations"],
            "differences": row["differences"],
            "statistics": row["statistics"],
            "matches": matches,
        }
        expected_bytes = (
            json.dumps(expected_obj, indent=2, sort_keys=True,
                       ensure_ascii=False) + "\n"
        ).encode("utf-8")
        options = {
            "format": fmt,
            "profile": row.get("profile", "default"),
            "algorithm": "semantic",
        }
        if row.get("match"):
            options["match"] = row["match"]
        cases.append({
            "id": f"semantic-diff/{case_slug}",
            "operation": "diff",
            "spec": SPECS["semantic-diff"],
            "inputs": {
                "a": vector(root, "semantic-diff", case_slug,
                            f"input-a.{EXT[fmt]}", row["a"].encode("utf-8"),
                            MEDIA[fmt]),
                "b": vector(root, "semantic-diff", case_slug,
                            f"input-b.{EXT[fmt]}", row["b"].encode("utf-8"),
                            MEDIA[fmt]),
            },
            "options": options,
            "expected": {
                "output": vector(root, "semantic-diff", case_slug,
                                 "expected.json", expected_bytes,
                                 "application/json"),
            },
            "compare": "json",
            "capabilities": sorted([
                f"format/{fmt}", "operation/diff", "spec/canon-equivalence",
            ]),
            "hazard": False,
            "provenance": {
                "source": f"canon cross-runtime contract vector (conformance.json semantic_diff/{name})",
            },
            "license": "BSD-2-Clause",
        })
    return build_new_manifest(
        root,
        "semantic-diff",
        "Semantic tree diff output (operations, differences, statistics, matches)",
        "Cross-runtime semantic tree diff vectors migrated from the canon "
        "conformance ledger (moxml/conformance#2): 40 rows (25 XML, 8 JSON, "
        "6 YAML, 1 HTML) pinning equivalent, operations, differences, "
        "statistics and the sorted match pairs.",
        SPECS["semantic-diff"],
        {
            "source": "canon cross-runtime contract vectors (conformance.json semantic_diff)",
            "note": "matches are sorted by (a, b) before comparison; operation metadata omits null fields.",
        },
        cases,
    )


# ---------------------------------------------------------------------------
# jcs and rdfc10 ledger rows
# ---------------------------------------------------------------------------


def existing_fingerprints(root: Path, manifest: dict) -> set[tuple[str, str | None]]:
    fingerprints = set()
    for case in manifest["cases"]:
        input_refs = case["inputs"]
        if len(input_refs) != 1:
            continue
        inp = (root / next(iter(input_refs.values()))["path"]).read_bytes()
        out = None
        if "output" in case.get("expected", {}):
            out = (root / case["expected"]["output"]["path"]).read_bytes()
        fingerprints.add((sha(inp), sha(out) if out is not None else None))
    return fingerprints


def extend_jcs(root: Path, ledger: dict) -> dict:
    manifest_path = root / "manifests" / "jcs.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    existing_ids = {case["id"] for case in manifest["cases"]}
    fingerprints = existing_fingerprints(root, manifest)
    spec = {
        "standard": "RFC 8785 + OSTERA TS 1000 v1.0",
        "section": "cross-runtime conformance ledger canonical rows",
        "url": "https://pub.ostera.org/jcs/v1.0/",
    }
    added = 0
    skipped = []
    error_codes = {
        "JSON::ParserError": "malformed_json",
        "Canon::Json::JCS::Error": "malformed_json",
    }
    for name, row in ledger["jcs"].items():
        input_bytes = row["input"].encode("utf-8")
        case_slug = slug(name)
        case_id = f"jcs/{case_slug}"
        if row.get("error"):
            if (sha(input_bytes), None) in fingerprints:
                skipped.append(name)
                continue
            if case_id in existing_ids:
                raise ValueError(f"case id collision: {case_id}")
            code = error_codes.get(row["error"], "malformed_json")
            case = {
                "id": case_id,
                "operation": "canonicalize",
                "spec": dict(spec, section=f"cross-runtime conformance ledger refusal (conformance.json jcs/{name})"),
                "inputs": {
                    "input": vector(root, "jcs", case_slug, "input.json",
                                    input_bytes, "application/json"),
                },
                "expected": {
                    "error": {"kind": "refusal", "code": code},
                },
                "options": {"format": "json", "lane": "jcs"},
                "capabilities": sorted([
                    "format/json", "operation/canonicalize",
                    "spec/oster-ts-1000", "spec/rfc8785",
                ]),
                "hazard": False,
                "provenance": {
                    "source": f"canon cross-runtime contract vector (conformance.json jcs/{name})",
                },
                "license": "BSD-2-Clause",
                "notes": f"ledger refusal row (Ruby error {row['error']})",
            }
            manifest["cases"].append(case)
            added += 1
            continue
        output_bytes = row["canonical"].encode("utf-8")
        if (sha(input_bytes), sha(output_bytes)) in fingerprints:
            skipped.append(name)
            continue
        if case_id in existing_ids:
            raise ValueError(f"case id collision: {case_id}")
        case = {
            "id": case_id,
            "operation": "canonicalize",
            "spec": dict(spec, section=f"cross-runtime conformance ledger (conformance.json jcs/{name})"),
            "inputs": {
                "input": vector(root, "jcs", case_slug, "input.json",
                                input_bytes, "application/json"),
            },
            "expected": {
                "output": vector(root, "jcs", case_slug, "expected.json",
                                 output_bytes, "application/json"),
            },
            "options": {"format": "json", "lane": "jcs"},
            "capabilities": sorted([
                "format/json", "operation/canonicalize",
                "spec/oster-ts-1000", "spec/rfc8785",
            ]),
            "hazard": False,
            "provenance": {
                "source": f"canon cross-runtime contract vector (conformance.json jcs/{name})",
            },
            "license": "BSD-2-Clause",
        }
        manifest["cases"].append(case)
        added += 1
    manifest["cases"].sort(key=lambda case: case["id"])
    description = manifest.get("description", "")
    old_note = ("Includes the 10 cross-runtime ledger canonical rows "
                "(moxml/conformance#2); the ledger refusal rows are already "
                "carried by the jcs/refuse-* and hazard cases.")
    note = ("Includes the 10 cross-runtime ledger canonical rows and the "
            "non-duplicate ledger refusal row jcs/astral-keys (malformed_json); "
            "the other 4 ledger refusal rows are carried by the jcs/refuse-* "
            "and hazard cases (moxml/conformance#2).")
    if old_note in description:
        description = description.replace(old_note, note)
    elif note not in description:
        description = (description + " " + note).strip()
    manifest["description"] = description
    write_manifest(root, "jcs", manifest)
    print(f"jcs: added {added} cases, skipped {skipped}")
    return manifest


def extend_rdfc10(root: Path, ledger: dict) -> dict:
    manifest_path = root / "manifests" / "rdfc10.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    existing_ids = {case["id"] for case in manifest["cases"]}
    fingerprints = existing_fingerprints(root, manifest)
    spec = {
        "standard": "W3C RDF Dataset Canonicalization 1.0 (RDFC-1.0)",
        "section": "cross-runtime ledger N-Quads lexical escaping rows",
        "url": "https://www.w3.org/TR/rdf-canon/",
    }
    added = 0
    skipped = []
    for name, row in ledger["rdfc_canonical"].items():
        if row.get("error"):
            skipped.append(name)
            continue
        input_bytes = row["input"].encode("utf-8")
        output_bytes = row["canonical"].encode("utf-8")
        if (sha(input_bytes), sha(output_bytes)) in fingerprints:
            skipped.append(name)
            continue
        case_slug = slug(name)
        case_id = f"rdfc10/{case_slug}"
        if case_id in existing_ids:
            raise ValueError(f"case id collision: {case_id}")
        expected = {
            "output": vector(root, "rdfc10", case_slug, "expected.nq",
                             output_bytes, "application/n-quads"),
        }
        ref = digest_ref(output_bytes, row.get("digest"))
        if ref:
            expected["digest"] = ref
        case = {
            "id": case_id,
            "operation": "canonicalize",
            "spec": dict(spec, section=f"cross-runtime conformance ledger (conformance.json rdfc_canonical/{name})"),
            "inputs": {
                "input": vector(root, "rdfc10", case_slug, "input.nq",
                                input_bytes, "application/n-quads"),
            },
            "expected": expected,
            "options": {"format": "nquads"},
            "capabilities": sorted([
                "format/nquads", "operation/canonicalize", "spec/rdfc-1.0",
            ]),
            "hazard": False,
            "provenance": {
                "source": f"canon cross-runtime contract vector (conformance.json rdfc_canonical/{name})",
            },
            "license": "BSD-2-Clause",
        }
        manifest["cases"].append(case)
        added += 1
    manifest["cases"].sort(key=lambda case: case["id"])
    description = manifest.get("description", "")
    note = ("Includes the two cross-runtime N-Quads lexical-escaping rows "
            "(moxml/conformance#2); the ledger test074 poison-clique row is "
            "carried by hazard/rdfc-poison-clique.")
    if note not in description:
        manifest["description"] = (description + " " + note).strip()
    write_manifest(root, "rdfc10", manifest)
    print(f"rdfc10: added {added} cases, skipped {skipped}")
    return manifest


# ---------------------------------------------------------------------------
# patch (RFC 6902 / RFC 5261 / RFC 7396)
# ---------------------------------------------------------------------------


def build_patch(root: Path, ledger: dict) -> dict:
    section = ledger["patch"]
    cases = []

    json_spec = {
        "standard": "RFC 6902 JSON Patch",
        "section": "patch generation and application over canon canonical forms",
        "url": "https://www.rfc-editor.org/rfc/rfc6902",
    }
    xml_spec = {
        "standard": "RFC 5261 XML Patch",
        "section": "XML patch generation and application (results in canon W1.1 form)",
        "url": "https://www.rfc-editor.org/rfc/rfc5261",
    }
    merge_spec = {
        "standard": "RFC 7396 JSON Merge Patch",
        "section": "merge-patch application and generation over canon canonical forms",
        "url": "https://www.rfc-editor.org/rfc/rfc7396",
    }

    def error_expected(row: dict) -> dict:
        code = ("unrepresentable" if row.get("error_kind") == "unrepresentable"
                else "patch_error")
        return {
            "error": {
                "kind": "refusal",
                "code": code,
                "message_contains": row["error"],
            }
        }

    def text_inputs(case_slug: str, fmt: str, names: dict[str, str]) -> dict:
        return {
            key: vector(root, "patch", case_slug, f"input-{key}.{EXT[fmt]}",
                        value.encode("utf-8"), MEDIA[fmt])
            for key, value in names.items()
        }

    for name, row in section["patch_generate"].items():
        fmt = row["format"]
        case_slug = f"generate-{slug(name)}"
        entry = {
            "id": f"patch/{case_slug}",
            "operation": "patch",
            "spec": xml_spec if fmt == "xml" else json_spec,
            "inputs": text_inputs(case_slug, fmt,
                                  {"from": row["from"], "to": row["to"]}),
            "options": {"format": fmt, "kind": "generate"},
            "capabilities": sorted([
                f"format/{fmt}", "operation/patch",
                "spec/rfc5261" if fmt == "xml" else "spec/rfc6902",
            ]),
            "hazard": False,
            "provenance": {
                "source": f"canon cross-runtime contract vector (conformance.json patch/patch_generate/{name})",
            },
            "license": "BSD-2-Clause",
        }
        if row.get("error"):
            entry["expected"] = error_expected(row)
        elif fmt == "xml":
            entry["expected"] = {
                "output": vector(root, "patch", case_slug, "expected.xml",
                                 row["patch"].encode("utf-8"), "application/xml"),
            }
        else:
            expected_bytes = (
                json.dumps(row["patch"], indent=2, sort_keys=True,
                           ensure_ascii=False) + "\n"
            ).encode("utf-8")
            entry["expected"] = {
                "output": vector(root, "patch", case_slug, "expected.json",
                                 expected_bytes, "application/json"),
            }
            entry["compare"] = "json"
        cases.append(entry)

    for name, row in section["patch_apply"].items():
        fmt = row["format"]
        case_slug = f"apply-{slug(name)}"
        inputs = {
            "document": vector(root, "patch", case_slug,
                               f"input-document.{EXT[fmt]}",
                               row["document"].encode("utf-8"), MEDIA[fmt]),
        }
        patch_value = row["patch"]
        if isinstance(patch_value, str):
            inputs["patch"] = vector(root, "patch", case_slug, "input-patch.xml",
                                     patch_value.encode("utf-8"), "application/xml")
        else:
            inputs["patch"] = vector(
                root, "patch", case_slug, "input-patch.json",
                json.dumps(patch_value, ensure_ascii=False).encode("utf-8"),
                "application/json",
            )
        caps = [f"format/{fmt}", "operation/patch"]
        if fmt == "xml":
            caps.extend(["spec/rfc5261", "spec/canon-c14n-w1.1"])
        else:
            caps.append("spec/rfc6902")
            caps.append("spec/canon-json-formatter" if fmt == "json"
                        else "spec/canon-yaml-canonical")
        entry = {
            "id": f"patch/{case_slug}",
            "operation": "patch",
            "spec": xml_spec if fmt == "xml" else json_spec,
            "inputs": inputs,
            "options": {"format": fmt, "kind": "apply"},
            "capabilities": sorted(caps),
            "hazard": False,
            "provenance": {
                "source": f"canon cross-runtime contract vector (conformance.json patch/patch_apply/{name})",
            },
            "license": "BSD-2-Clause",
        }
        if row.get("error"):
            entry["expected"] = error_expected(row)
        else:
            entry["expected"] = {
                "output": vector(root, "patch", case_slug,
                                 f"expected.{EXT[fmt]}",
                                 row["result"].encode("utf-8"), MEDIA[fmt]),
            }
        cases.append(entry)

    for name, row in section["merge_apply"].items():
        fmt = row["format"]
        case_slug = f"merge-apply-{slug(name)}"
        inputs = {
            "target": vector(root, "patch", case_slug,
                             f"input-target.{EXT[fmt]}",
                             row["target"].encode("utf-8"), MEDIA[fmt]),
            "patch": vector(
                root, "patch", case_slug, "input-patch.json",
                json.dumps(row["patch"], ensure_ascii=False).encode("utf-8"),
                "application/json",
            ),
        }
        caps = [f"format/{fmt}", "operation/merge", "spec/rfc7396"]
        caps.append("spec/canon-json-formatter" if fmt == "json"
                    else "spec/canon-yaml-canonical")
        cases.append({
            "id": f"patch/{case_slug}",
            "operation": "merge",
            "spec": merge_spec,
            "inputs": inputs,
            "options": {"format": fmt, "kind": "merge_patch_apply"},
            "expected": {
                "output": vector(root, "patch", case_slug,
                                 f"expected.{EXT[fmt]}",
                                 row["result"].encode("utf-8"), MEDIA[fmt]),
            },
            "capabilities": sorted(caps),
            "hazard": False,
            "provenance": {
                "source": f"canon cross-runtime contract vector (conformance.json patch/merge_apply/{name})",
            },
            "license": "BSD-2-Clause",
        })

    for name, row in section["merge_generate"].items():
        fmt = row["format"]
        case_slug = f"merge-generate-{slug(name)}"
        entry = {
            "id": f"patch/{case_slug}",
            "operation": "merge",
            "spec": merge_spec,
            "inputs": text_inputs(case_slug, fmt,
                                  {"from": row["from"], "to": row["to"]}),
            "options": {"format": fmt, "kind": "merge_patch_generate"},
            "capabilities": sorted([
                f"format/{fmt}", "operation/merge", "spec/rfc7396",
            ]),
            "hazard": False,
            "provenance": {
                "source": f"canon cross-runtime contract vector (conformance.json patch/merge_generate/{name})",
            },
            "license": "BSD-2-Clause",
        }
        if row.get("error"):
            entry["expected"] = error_expected(row)
        else:
            expected_bytes = (
                json.dumps(row["patch"], indent=2, sort_keys=True,
                           ensure_ascii=False) + "\n"
            ).encode("utf-8")
            entry["expected"] = {
                "output": vector(root, "patch", case_slug, "expected.json",
                                 expected_bytes, "application/json"),
            }
            entry["compare"] = "json"
        cases.append(entry)

    ids = [case["id"] for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate patch case ids")
    return build_new_manifest(
        root,
        "patch",
        "Document patch and merge-patch generation and application (JSON, YAML, XML)",
        "Cross-runtime patch vectors migrated from the canon conformance ledger "
        "(moxml/conformance#2): RFC 6902 JSON Patch over JSON/YAML (patch_generate "
        "33, patch_apply 37), RFC 5261 XML Patch (included in those counts) and "
        "RFC 7396 JSON Merge Patch (merge_apply 12, merge_generate 7); 89 rows.",
        {
            "standard": "RFC 6902 / RFC 7396 / RFC 5261",
            "section": "patch and merge-patch generation and application over canon canonical forms",
            "url": "https://www.rfc-editor.org/rfc/rfc6902",
        },
        {
            "source": "canon cross-runtime contract vectors (conformance.json patch: patch_generate, patch_apply, merge_apply, merge_generate)",
            "note": "Patch outputs for JSON/YAML are compared as JSON; XML patch results are canon W1.1 canonical bytes; refusals are patch_error or unrepresentable with the ledger message substring.",
        },
        cases,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", required=True)
    parser.add_argument("--html-source", required=True)
    parser.add_argument("--corpus", default=".")
    args = parser.parse_args(argv)
    root = Path(args.corpus).resolve()
    ledger = json.loads(Path(args.source).read_text(encoding="utf-8"))
    html = json.loads(Path(args.html_source).read_text(encoding="utf-8"))

    for family in NEW_FAMILIES:
        target = root / "vectors" / family
        if target.is_dir():
            shutil.rmtree(target)

    entries = {}
    xml_manifest = extend_xml_c14n(root, ledger)
    entries["xml-c14n"] = family_entry(
        "xml-c14n",
        "W3C XML Canonicalization 1.0/1.1, Exclusive C14N, subset canonicalization and canon W1.1 comparison form",
        xml_manifest,
    )

    jcs_manifest = extend_jcs(root, ledger)
    entries["jcs"] = family_entry(
        "jcs",
        "JSON Canonicalization Scheme (RFC 8785 / OSTERA TS 1000 v1.0)",
        jcs_manifest,
    )
    rdfc_manifest = extend_rdfc10(root, ledger)
    entries["rdfc10"] = family_entry(
        "rdfc10",
        "W3C RDF Dataset Canonicalization 1.0 (RDFC-1.0)",
        rdfc_manifest,
    )

    builders = [
        ("digests", "Cross-format canonical digests (whole-document, stability and streaming lanes)",
         lambda: build_digests(root, ledger)),
        ("json-formatter", "canon JSON pretty-print formatter",
         lambda: build_json_formatter(root, ledger)),
        ("yaml-canon", "canon YAML canonical form",
         lambda: build_yaml_canon(root, ledger)),
        ("html-canonical", "canon HTML canonical form",
         lambda: build_html_canonical(root, html)),
        ("equivalence", "Cross-format document equivalence profiles (XML, YAML, JSON, HTML)",
         lambda: build_equivalence(root, ledger, html)),
        ("diffs", "Structured document differences (JSON and YAML comparison profiles)",
         lambda: build_diffs(root, ledger)),
        ("semantic-diff", "Semantic tree diff output (operations, differences, statistics, matches)",
         lambda: build_semantic_diff(root, ledger)),
        ("patch", "Document patch and merge-patch generation and application (JSON, YAML, XML)",
         lambda: build_patch(root, ledger)),
    ]
    for family, title, builder in builders:
        manifest = builder()
        entries[family] = family_entry(family, title, manifest)
        print(f"{family}: {len(manifest['cases'])} cases")

    update_corpus_index(root, entries)
    print("corpus index updated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
