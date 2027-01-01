#!/usr/bin/env python3
"""Render consumer fixture views from the conformance corpus
(moxml/conformance#2).

The corpus families jcs, signing-preimages, rdfc10 and jsonld11/jsonld12
are the single source of truth for the vendored fixture snapshots that
moxml/canon and moxml/canon-rs tests read:

* ``jcs_vectors/vectors.json``      <- jcs family
* ``agent_payload/vectors.json``    <- signing-preimages family
* ``rdfc10/``                       <- rdfc10 family (+ hazard/rdfc-poison-clique)
* ``jsonld/``                       <- jsonld11 + jsonld12 families

Vector bytes always come from the corpus ``vectors/`` files. Static suite
metadata that is not vector content (wrapper schema/provenance, original
suite ordering, W3C suite licence/provenance documents and suite
manifests) lives under ``tools/fixture_views/`` and is referenced by the
exporter::

    tools/fixture_views/jcs.json            # jcs wrapper metadata + order
    tools/fixture_views/agent_payload.json  # agent-payload wrapper + section order
    tools/fixture_views/jsonld.json         # jsonld suite metadata + test order
    tools/fixture_views/rdfc10/             # manifest.csv, LICENCE.md, PROVENANCE.md
    tools/fixture_views/jsonld/             # LICENSE.md, PROVENANCE.md

Normalization note: the jsonld11 expected ``-out.nq`` files written by
this exporter are the RDFC-1.0 canonical N-Quads stored in the corpus,
while the original vendored suite files were not always canonical. The
consumer tests canonicalize the expected file before comparing, so the
derived view is behaviourally identical (RDFC-1.0 canonicalization is
idempotent and preserves the dataset). Every other emitted vector file is
byte-for-byte identical to the migration source.

Usage:
    export_fixture_views.py --corpus . --jcs-file PATH
    export_fixture_views.py --corpus . --agent-payload-file PATH
    export_fixture_views.py --corpus . --rdfc10-dir DIR --jsonld-dir DIR
    export_fixture_views.py --corpus . --jcs-file PATH --check
"""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import json
import math
import re
import struct
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TEMPLATES_REL = Path("tools") / "fixture_views"

JCS_SOURCE_RE = re.compile(r"^moxml JCS conformance vectors \(([^)]+)\)$")
JSONLD_NOTE_RE = re.compile(
    r"^W3C json-ld-api toRdf (evaluation|negative) test (#\S+) \((.*)\)$"
)
NEGATIVE_NOTE_RE = re.compile(r"^(.*); expect_error: (.*)$")
JSONLD12_NOTE_SOURCE_RE = re.compile(r"^W3C JSON-LD 1.2 draft toRdf delta subset")
JSONLD12_SECTION_RE = re.compile(r"^(.*) \((#\S+)\)$")
UPSTREAM_OPTION_RE = re.compile(r"upstream option specVersion: ([^;]+)")
UPSTREAM_LEDGER_RE = re.compile(r"upstream ledger_family: ([^;]+)")


def load_manifest(root: Path, family: str) -> dict:
    return json.loads(
        (root / "manifests" / f"{family}.json").read_text(encoding="utf-8")
    )


def load_template(templates: Path, name: str) -> dict:
    return json.loads((templates / name).read_text(encoding="utf-8"))


def read_vector(root: Path, ref: dict) -> bytes:
    data = (root / ref["path"]).read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if ref.get("sha256") and actual != ref["sha256"]:
        raise ValueError(f"vector digest mismatch for {ref['path']}: {actual}")
    return data


def dump_json(data) -> bytes:
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def family_cases(manifest: dict) -> dict[str, dict]:
    prefix = manifest["family"] + "/"
    return {case["id"][len(prefix):]: case for case in manifest["cases"]}


# ---------------------------------------------------------------------------
# jcs_vectors/vectors.json
# ---------------------------------------------------------------------------


def build_jcs(root: Path, templates: Path) -> bytes:
    template = load_template(templates, "jcs.json")
    manifest = load_manifest(root, "jcs")
    by_source: dict[str, dict] = {}
    for case in manifest["cases"]:
        match = JCS_SOURCE_RE.match(case["provenance"]["source"])
        if match:
            by_source[match.group(1)] = case
    cases = []
    for source_id in template["order"]:
        case = by_source.get(source_id)
        if case is None:
            raise ValueError(f"jcs vector {source_id!r} missing from corpus")
        kind = case["notes"].removeprefix("source kind: ")
        spec = case["spec"]["standard"]
        source = case["spec"]["section"]
        provenance_note = case["provenance"].get("note", "")
        rest = ""
        has_expected_hex = False
        if provenance_note and provenance_note != source:
            prefix = source + "; "
            if not provenance_note.startswith(prefix):
                raise ValueError(
                    f"jcs/{case['id']}: provenance.note does not start with source"
                )
            rest = provenance_note[len(prefix):]
            marker = "; expected_hex "
            if marker in rest:
                rest = rest.split(marker, 1)[0]
                has_expected_hex = True
            elif rest.startswith("expected_hex "):
                rest = ""
                has_expected_hex = True
        entry: dict = {
            "id": source_id,
            "spec": spec,
            "source": source,
            "kind": kind,
        }
        if kind == "canonicalize":
            raw_input = read_vector(root, case["inputs"]["input"])
            raw_output = read_vector(root, case["expected"]["output"])
            entry["input"] = raw_input.decode("utf-8")
            entry["expected"] = raw_output.decode("utf-8")
            if has_expected_hex:
                entry["expected_hex"] = raw_output.hex()
        elif kind == "canonicalize_number":
            entry["bits"] = read_vector(root, case["inputs"]["input"]).hex()
            entry["expected"] = read_vector(
                root, case["expected"]["output"]
            ).decode("utf-8")
        elif kind == "refuse_json":
            entry["input"] = read_vector(root, case["inputs"]["input"]).decode("utf-8")
            entry["error_kind"] = case["expected"]["error"]["code"]
        elif kind == "refuse_bytes":
            entry["input_hex"] = read_vector(root, case["inputs"]["input"]).hex()
            entry["error_kind"] = case["expected"]["error"]["code"]
        elif kind == "refuse_number":
            entry["bits"] = read_vector(root, case["inputs"]["input"]).hex()
            entry["error_kind"] = case["expected"]["error"]["code"]
        else:
            raise ValueError(f"jcs/{case['id']}: unknown source kind {kind!r}")
        if has_expected_hex and "expected_hex" not in entry:
            raise ValueError(
                f"jcs/{case['id']}: expected_hex noted for kind {kind!r}"
            )
        if rest:
            entry["note"] = rest
        cases.append(entry)
    if len(cases) != len(template["order"]):
        raise ValueError("jcs: template order has duplicate ids")
    return dump_json({
        "schema": template["schema"],
        "description": template["description"],
        "provenance": template["provenance"],
        "kinds": template["kinds"],
        "error_kinds": template["error_kinds"],
        "cases": cases,
    })


# ---------------------------------------------------------------------------
# agent_payload/vectors.json
# ---------------------------------------------------------------------------

AGENT_SEED_NAMES = {
    ("jwk_thumbprints", "rfc7638-3.1-rsa", "preimage"): "rfc7638-rsa-thumbprint-preimage",
    ("jwk_thumbprints", "rfc7638-3.1-rsa", "thumbprint"): "rfc7638-rsa-thumbprint",
    ("payloads", "a2a-agent-card", "digest"): "a2a-agent-card-preimage-digest",
    ("jws_vectors", "a2a-agent-card-signing-input", "jws"): "a2a-agent-card-jws-signing-input",
    ("jws_vectors", "raw-octet-payload-signing-input", "jws"): "raw-octet-payload-jws-signing-input",
}


def agent_case_name(section: str, item_id: str, suffix: str | None = None) -> str:
    if suffix is None:
        return item_id
    seed = AGENT_SEED_NAMES.get((section, item_id, suffix))
    if seed:
        return seed
    return f"{item_id}-{suffix}"


def b64url_decode(text: str) -> bytes:
    padded = text.replace("-", "+").replace("_", "/")
    padded += "=" * (-len(padded) % 4)
    return base64.b64decode(padded)


def require_case(cases: dict[str, dict], name: str, label: str) -> dict:
    case = cases.get(name)
    if case is None:
        raise ValueError(f"agent payload case {name!r} missing ({label})")
    return case


def build_agent_payload(root: Path, templates: Path) -> bytes:
    template = load_template(templates, "agent_payload.json")
    manifest = load_manifest(root, "signing-preimages")
    cases = family_cases(manifest)
    out: dict = {
        "schema": template["schema"],
        "description": template["description"],
        "provenance": template["provenance"],
    }
    for section in template["sections"]:
        name = section["name"]
        items_meta = section.get("items", {})
        rows = []
        for item_id in section["order"]:
            meta = items_meta.get(item_id, {})
            if name == "jcs_vectors":
                case = require_case(cases, agent_case_name(name, item_id), name)
                raw_in = read_vector(root, case["inputs"]["input"])
                raw_out = read_vector(root, case["expected"]["output"])
                row: dict = {
                    "id": item_id,
                    "source": case["spec"]["section"],
                    "input": raw_in.decode("utf-8"),
                    "canonical": raw_out.decode("utf-8"),
                    "sha256": hashlib.sha256(raw_out).hexdigest(),
                }
                if meta.get("canonical_hex"):
                    row["canonical_hex"] = raw_out.hex()
            elif name == "jcs_number_vectors":
                case = require_case(cases, agent_case_name(name, item_id), name)
                raw_in = read_vector(root, case["inputs"]["input"])
                raw_out = read_vector(root, case["expected"]["output"])
                prefix = "RFC 8785 Appendix B Table 1; "
                section_text = case["spec"]["section"]
                if not section_text.startswith(prefix):
                    raise ValueError(f"{item_id}: unexpected number spec section")
                source = section_text[len(prefix):]
                note = case["provenance"].get("note", "")
                comment = None
                if note.startswith(source + "; "):
                    comment = note[len(source) + 2:]
                elif note != source:
                    raise ValueError(f"{item_id}: unexpected number provenance note")
                row = {
                    "id": item_id,
                    "source": source,
                    "ieee754": raw_in.hex(),
                    "canonical": raw_out.decode("utf-8"),
                }
                if comment:
                    row["comment"] = comment
            elif name == "jcs_number_text_vectors":
                case = require_case(cases, agent_case_name(name, item_id), name)
                row = {
                    "id": item_id,
                    "source": case["provenance"].get("note", ""),
                    "input": read_vector(root, case["inputs"]["input"]).decode("utf-8"),
                    "canonical": read_vector(
                        root, case["expected"]["output"]
                    ).decode("utf-8"),
                }
            elif name == "jcs_refusals":
                case = require_case(cases, agent_case_name(name, item_id), name)
                raw = read_vector(root, case["inputs"]["input"])
                reason = case["expected"]["error"]["code"]
                source = case["provenance"].get("note", "")
                if case["options"].get("input_kind") == "ieee754-double-bits":
                    value = struct.unpack(">d", raw)[0]
                    if math.isnan(value):
                        literal = "NaN"
                    elif value > 0:
                        literal = "Infinity"
                    else:
                        literal = "-Infinity"
                    row = {
                        "id": item_id,
                        "source": source,
                        "input_type": "float",
                        "input": literal,
                        "reason": reason,
                    }
                else:
                    try:
                        text = raw.decode("utf-8")
                    except UnicodeDecodeError:
                        row = {
                            "id": item_id,
                            "source": source,
                            "input_type": "bytes",
                            "input_hex": raw.hex(),
                            "reason": reason,
                        }
                    else:
                        row = {
                            "id": item_id,
                            "source": source,
                            "input_type": "json_text",
                            "input": text,
                            "reason": reason,
                        }
            elif name == "jwk_thumbprints":
                pre = require_case(
                    cases, agent_case_name(name, item_id, "preimage"), name
                )
                thumb = require_case(
                    cases, agent_case_name(name, item_id, "thumbprint"), name
                )
                jwk = json.loads(read_vector(root, pre["inputs"]["input"]))
                canonical = read_vector(root, pre["expected"]["output"]).decode("utf-8")
                row = {
                    "id": item_id,
                    "source": pre["provenance"].get("note", ""),
                    "jwk": jwk,
                    "canonical": canonical,
                    "sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
                    "thumbprint": read_vector(
                        root, thumb["expected"]["output"]
                    ).decode("utf-8"),
                }
            elif name == "payloads":
                pre = require_case(
                    cases, agent_case_name(name, item_id, "preimage"), name
                )
                raw_in = read_vector(root, pre["inputs"]["input"])
                raw_out = read_vector(root, pre["expected"]["output"])
                row = {
                    "id": item_id,
                    "kind": meta["kind"],
                    "synthetic": meta["synthetic"],
                    "source": pre["provenance"].get("note", ""),
                    "description": pre["spec"]["section"],
                    "input": raw_in.decode("utf-8"),
                    "canonical": raw_out.decode("utf-8"),
                    "sha256": hashlib.sha256(raw_out).hexdigest(),
                }
            elif name == "jws_vectors":
                case = require_case(cases, agent_case_name(name, item_id, "jws"), name)
                header = read_vector(root, case["inputs"]["header"]).decode("utf-8")
                signing_input = read_vector(
                    root, case["expected"]["output"]
                ).decode("utf-8")
                header_b64, payload_b64 = signing_input.split(".", 1)
                header_canonical = b64url_decode(header_b64).decode("utf-8")
                if case["options"].get("payload_kind") == "json":
                    payload = read_vector(
                        root, case["inputs"]["payload"]
                    ).decode("utf-8")
                    row = {
                        "id": item_id,
                        "synthetic": meta["synthetic"],
                        "description": case["provenance"].get("note", ""),
                        "header": header,
                        "payload": payload,
                        "header_canonical": header_canonical,
                        "payload_canonical": b64url_decode(payload_b64).decode(
                            "utf-8"
                        ),
                        "signing_input": signing_input,
                    }
                else:
                    raw_payload = read_vector(root, case["inputs"]["payload"])
                    row = {
                        "id": item_id,
                        "synthetic": meta["synthetic"],
                        "description": case["provenance"].get("note", ""),
                        "header": header,
                        "header_canonical": header_canonical,
                        "payload_hex": raw_payload.hex(),
                        "payload_text": raw_payload.decode("utf-8"),
                        "signing_input": signing_input,
                    }
            elif name == "cbor_vectors":
                case = require_case(cases, agent_case_name(name, item_id), name)
                raw_in = read_vector(root, case["inputs"]["input"])
                raw_out = read_vector(root, case["expected"]["output"])
                row = {
                    "id": item_id,
                    "synthetic": meta["synthetic"],
                    "source": case["spec"]["section"],
                    "description": meta["description"],
                    "input_hex": raw_in.hex(),
                    "canonical_hex": raw_out.hex(),
                    "sha256": hashlib.sha256(raw_out).hexdigest(),
                }
            elif name == "cbor_refusals":
                case = require_case(cases, agent_case_name(name, item_id), name)
                row = {
                    "id": item_id,
                    "source": case["spec"]["section"],
                    "input_hex": read_vector(root, case["inputs"]["input"]).hex(),
                    "reason": case["expected"]["error"]["code"],
                }
            else:
                raise ValueError(f"unknown agent payload section {name!r}")
            rows.append(row)
        out[name] = rows
    return dump_json(out)


# ---------------------------------------------------------------------------
# rdfc10 suite directory
# ---------------------------------------------------------------------------


def build_rdfc10(root: Path, templates: Path) -> dict[str, bytes]:
    manifest = load_manifest(root, "rdfc10")
    outputs: dict[str, bytes] = {}
    eval_re = re.compile(r"^W3C RDFC-1\.0 evaluation test (test\d+)")
    map_re = re.compile(r"^W3C RDFC-1\.0 issued-identifiers-map test (test\d+)")
    inputs: dict[str, bytes] = {}
    expected: dict[str, bytes] = {}
    maps: dict[str, bytes] = {}
    for case in manifest["cases"]:
        notes = case.get("notes", "")
        eval_match = eval_re.match(notes)
        map_match = map_re.match(notes)
        if eval_match:
            test = eval_match.group(1)
            inputs[test] = read_vector(root, case["inputs"]["input"])
            expected[test] = read_vector(root, case["expected"]["output"])
        elif map_match:
            test = map_match.group(1)
            maps[test] = read_vector(root, case["expected"]["output"])
    hazard = family_cases(load_manifest(root, "hazard"))
    poison = hazard.get("rdfc-poison-clique")
    if poison is None:
        raise ValueError("hazard/rdfc-poison-clique missing from corpus")
    inputs["test074"] = read_vector(root, poison["inputs"]["input"])
    if "test074" in expected or "test074" in maps:
        raise ValueError("test074 must not carry an expected output or map")
    for test, payload in inputs.items():
        outputs[f"{test}-in.nq"] = payload
    for test, payload in expected.items():
        outputs[f"{test}-rdfc10.nq"] = payload
    for test, payload in maps.items():
        outputs[f"{test}-rdfc10map.json"] = payload
    # Cross-check completeness against the W3C suite manifest.
    suite_dir = templates / "rdfc10"
    manifest_csv = (suite_dir / "manifest.csv").read_text(encoding="utf-8")
    for row in csv.DictReader(manifest_csv.splitlines()):
        test = row["test"]
        if test not in inputs:
            raise ValueError(f"rdfc10 manifest row {test}: missing input vector")
        if row["rdfc10"] == "TRUE" and test not in expected:
            raise ValueError(f"rdfc10 manifest row {test}: missing canonical output")
        if row["rdfc10map"] == "TRUE" and test not in maps:
            raise ValueError(f"rdfc10 manifest row {test}: missing identifiers map")
    for test in tuple(expected) + tuple(maps):
        if test not in inputs:
            raise ValueError(f"rdfc10 {test}: expected output without input vector")
    for name in ("manifest.csv", "LICENCE.md", "PROVENANCE.md"):
        outputs[name] = (suite_dir / name).read_bytes()
    return outputs


# ---------------------------------------------------------------------------
# jsonld suite directory
# ---------------------------------------------------------------------------


def jsonld11_manifest(root: Path, template: dict, outputs: dict[str, bytes]) -> bytes:
    manifest = load_manifest(root, "jsonld11")
    base_iri = template["baseIri"]
    by_manifest_id: dict[str, dict] = {}
    contexts: dict[str, bytes] = {}
    for case in manifest["cases"]:
        notes = case.get("notes", "")
        match = JSONLD_NOTE_RE.match(notes)
        if not match:
            raise ValueError(f"{case['id']}: unparseable jsonld11 notes {notes!r}")
        kind, test_id, rest = match.groups()
        if kind == "negative":
            neg = NEGATIVE_NOTE_RE.match(rest)
            if not neg:
                raise ValueError(f"{case['id']}: unparseable negative notes")
            name, expect_error = neg.groups()
        else:
            name = rest
            expect_error = None
        base = case["options"]["base"]
        if not base.startswith(base_iri):
            raise ValueError(f"{case['id']}: base IRI mismatch {base!r}")
        input_rel = base[len(base_iri):]
        entry: dict = {"id": test_id, "name": name, "input": input_rel}
        raw_input = read_vector(root, case["inputs"]["input"])
        outputs[input_rel] = raw_input
        if kind == "negative":
            entry["expect_error"] = expect_error
        else:
            expect_rel = input_rel.replace("-in.jsonld", "-out.nq")
            if expect_rel == input_rel:
                raise ValueError(f"{case['id']}: cannot derive expect path")
            entry["expect"] = expect_rel
            outputs[expect_rel] = read_vector(root, case["expected"]["output"])
        option: dict = {}
        if case["options"].get("rdfDirection"):
            option["rdfDirection"] = case["options"]["rdfDirection"]
        if "expand_context" in case["inputs"]:
            expand_name = Path(case["inputs"]["expand_context"]["path"]).name
            option["expandContext"] = expand_name.replace("__", "/")
            raw_expand = read_vector(root, case["inputs"]["expand_context"])
            outputs[option["expandContext"]] = raw_expand
        if option:
            entry["option"] = option
        for key, ref in case["inputs"].items():
            if not key.startswith("context:"):
                continue
            url = key[len("context:"):]
            if not url.startswith(base_iri):
                raise ValueError(f"{case['id']}: context URL outside suite {url}")
            rel = url[len(base_iri):]
            raw = read_vector(root, ref)
            previous = contexts.setdefault(rel, raw)
            if previous != raw:
                raise ValueError(f"{case['id']}: context {rel} payload drift")
        by_manifest_id[test_id] = entry
    for rel, raw in contexts.items():
        outputs[rel] = raw
    order = template["order"]
    if len(order) != len(set(order)) or set(order) != set(by_manifest_id):
        missing = sorted(set(order) - set(by_manifest_id))
        extra = sorted(set(by_manifest_id) - set(order))
        raise ValueError(f"jsonld11 order mismatch: missing={missing} extra={extra}")
    return dump_json({
        "description": template["description"],
        "baseIri": base_iri,
        "tests": [by_manifest_id[test_id] for test_id in order],
    })


def jsonld12_manifest(root: Path, template: dict, outputs: dict[str, bytes]) -> bytes:
    manifest = load_manifest(root, "jsonld12")
    base_iri = template["baseIri"]
    by_manifest_id: dict[str, dict] = {}
    for case in manifest["cases"]:
        notes = case.get("notes", "")
        section = case["spec"]["section"]
        section_match = JSONLD12_SECTION_RE.match(section)
        if not section_match:
            raise ValueError(f"{case['id']}: unparseable section {section!r}")
        name, manifest_id = section_match.groups()
        base = case["options"]["base"]
        if not base.startswith(base_iri):
            raise ValueError(f"{case['id']}: base IRI mismatch {base!r}")
        input_rel = base[len(base_iri):]
        expect_rel = input_rel.replace("-in.jsonld", "-out.nq")
        if expect_rel == input_rel:
            raise ValueError(f"{case['id']}: cannot derive expect path")
        outputs["draft12/" + input_rel] = read_vector(root, case["inputs"]["input"])
        outputs["draft12/" + expect_rel] = read_vector(
            root, case["expected"]["output"]
        )
        provenance_source = case["provenance"]["source"]
        if not JSONLD12_NOTE_SOURCE_RE.match(provenance_source):
            raise ValueError(f"{case['id']}: unexpected provenance source")
        prefix = "W3C JSON-LD 1.2 draft toRdf delta subset (moxml/canon#529); upstream "
        if not provenance_source.startswith(prefix):
            raise ValueError(f"{case['id']}: unexpected provenance source prefix")
        upstream_source = provenance_source[len(prefix):]
        entry: dict = {
            "id": manifest_id,
            "name": name,
            "input": input_rel,
            "expect": expect_rel,
        }
        spec_version = UPSTREAM_OPTION_RE.search(notes)
        if spec_version:
            entry["option"] = {"specVersion": spec_version.group(1)}
        entry["source"] = upstream_source
        ledger = UPSTREAM_LEDGER_RE.search(notes)
        if ledger:
            entry["ledger_family"] = ledger.group(1)
        by_manifest_id[manifest_id] = entry
    order = template["order"]
    if len(order) != len(set(order)) or set(order) != set(by_manifest_id):
        missing = sorted(set(order) - set(by_manifest_id))
        extra = sorted(set(by_manifest_id) - set(order))
        raise ValueError(f"jsonld12 order mismatch: missing={missing} extra={extra}")
    document = {
        "description": template["description"],
        "baseIri": base_iri,
        "upstream_repository": template["upstream_repository"],
        "draft_date": template["draft_date"],
        "tests": [by_manifest_id[test_id] for test_id in order],
    }
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    # The vendored draft manifest renders single-key option objects inline;
    # keep that formatting for byte-parity with the migration source.
    text = re.sub(
        r'"option": \{\n\s+"specVersion": "([^"]+)"\n\s+\}',
        r'"option": { "specVersion": "\1" }',
        text,
    )
    return text.encode("utf-8")


def build_jsonld(root: Path, templates: Path) -> dict[str, bytes]:
    template = load_template(templates, "jsonld.json")
    outputs: dict[str, bytes] = {}
    outputs["manifest.json"] = jsonld11_manifest(root, template["manifest"], outputs)
    outputs["draft12/manifest.json"] = jsonld12_manifest(
        root, template["draft12"], outputs
    )
    suite_dir = templates / "jsonld"
    for name in ("LICENSE.md", "PROVENANCE.md"):
        outputs[name] = (suite_dir / name).read_bytes()
    return outputs


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def check_outputs(outputs: dict[str, bytes]) -> list[str]:
    stale = []
    for rel, payload in sorted(outputs.items()):
        path = Path(rel)
        if not path.is_file() or path.read_bytes() != payload:
            stale.append(str(path))
    return stale


def write_outputs(outputs: dict[str, bytes]) -> None:
    for rel, payload in sorted(outputs.items()):
        path = Path(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        print(f"wrote {path}")


def absolute_outputs(base: Path, outputs: dict[str, bytes]) -> dict[str, bytes]:
    return {str(base / rel): payload for rel, payload in outputs.items()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", default=str(REPO_ROOT))
    parser.add_argument("--templates", default=str(REPO_ROOT / TEMPLATES_REL))
    parser.add_argument("--jcs-file", help="write the JCS vectors.json here")
    parser.add_argument(
        "--agent-payload-file", help="write the agent_payload vectors.json here"
    )
    parser.add_argument("--rdfc10-dir", help="write the rdfc10 fixture tree here")
    parser.add_argument("--jsonld-dir", help="write the jsonld fixture tree here")
    parser.add_argument("--check", action="store_true",
                        help="verify the targets are up to date instead of writing")
    args = parser.parse_args(argv)
    root = Path(args.corpus).resolve()
    templates = Path(args.templates).resolve()
    outputs: dict[str, bytes] = {}
    try:
        if args.jcs_file:
            outputs[str(Path(args.jcs_file))] = build_jcs(root, templates)
        if args.agent_payload_file:
            outputs[str(Path(args.agent_payload_file))] = build_agent_payload(
                root, templates
            )
        if args.rdfc10_dir:
            outputs.update(
                absolute_outputs(
                    Path(args.rdfc10_dir), build_rdfc10(root, templates)
                )
            )
        if args.jsonld_dir:
            outputs.update(
                absolute_outputs(Path(args.jsonld_dir), build_jsonld(root, templates))
            )
    except (ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not outputs:
        print(
            "error: nothing to export; pass --jcs-file, --agent-payload-file, "
            "--rdfc10-dir or --jsonld-dir",
            file=sys.stderr,
        )
        return 2
    if args.check:
        stale = check_outputs(outputs)
        if stale:
            for path in stale:
                print(f"STALE: {path}", file=sys.stderr)
            return 1
        print(f"OK: {len(outputs)} fixture view file(s) are up to date")
        return 0
    write_outputs(outputs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
