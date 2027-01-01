#!/usr/bin/env python3
"""Migrate the shared agent-payload conformance vectors into the corpus
`signing-preimages` family (moxml/conformance#2).

Source: moxml/canon-rs tests/fixtures/agent_payload/vectors.json
(schema `canon-agent-payload-vectors/1`, byte-identical to moxml/canon
spec/fixtures/agent_payload/vectors.json; 75 vectors across jcs_vectors,
jcs_number_vectors, jcs_number_text_vectors, jcs_refusals, jwk_thumbprints,
payloads, jws_vectors, cbor_vectors and cbor_refusals).

Existing seed cases (moxml/conformance#1) keep their ids; the remaining
vectors are added, and each JWK/payload also gets its thumbprint/digest
vector where the source records one.

Usage:
    python3 tools/migrations/migrate_agent_payload_vectors.py \
        --source PATH/agent_payload/vectors.json --corpus .
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import sys
from pathlib import Path

FAMILY = "signing-preimages"
JCS_CAPS = ["format/json", "spec/rfc8785", "spec/oster-ts-1000"]

# Source vector id -> existing seed case name (moxml/conformance#1).
SEED_NAMES = {
    ("jwk_thumbprints", "rfc7638-3.1-rsa", "preimage"): "rfc7638-rsa-thumbprint-preimage",
    ("jwk_thumbprints", "rfc7638-3.1-rsa", "thumbprint"): "rfc7638-rsa-thumbprint",
    ("payloads", "a2a-agent-card", "preimage"): "a2a-agent-card-preimage",
    ("payloads", "x402-payment-receipt", "preimage"): "x402-payment-receipt-preimage",
    ("payloads", "scitt-signed-statement", "preimage"): "scitt-signed-statement-preimage",
    ("payloads", "a2a-agent-card", "digest"): "a2a-agent-card-preimage-digest",
    ("jws_vectors", "a2a-agent-card-signing-input", "jws"): "a2a-agent-card-jws-signing-input",
    ("jws_vectors", "raw-octet-payload-signing-input", "jws"): "raw-octet-payload-jws-signing-input",
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Builder:
    def __init__(self, root: Path):
        self.root = root
        self.cases = []
        self.used_names = set()

    def vector(self, case: str, name: str, data: bytes, media: str) -> dict:
        rel = f"vectors/{FAMILY}/{case}/{name}"
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return {"path": rel, "sha256": sha(data), "bytes": len(data),
                "media_type": media, "encoding": "base64"}

    def add(self, case, *, operation, spec, inputs, expected, options, capabilities,
            provenance_note="", normalization=None, compare=None, notes=None):
        entry = {
            "id": f"{FAMILY}/{case}",
            "operation": operation,
            "spec": spec,
            "inputs": inputs,
            "expected": expected,
            "options": options,
            "capabilities": sorted(set(capabilities + [f"operation/{operation}"])),
            "hazard": False,
            "provenance": {"source": f"agent-payload conformance vectors ({case})"},
        }
        if provenance_note:
            entry["provenance"]["note"] = provenance_note[:400]
        if normalization:
            entry["normalization"] = normalization
        if compare:
            entry["compare"] = compare
        if notes:
            entry["notes"] = notes
        entry["license"] = "BSD-2-Clause"
        self.cases.append(entry)
        self.used_names.add(case)

    def out(self, case, data, media, name="expected.bin"):
        return {"output": self.vector(case, name, data, media)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", required=True)
    parser.add_argument("--corpus", default=".")
    args = parser.parse_args(argv)
    root = Path(args.corpus).resolve()
    data = json.loads(Path(args.source).read_text(encoding="utf-8"))
    if not data.get("schema", "").startswith("canon-agent-payload-vectors/"):
        print(f"unexpected schema {data.get('schema')!r}", file=sys.stderr)
        return 1

    manifest_path = root / "manifests" / f"{FAMILY}.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    def case_name(section, item_id, kind=None):
        return SEED_NAMES.get((section, item_id, kind), f"{item_id}-{kind}" if kind else item_id)

    planned_names = set()
    for item in data.get("jcs_vectors", []):
        planned_names.add(case_name("jcs_vectors", item["id"]))
    for item in data.get("jcs_number_vectors", []):
        planned_names.add(case_name("jcs_number_vectors", item["id"]))
    for item in data.get("jcs_number_text_vectors", []):
        planned_names.add(case_name("jcs_number_text_vectors", item["id"]))
    for item in data.get("jcs_refusals", []):
        planned_names.add(case_name("jcs_refusals", item["id"]))
    for item in data.get("jwk_thumbprints", []):
        planned_names.add(case_name("jwk_thumbprints", item["id"], "preimage"))
        planned_names.add(case_name("jwk_thumbprints", item["id"], "thumbprint"))
    for item in data.get("payloads", []):
        planned_names.add(case_name("payloads", item["id"], "preimage"))
        planned_names.add(case_name("payloads", item["id"], "digest"))
    for item in data.get("jws_vectors", []):
        planned_names.add(case_name("jws_vectors", item["id"], "jws"))
    for item in data.get("cbor_vectors", []):
        planned_names.add(case_name("cbor_vectors", item["id"]))
    for item in data.get("cbor_refusals", []):
        planned_names.add(case_name("cbor_refusals", item["id"]))

    # The pre-migration seed cases are all re-emitted under the same names
    # (SEED_NAMES); remove their directories first so no stale files remain.
    for name in planned_names:
        target = root / "vectors" / FAMILY / name
        if target.is_dir():
            shutil.rmtree(target)

    b = Builder(root)

    # --- JCS preimage vectors ------------------------------------------------
    for item in data.get("jcs_vectors", []):
        name = case_name("jcs_vectors", item["id"])
        inputs = {"input": b.vector(name, "input.json", item["input"].encode("utf-8"),
                                    "application/json")}
        b.add(name, operation="preimage",
              spec={"standard": "RFC 8785 + OSTERA TS 1000 v1.0",
                    "section": item.get("source", "JCS preimage"),
                    "url": "https://pub.ostera.org/jcs/v1.0/"},
              inputs=inputs,
              expected=b.out(name, item["canonical"].encode("utf-8"), "application/json",
                             "expected.json"),
              options={"kind": "jcs"},
              capabilities=JCS_CAPS + ["spec/a2a-1.0"] if "a2a" in item["id"] else JCS_CAPS,
              provenance_note=item.get("source", ""))

    for item in data.get("jcs_number_vectors", []):
        name = case_name("jcs_number_vectors", item["id"])
        inputs = {"input": b.vector(name, "input.bits", bytes.fromhex(item["ieee754"]),
                                    "application/octet-stream")}
        b.add(name, operation="canonicalize",
              spec={"standard": "RFC 8785 + OSTERA TS 1000 v1.0",
                    "section": "RFC 8785 Appendix B Table 1; " + item.get("source", ""),
                    "url": "https://pub.ostera.org/jcs/v1.0/"},
              inputs=inputs,
              expected=b.out(name, item["canonical"].encode("utf-8"), "application/json",
                             "expected.json"),
              options={"format": "json", "lane": "jcs", "input_kind": "ieee754-double-bits"},
              capabilities=JCS_CAPS + ["operation/canonicalize"],
              normalization="input.bits is the big-endian IEEE 754 binary64 bit pattern; the canonical output is its ECMA-262 Number::toString serialization",
              provenance_note=f"{item.get('source', '')}; {item.get('comment', '')}")

    for item in data.get("jcs_number_text_vectors", []):
        name = case_name("jcs_number_text_vectors", item["id"])
        inputs = {"input": b.vector(name, "input.json", item["input"].encode("utf-8"),
                                    "application/json")}
        b.add(name, operation="canonicalize",
              spec={"standard": "RFC 8785 + OSTERA TS 1000 v1.0",
                    "section": "RFC 8785 §3.2.2.3 / §3.2.3 ECMA-262 Number::toString boundaries",
                    "url": "https://pub.ostera.org/jcs/v1.0/"},
              inputs=inputs,
              expected=b.out(name, item["canonical"].encode("utf-8"), "application/json",
                             "expected.json"),
              options={"format": "json", "lane": "jcs"},
              capabilities=JCS_CAPS + ["operation/canonicalize"],
              provenance_note=item.get("source", ""))

    for item in data.get("jcs_refusals", []):
        name = case_name("jcs_refusals", item["id"])
        input_type = item.get("input_type")
        normalization = None
        if input_type == "bytes":
            raw = bytes.fromhex(item["input_hex"])
        elif input_type == "float":
            value = {"NaN": float("nan"), "Infinity": float("inf"),
                     "-Infinity": float("-inf")}[item["input"]]
            raw = struct.pack(">d", value)
            normalization = (f"input_type float {item['input']!r} encoded as the big-endian "
                             "IEEE 754 binary64 bit pattern; must be refused as non_finite")
        else:
            raw = item["input"].encode("utf-8")
        options = {"format": "json", "lane": "jcs"}
        if input_type == "float":
            options["input_kind"] = "ieee754-double-bits"
        b.add(name, operation="canonicalize",
              spec={"standard": "RFC 8785 + OSTERA TS 1000 v1.0",
                    "section": "RFC 7493 I-JSON / RFC 8785 §3.2.2–§3.2.3 (" + item["reason"] + ")",
                    "url": "https://pub.ostera.org/jcs/v1.0/"},
              inputs={"input": b.vector(name, "input.json", raw, "application/json")},
              expected={"error": {"kind": "refusal", "code": item["reason"]}},
              options=options,
              capabilities=JCS_CAPS + ["operation/canonicalize"],
              normalization=normalization,
              provenance_note=item.get("source", ""))

    # --- JWK thumbprints -----------------------------------------------------
    for item in data.get("jwk_thumbprints", []):
        jwk = json.dumps(item["jwk"], separators=(",", ":"), ensure_ascii=False).encode("utf-8") + b"\n"
        pre_name = case_name("jwk_thumbprints", item["id"], "preimage")
        b.add(pre_name, operation="preimage",
              spec={"standard": "RFC 7638 (JWK Thumbprint)",
                    "section": "§3 step 1 (canonical JSON of the required members)",
                    "url": "https://www.rfc-editor.org/rfc/rfc7638#section-3"},
              inputs={"input": b.vector(pre_name, "input.json", jwk, "application/json")},
              expected=b.out(pre_name, item["canonical"].encode("utf-8"), "application/json",
                             "expected.json"),
              options={"kind": "jwk_thumbprint_preimage"},
              capabilities=["format/jwk", "spec/rfc7638", "spec/rfc8785"],
              provenance_note=item.get("source", ""))
        tp_name = case_name("jwk_thumbprints", item["id"], "thumbprint")
        b.add(tp_name, operation="digest",
              spec={"standard": "RFC 7638 (JWK Thumbprint)",
                    "section": "§3 step 2 (SHA-256 of the required-members JSON, base64url without padding)",
                    "url": "https://www.rfc-editor.org/rfc/rfc7638#section-3"},
              inputs={"input": b.vector(tp_name, "input.json", jwk, "application/json")},
              expected=b.out(tp_name, item["thumbprint"].encode("ascii"), "text/plain",
                             "expected.txt"),
              options={"kind": "jwk_thumbprint"},
              capabilities=["format/jwk", "spec/rfc7638", "spec/rfc8785"],
              provenance_note=item.get("source", ""))

    # --- payload JCS preimages and digests -----------------------------------
    for item in data.get("payloads", []):
        pre_name = case_name("payloads", item["id"], "preimage")
        caps = list(JCS_CAPS)
        if item["id"] == "a2a-agent-card":
            caps.append("spec/a2a-1.0")
        elif item["id"].startswith("scitt"):
            caps.append("spec/scitt")
        b.add(pre_name, operation="preimage",
              spec={"standard": "agent payload JCS preimage (RFC 8785)",
                    "section": item.get("description", "payload JCS preimage")[:120],
                    "url": "https://www.rfc-editor.org/rfc/rfc8785"},
              inputs={"input": b.vector(pre_name, "input.json",
                                        item["input"].encode("utf-8"), "application/json")},
              expected=b.out(pre_name, item["canonical"].encode("utf-8"), "application/json",
                             "expected.json"),
              options={"kind": "jcs"},
              capabilities=caps,
              provenance_note=item.get("source", ""))
        dig_name = case_name("payloads", item["id"], "digest")
        b.add(dig_name, operation="digest",
              spec={"standard": "agent payload JCS preimage digest (SHA-256)",
                    "section": "SHA-256 of the JCS preimage",
                    "url": "https://www.rfc-editor.org/rfc/rfc8785"},
              inputs={"input": b.vector(dig_name, "input.json",
                                        item["input"].encode("utf-8"), "application/json")},
              expected=b.out(dig_name, item["sha256"].encode("ascii"), "text/plain",
                             "expected.txt"),
              options={"kind": "jcs_digest"},
              capabilities=caps,
              compare="digest",
              provenance_note=item.get("source", ""))

    # --- JWS signing inputs --------------------------------------------------
    for item in data.get("jws_vectors", []):
        name = case_name("jws_vectors", item["id"], "jws")
        raw_payload = "payload_hex" in item
        inputs = {
            "header": b.vector(name, "header.json", item["header"].encode("utf-8"),
                               "application/json"),
        }
        if raw_payload:
            payload_bytes = bytes.fromhex(item["payload_hex"])
            inputs["payload"] = b.vector(name, "payload.bin", payload_bytes, "text/plain")
            options = {"kind": "jws_signing_input", "payload_kind": "raw"}
        else:
            payload_bytes = item["payload"].encode("utf-8")
            inputs["payload"] = b.vector(name, "payload.json", payload_bytes,
                                         "application/json")
            options = {"kind": "jws_signing_input", "payload_kind": "json"}
        b.add(name, operation="preimage",
              spec={"standard": "RFC 7515 (JWS)",
                    "section": item.get("description", "§5.1 Signing Input")[:120],
                    "url": "https://www.rfc-editor.org/rfc/rfc7515#section-5.1"},
              inputs=inputs,
              expected=b.out(name, item["signing_input"].encode("ascii"), "text/plain",
                             "expected.txt"),
              options=options,
              capabilities=JCS_CAPS + ["format/jws", "spec/rfc7515"],
              provenance_note=item.get("description", ""))

    # --- CBOR vectors and refusals -------------------------------------------
    for item in data.get("cbor_vectors", []):
        name = case_name("cbor_vectors", item["id"])
        caps = ["format/cbor", "spec/rfc8949"]
        if item["id"].startswith("cose"):
            caps.append("spec/rfc9052")
            url = "https://www.rfc-editor.org/rfc/rfc9052"
        elif item["id"].startswith("c2pa"):
            caps.append("spec/c2pa-2.2")
            url = "https://c2pa.org/specifications/specifications/2.2/index.html"
        else:
            url = "https://www.rfc-editor.org/rfc/rfc8949"
        b.add(name, operation="canonicalize",
              spec={"standard": "RFC 8949 deterministic CBOR §4.2.1",
                    "section": item.get("source", "deterministic CBOR"),
                    "url": url},
              inputs={"input": b.vector(name, "input.cbor",
                                        bytes.fromhex(item["input_hex"]),
                                        "application/cbor")},
              expected=b.out(name, bytes.fromhex(item["canonical_hex"]),
                             "application/cbor", "expected.cbor"),
              options={"format": "cbor"},
              capabilities=caps + ["operation/canonicalize"],
              provenance_note=item.get("source", ""))
    for item in data.get("cbor_refusals", []):
        name = case_name("cbor_refusals", item["id"])
        b.add(name, operation="canonicalize",
              spec={"standard": "RFC 8949 (CBOR)",
                    "section": item.get("source", "malformed CBOR refusal"),
                    "url": "https://www.rfc-editor.org/rfc/rfc8949"},
              inputs={"input": b.vector(name, "input.cbor",
                                        bytes.fromhex(item["input_hex"]),
                                        "application/cbor")},
              expected={"error": {"kind": "refusal", "code": item["reason"]}},
              options={"format": "cbor"},
              capabilities=["format/cbor", "spec/rfc8949", "operation/canonicalize"],
              provenance_note=item.get("source", ""))

    cases = sorted(b.cases, key=lambda c: c["id"])
    ids = [c["id"] for c in cases]
    if len(ids) != len(set(ids)):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        print(f"error: duplicate signing-preimages ids after migration: {dupes}",
              file=sys.stderr)
        return 1
    manifest["cases"] = cases
    manifest["description"] = (
        "Signing preimage vectors (RFC 8785 JCS, RFC 7638 JWK thumbprints, "
        "RFC 7515 JWS signing inputs, RFC 9052 COSE and C2PA 2.2 deterministic "
        "CBOR) migrated from the shared canon/canon-rs agent_payload fixture "
        "(moxml/conformance#2)."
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
    print(f"migrated agent payload vectors; signing-preimages family now {len(cases)} cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())
