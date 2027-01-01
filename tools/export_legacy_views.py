#!/usr/bin/env python3
"""Reconstruct the legacy cross-runtime ledger views
(``conformance.json`` and ``html_conformance.json``) from the pinned corpus
(moxml/conformance#2).

The corpus is the single source of truth since all sections of the canon
ledger were migrated into families. Consumers that still read the legacy
JSON views (moxml/canon-rs and moxml/canon-py test suites, and the
moxml/canon-ts fetch script) can derive untracked copies from a pinned
corpus checkout instead of vendoring them:

    python3 tools/export_legacy_views.py --corpus . --out-dir tests/fixtures
    python3 tools/export_legacy_views.py --corpus . --out-dir tests/fixtures \
        --c14n-dir tests/fixtures/c14n

The output is deterministic: rows are keyed by the original ledger names
carried in each case's provenance, digest fields are SHA-256 of the
canonical bytes, and semantic-diff matches are sorted by (a, b). Rows that
were skipped as duplicate content during migration are mapped back through
an explicit alias table below.

Usage:
    python3 tools/export_legacy_views.py --corpus DIR --out-dir DIR [--check]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# Legacy ledger rows that were skipped during migration because their
# content already existed under another corpus case id.
ALIASES = {
    ("xml_c14n", "comment-default:true"): {
        "case": "xml-c14n/comment-in-element-kept",
        "digest": False,
    },
    ("xml_c14n", "w3c-example-3.3"): {
        "case": "xml-c14n/canon-comparison-start-end-tags",
        "digest": True,
    },
    ("jcs", "reject-big-int"): {
        "case": "jcs/refuse-integer-beyond-double",
        "error": "Canon::Json::JCS::Error",
    },
    ("jcs", "reject-too-big-float"): {
        "case": "jcs/refuse-nonfinite-overflow",
        "error": "Canon::Json::JCS::Error",
    },
    ("jcs", "reject-duplicate"): {
        "case": "jcs/refuse-duplicate-key",
        "error": "JSON::ParserError",
    },
    ("jcs", "reject-lone-surrogate"): {
        "case": "jcs/refuse-lone-high-surrogate",
        "error": "JSON::ParserError",
    },
}

RDFC_ALIASES = {
    name: f"rdfc10/{name}"
    for name in (
        "test003", "test020", "test022", "test030", "test053", "test057",
        "test059", "test070", "test076", "spec-example-unique-hashes",
    )
}
RDFC_ALIASES["test074-poison-clique"] = "hazard/rdfc-poison-clique"

PROVENANCE_RE = re.compile(
    r"(conformance|html_conformance)\.json ([a-z0-9_]+)/([^)]+?)\)?$"
)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Case:
    def __init__(self, root: Path, family: str, entry: dict):
        self.root = root
        self.family = family
        self.entry = entry
        self.id = entry["id"]
        self.case = entry
        self.options = entry.get("options") or {}
        self.expected = entry.get("expected") or {}
        self.provenance = entry.get("provenance") or {}
        self.inputs = {}
        for name, ref in entry["inputs"].items():
            self.inputs[name] = (root / ref["path"]).read_bytes()
        self.output = None
        if "output" in self.expected:
            self.output = (root / self.expected["output"]["path"]).read_bytes()

    def input_text(self, name: str = "input") -> str:
        return self.inputs[name].decode("utf-8")

    def output_text(self) -> str:
        assert self.output is not None
        return self.output.decode("utf-8")

    def expected_json(self):
        assert self.output is not None
        return json.loads(self.output.decode("utf-8"))

    def error_code(self) -> str | None:
        error = self.expected.get("error")
        return error.get("code") if error else None

    def error_message(self) -> str | None:
        error = self.expected.get("error")
        return error.get("message_contains") if error else None

    def digest(self) -> str | None:
        ref = self.expected.get("digest")
        if ref:
            return ref["value"]
        if self.output is not None:
            return sha(self.output)
        return None


def load_cases(root: Path) -> dict[str, Case]:
    cases = {}
    for manifest_path in sorted((root / "manifests").glob("*.json")):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for entry in manifest["cases"]:
            cases[entry["id"]] = Case(root, manifest["family"], entry)
    return cases


def index_provenance(cases: dict[str, Case]):
    conformance = {}
    html = {}
    for case in cases.values():
        source = case.provenance.get("source", "")
        match = PROVENANCE_RE.search(source)
        if not match:
            continue
        target = conformance if match.group(1) == "conformance" else html
        target.setdefault(match.group(2), {})[match.group(3)] = case
    return conformance, html


def row_from_case(section: str, case: Case) -> dict:
    options = case.options
    if section == "xml_c14n":
        row = {
            "input": case.input_text(),
            "with_comments": bool(options.get("with_comments", False)),
        }
        if "output" in case.expected:
            row["canonical"] = case.output_text()
            if "digest" in case.expected:
                row["digest"] = case.expected["digest"]["value"]
        else:
            row["error"] = True
        return row
    if section == "xml_excl_c14n":
        row = {"input": case.input_text()}
        if "output" in case.expected:
            row["with_comments"] = bool(options.get("with_comments", False))
            row["inclusive_ns_prefixes"] = options.get("inclusive_ns_prefixes", [])
            if "xpath" in options:
                row["xpath"] = options["xpath"]
            row["canonical"] = case.output_text()
        else:
            row["with_comments"] = bool(options.get("with_comments", False))
            if "xpath" in options:
                row["xpath"] = options["xpath"]
            row["error"] = True
        return row
    if section == "xml_c14n_subset":
        row = {
            "input": case.input_text(),
            "xpath": options["xpath"],
            "with_comments": bool(options.get("with_comments", False)),
        }
        if "output" in case.expected:
            row["canonical"] = case.output_text()
        else:
            row["error"] = True
        return row
    if section in ("digests", "streaming_digests"):
        row = {"format": options["format"], "input": case.input_text()}
        if options.get("lane"):
            row["lane"] = options["lane"]
        row["digest"] = case.output_text()
        return row
    if section == "digest_stability":
        return {"doc": case.input_text(), "digest": case.output_text()}
    if section == "jcs":
        if case.error_code():
            error = "JSON::ParserError"
            match = re.search(r"Ruby error ([^)]+)", case.entry.get("notes", ""))
            if match:
                error = match.group(1).strip()
            return {"input": case.input_text(), "error": error}
        return {"input": case.input_text(), "canonical": case.output_text()}
    if section == "json_formatter":
        return {
            "input": case.input_text(),
            "form": case.output_text(),
            "digest": case.digest(),
        }
    if section == "yaml_canon":
        if case.error_code():
            error = "Canon::ValidationError" if case.error_code() == "malformed_yaml" else True
            return {"input": case.input_text(), "error": error}
        return {
            "input": case.input_text(),
            "form": case.output_text(),
            "digest": case.digest(),
        }
    if section in ("xml_equivalence", "yaml_equivalence", "json_equivalence",
                   "html_equivalence"):
        return {
            "a": case.input_text("a"),
            "b": case.input_text("b"),
            "results": case.expected_json(),
        }
    if section == "html_canon":
        return {"input": case.input_text(), "form": case.output_text()}
    if section in ("json_diffs", "yaml_diffs"):
        data = case.expected_json()
        return {
            "a": case.input_text("a"),
            "b": case.input_text("b"),
            "profile": options["profile"],
            "equivalent": data["equivalent"],
            "differences": data["differences"],
        }
    if section == "semantic_diff":
        data = case.expected_json()
        row = {
            "format": options["format"],
            "profile": options.get("profile", "default"),
            "a": case.input_text("a"),
            "b": case.input_text("b"),
            "equivalent": data["equivalent"],
            "operations": data["operations"],
            "differences": data["differences"],
            "statistics": data["statistics"],
            "matches": data["matches"],
        }
        if "match" in options:
            row["match"] = options["match"]
        return row
    if section == "cbor_canonical":
        return {
            "input_hex": case.inputs["input"].hex(),
            "canonical_hex": case.output.hex(),
            "digest": sha(case.output),
        }
    if section == "toml_canonical":
        if case.error_code():
            return {"input": case.input_text(), "error": True}
        return {
            "input": case.input_text(),
            "canonical": case.output_text(),
            "digest": sha(case.output),
        }
    if section == "rdfc_canonical":
        if case.error_code():
            return {"input": case.input_text(), "error": True}
        return {
            "input": case.input_text(),
            "canonical": case.output_text(),
            "digest": sha(case.output),
        }
    raise KeyError(section)


def patch_row(subsection: str, case: Case) -> dict:
    options = case.options
    row = {"format": options["format"]}
    if subsection == "patch_generate":
        row.update({"from": case.input_text("from"), "to": case.input_text("to")})
        if case.error_code():
            row["error"] = case.error_message()
            if case.error_code() == "unrepresentable":
                row["error_kind"] = "unrepresentable"
        elif options["format"] == "xml":
            row["patch"] = case.output_text()
        else:
            row["patch"] = case.expected_json()
        return row
    if subsection == "patch_apply":
        row["document"] = case.input_text("document")
        patch_ref = case.entry["inputs"]["patch"]
        if patch_ref.get("media_type") == "application/xml":
            row["patch"] = case.input_text("patch")
        else:
            row["patch"] = json.loads(case.input_text("patch"))
        if case.error_code():
            row["error"] = case.error_message()
        else:
            row["result"] = case.output_text()
        return row
    if subsection == "merge_apply":
        row.update({
            "target": case.input_text("target"),
            "patch": json.loads(case.input_text("patch")),
            "result": case.output_text(),
        })
        return row
    if subsection == "merge_generate":
        row.update({"from": case.input_text("from"), "to": case.input_text("to")})
        if case.error_code():
            row["error"] = case.error_message()
            if case.error_code() == "unrepresentable":
                row["error_kind"] = "unrepresentable"
        else:
            row["patch"] = case.expected_json()
        return row
    raise KeyError(subsection)


def build_views(root: Path):
    cases = load_cases(root)
    conformance, html = index_provenance(cases)

    def rows_for(section: str) -> dict:
        rows = {}
        for tail, case in conformance.get(section, {}).items():
            if section in ("cbor_canonical", "rdfc_canonical") and (
                tail.endswith(" digest") or case.entry["operation"] == "digest"
            ):
                continue
            row = row_from_case(section, case)
            if section == "xml_c14n" and "canonical" in row:
                # Ledger convention: comment rows omit the digest, every
                # other canonical row carries the SHA-256 canonical digest.
                if tail.startswith("comment-") and tail.endswith(":true"):
                    row.pop("digest", None)
                else:
                    row["digest"] = case.digest()
            rows[tail] = row
        for (alias_section, tail), spec in ALIASES.items():
            if alias_section != section:
                continue
            target = cases[spec["case"]]
            row = row_from_case(section, target)
            if "error" in spec:
                row = {"input": row["input"], "error": spec["error"]}
            if section == "xml_c14n" and "canonical" in row:
                if tail.startswith("comment-") and tail.endswith(":true"):
                    row.pop("digest", None)
                else:
                    row["digest"] = target.digest()
            rows[tail] = row
        return rows

    conformance_out = {}
    ordered_sections = [
        "xml_c14n", "digest_stability", "digests", "jcs", "json_formatter",
        "yaml_canon", "xml_equivalence", "yaml_equivalence",
        "json_equivalence", "json_diffs", "yaml_diffs", "patch",
        "xml_excl_c14n", "xml_c14n_subset", "streaming_digests",
        "semantic_diff", "cbor_canonical", "rdfc_canonical",
        "toml_canonical",
    ]
    for section in ordered_sections:
        if section == "patch":
            nested = {}
            for tail, case in conformance.get("patch", {}).items():
                subsection, _, name = tail.partition("/")
                nested.setdefault(subsection, {})[name] = patch_row(subsection, case)
            conformance_out["patch"] = {
                key: dict(sorted(value.items())) for key, value in nested.items()
            }
            continue
        rows = rows_for(section)
        if section == "rdfc_canonical":
            for name, target_id in RDFC_ALIASES.items():
                target = cases[target_id]
                rows[name] = row_from_case("rdfc_canonical", target)
        conformance_out[section] = dict(sorted(rows.items()))

    html_out = {}
    for section in ("html_canon", "html_equivalence"):
        rows = {}
        for tail, case in html.get(section, {}).items():
            rows[tail] = row_from_case(section, case)
        html_out[section] = dict(sorted(rows.items()))
    return conformance_out, html_out


def build_c14n_views(root: Path) -> dict[str, bytes]:
    """Reconstruct the W3C C14N example fixtures carried by canon and
    canon-rs (spec/fixtures/c14n, tests/fixtures/c14n).

    * example-3.1 input is the corpus W3C C14N 1.1 vector input; its
      canonical file is the corpus specification-bytes output plus the
      fixture's trailing newline;
    * example-3.3 input is the corpus W3C C14N 1.1 vector input; its
      canonical file is the canon W1.1 comparison-form output.
    """
    cases = load_cases(root)
    pi = cases["xml-c14n/w3c-example-3-1-pis-comments"]
    start_end = cases["xml-c14n/w3c-example-3-3-start-end-tags"]
    comparison = cases["xml-c14n/canon-comparison-start-end-tags"]
    return {
        "example-3.1-pis-comments.input.xml": pi.inputs["input"],
        "example-3.1-pis-comments.canonical.xml": pi.output + b"\n",
        "example-3.3-start-end-tags.input.xml": start_end.inputs["input"],
        "example-3.3-start-end-tags.canonical.xml": comparison.output,
    }


def dump_json(data) -> bytes:
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", default=str(REPO_ROOT))
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--c14n-dir",
                        help="also write the W3C C14N example fixtures here")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.corpus).resolve()
    out_dir = Path(args.out_dir)
    conformance, html = build_views(root)
    outputs = {
        "conformance.json": dump_json(conformance),
        "html_conformance.json": dump_json(html),
    }
    c14n_dir = Path(args.c14n_dir) if args.c14n_dir else None
    c14n_outputs = build_c14n_views(root) if c14n_dir else {}
    if args.check:
        stale = []
        for name, payload in outputs.items():
            path = out_dir / name
            if not path.is_file() or path.read_bytes() != payload:
                stale.append(str(path))
        if c14n_dir:
            for name, payload in c14n_outputs.items():
                path = c14n_dir / name
                if not path.is_file() or path.read_bytes() != payload:
                    stale.append(str(path))
        if stale:
            for path in stale:
                print(f"STALE: {path}", file=sys.stderr)
            return 1
        print("OK: legacy views are up to date")
        return 0
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in outputs.items():
        (out_dir / name).write_bytes(payload)
        print(f"wrote {out_dir / name}")
    if c14n_dir:
        c14n_dir.mkdir(parents=True, exist_ok=True)
        for name, payload in c14n_outputs.items():
            (c14n_dir / name).write_bytes(payload)
            print(f"wrote {c14n_dir / name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
