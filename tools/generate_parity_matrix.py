#!/usr/bin/env python3
"""Generate the cross-runtime parity matrix and dependency-pin snippets
from registry/versions.json + registry/parity-matrix.json.

Inputs (single source of truth):
    registry/versions.json      package versions, release state, pins
    registry/parity-matrix.json API operations/options per runtime

Outputs (deterministic, committed; regenerate with this script):
    dist/parity-matrix.json     canonical parity manifest (runtime versions
                                injected from registry/versions.json)
    dist/parity-matrix.adoc     rendered AsciiDoc page (port of canon's
                                ParityMatrixReport renderer)
    dist/pins.json              dependency-pin snippets derived from the
                                registry pins and the corpus block

Checks:
  * registry/versions.json validates against schema/versions.schema.json
    (jsonschema when installed; mandatory with --require-schema);
  * the parity source is structurally valid (unique ids, known runtimes
    and statuses, shipped entries carry no ref, every runtime mapped to a
    registry package);
  * with --check, the committed dist/ files already match the generated
    bytes (CI drift gate).
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_REL = "registry/versions.json"
PARITY_REL = "registry/parity-matrix.json"
DIST_JSON_REL = "dist/parity-matrix.json"
DIST_ADOC_REL = "dist/parity-matrix.adoc"
DIST_PINS_REL = "dist/pins.json"
PINS_SCHEMA = "moxml-pins/1"

# Parity runtime key -> registry package id (registry/versions.json).
RUNTIME_PACKAGES = {
    "ruby": "canon-ruby",
    "rust": "canon-rs",
    "python": "canon-py",
    "typescript": "canon-ts",
}
RUNTIME_ORDER = ["ruby", "rust", "python", "typescript"]
STATUS_LABELS = {
    "shipped": "shipped",
    "in_review": "in review",
    "planned": "planned",
}


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_versions(versions: dict, schema_dir: Path, require_schema: bool) -> list:
    errors: list[str] = []
    try:
        import jsonschema
    except ImportError:
        if require_schema:
            return [
                "jsonschema is not installed (pip install jsonschema) and "
                "--require-schema was given"
            ]
        print("warning: jsonschema is not installed; schema validation skipped",
              file=sys.stderr)
        return errors
    schema = load_json(schema_dir / "versions.schema.json")
    validator = jsonschema.Draft202012Validator(schema)
    for error in sorted(validator.iter_errors(versions), key=lambda e: list(e.path)):
        path = "/".join(str(part) for part in error.path) or "<root>"
        errors.append(f"versions: {path}: {error.message}")
    return errors


def version_tuple(version: str) -> tuple:
    parts = []
    for piece in version.replace("-", ".").replace("+", ".").split("."):
        parts.append(int(piece) if piece.isdigit() else 0)
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def version_relation(source: str | None, released: str | None) -> str:
    """Compute the released_status implied by the source/released versions."""
    if source is None or released is None:
        return "unreleased"
    a, b = version_tuple(source), version_tuple(released)
    if a == b:
        return "current"
    return "behind" if b < a else "ahead"


def validate_registry_coherence(versions: dict) -> list:
    """Cross-check packages/pins/release state inside versions.json."""
    errors: list[str] = []
    packages = {pkg["id"]: pkg for pkg in versions.get("packages", [])}
    if len(packages) != len(versions.get("packages", [])):
        errors.append("versions: duplicate package id")
    for pkg in versions.get("packages", []):
        pid = pkg["id"]
        source, released = pkg["version"], pkg["released_version"]
        status = pkg["released_status"]
        if pkg["package"]["registry"] == "source":
            if status not in ("source-only", "unreleased"):
                errors.append(
                    f"{pid}: source-only package must have released_status "
                    f"source-only or unreleased (got {status!r})"
                )
            continue
        expected = version_relation(source, released)
        if status == "source-only":
            errors.append(f"{pid}: distributed package cannot be source-only")
        elif status != expected:
            errors.append(
                f"{pid}: released_status {status!r} disagrees with "
                f"version {source!r} vs released {released!r} "
                f"(computed {expected!r})"
            )
    pin_ids = set()
    for pin in versions.get("pins", []):
        if pin["id"] in pin_ids:
            errors.append(f"versions: duplicate pin id {pin['id']!r}")
        pin_ids.add(pin["id"])
        for role in ("consumer", "dependency"):
            if pin[role] not in packages:
                errors.append(
                    f"versions: pin {pin['id']} references unknown {role} "
                    f"package {pin[role]!r}"
                )
    return errors


def validate_parity_source(parity: dict, versions: dict) -> list:
    errors: list[str] = []
    meta = parity.get("meta", {})
    if meta.get("statuses") != ["shipped", "in_review", "planned"]:
        errors.append("parity: meta.statuses must be shipped, in_review, planned")
    runtimes = parity.get("runtimes", {})
    if sorted(runtimes) != sorted(RUNTIME_PACKAGES):
        errors.append(
            f"parity: runtimes {sorted(runtimes)} != {sorted(RUNTIME_PACKAGES)}"
        )
    packages = {pkg["id"]: pkg for pkg in versions.get("packages", [])}
    for key in RUNTIME_PACKAGES:
        if key not in runtimes:
            continue
        pkg = packages.get(RUNTIME_PACKAGES[key])
        if pkg is None:
            errors.append(
                f"parity: runtime {key} maps to missing package "
                f"{RUNTIME_PACKAGES[key]!r}"
            )
        elif runtimes[key].get("package") != pkg["package"]["name"]:
            errors.append(
                f"parity: runtime {key} package {runtimes[key].get('package')!r} "
                f"!= registry package {pkg['package']['name']!r}"
            )
        if runtimes[key].get("repo") != (pkg or {}).get("repo"):
            errors.append(
                f"parity: runtime {key} repo {runtimes[key].get('repo')!r} "
                f"!= registry repo {(pkg or {}).get('repo')!r}"
            )
    op_ids = [op["id"] for op in parity.get("operations", [])]
    if len(op_ids) != len(set(op_ids)):
        errors.append("parity: duplicate operation id")
    option_ids = [option["id"] for option in parity.get("options", [])]
    if len(option_ids) != len(set(option_ids)):
        errors.append("parity: duplicate option id")
    for op in parity.get("operations", []):
        for runtime, entry in op.get("runtimes", {}).items():
            if runtime not in RUNTIME_PACKAGES:
                errors.append(f"parity: {op['id']}: unknown runtime {runtime!r}")
            if entry.get("status") not in meta.get("statuses", []):
                errors.append(f"parity: {op['id']}/{runtime}: bad status")
            if entry.get("status") == "shipped" and entry.get("ref"):
                errors.append(
                    f"parity: {op['id']}/{runtime}: shipped entry must not carry a ref"
                )
    return errors


def build_parity_matrix(parity: dict, versions: dict) -> dict:
    generated = copy.deepcopy(parity)
    packages = {pkg["id"]: pkg for pkg in versions["packages"]}
    for key, pkg_id in RUNTIME_PACKAGES.items():
        generated["runtimes"][key]["version"] = packages[pkg_id]["version"]
    generated["meta"]["updated"] = versions["updated"]
    generated["meta"]["corpus_tag"] = versions["corpus"]["tag"]
    return generated


def code(text: str) -> str:
    return f"`{text}`"


def status_cell(entry: dict | None) -> str:
    if entry is None:
        return "—"
    label = STATUS_LABELS.get(entry.get("status"), entry.get("status"))
    ref = entry.get("ref")
    return f"{label} ({ref})" if ref else label


def public_surface(entry: dict) -> str:
    symbols = entry.get("symbols") or []
    commands = entry.get("commands") or []
    parts = []
    if symbols:
        parts.append(", ".join(code(symbol) for symbol in symbols))
    if commands:
        parts.append("commands: " + ", ".join(code(command) for command in commands))
    return "; ".join(parts) if parts else "—"


def render_adoc(manifest: dict) -> str:
    """Port of moxml/canon scripts/parity_matrix_report.rb (byte-identical)."""
    meta = manifest.get("meta", {})
    runtimes = manifest.get("runtimes", {})
    operations = manifest.get("operations", [])
    options = manifest.get("options", [])

    def runtime_name(key: str) -> str:
        return (runtimes.get(key) or {}).get("name") or key

    lines: list[str] = []
    # header
    lines += [
        f"= {meta.get('title') or 'Cross-runtime API parity matrix'}",
        ":toc:",
        ":toclevels: 3",
        "",
        "The canon contract has four runtimes: the Ruby `canon` gem",
        "(the reference implementation), the Rust `canon-rs` crate (the",
        "shared core), the Python `canon-py` bindings and the TypeScript",
        "`canon-ts` wrapper over the canon-rs wasm bundle. This page is the",
        "published parity matrix: every operation canon sells, its status in",
        "each runtime, the public symbols that carry it, and the option",
        "vocabulary each runtime accepts.",
        "",
        f"The machine-readable manifest is `{meta.get('source') or PARITY_REL}`.",
        "This page is generated from it by `scripts/parity_matrix_report.rb`",
        "(`rake parity:report`); each runtime's test suite carries a contract",
        "gate that asserts its shipped surface against the manifest",
        f"(`{meta.get('issue') or 'moxml/canon#455'}`).",
        "",
        "Status key: *shipped* — released on the runtime's main branch and",
        "asserted by its contract gate; *in review* — open pull request;",
        "*planned* — tracked gap; *—* — not offered in that runtime.",
        "",
    ]
    # runtimes table
    rows = []
    for key in RUNTIME_ORDER:
        info = runtimes.get(key)
        if not info:
            continue
        rows.append(
            "| "
            + " | ".join(
                [
                    info.get("name") or key,
                    info.get("repo"),
                    code(info.get("package")),
                    info.get("version"),
                    code(info.get("check")),
                ]
            )
        )
    lines += [
        "== Runtimes",
        "",
        "One row per runtime: its repository, package name, the version the",
        "matrix was written against, and the contract test that pins it.",
        "",
        '[cols="2,2,2,1,3"]',
        "|===",
        "| Runtime | Repository | Package | Version | Contract test",
        "",
        *rows,
        "|===",
        "",
    ]
    # operations matrix
    header_row = ["Operation"] + [runtime_name(key) for key in RUNTIME_ORDER]
    op_rows = []
    for operation in operations:
        cells = [
            status_cell(operation.get("runtimes", {}).get(key))
            for key in RUNTIME_ORDER
        ]
        label = f"{operation['name']} ({code(operation['id'])})"
        op_rows.append("| " + " | ".join([label, *cells]))
    lines += [
        "== Operations",
        "",
        "One row per operation; the status cell is the runtime's posture.",
        "The public surface behind every shipped cell is listed under",
        "<<operation-detail>>.",
        "",
        '[cols="3,2,2,2,2"]',
        "|===",
        f"| {' | '.join(header_row)}",
        "",
        *op_rows,
        "|===",
        "",
    ]
    # operation detail
    lines += ["== Operation detail", ""]
    for operation in operations:
        lines.append(f"=== {operation['name']} ({code(operation['id'])})")
        lines.append("")
        if operation.get("summary"):
            lines.append(operation["summary"])
        lines.append("")
        entries = operation.get("runtimes", {})
        detail_rows = []
        for key in RUNTIME_ORDER:
            entry = entries.get(key)
            if not entry:
                continue
            detail_rows.append(
                "| "
                + " | ".join(
                    [
                        runtime_name(key),
                        status_cell(entry),
                        public_surface(entry),
                        entry.get("note") or "—",
                    ]
                )
            )
        lines.append('[cols="1,1,3,3"]')
        lines.append("|===")
        lines.append("| Runtime | Status | Public surface | Note")
        lines.append("")
        lines += detail_rows
        lines.append("|===")
        lines.append("")
    # options detail
    lines += ["== Options", ""]
    for option in options:
        lines.append(f"=== {option['name']} ({code(option['id'])})")
        lines.append("")
        if option.get("summary"):
            lines.append(option["summary"])
        lines.append("")
        entries = option.get("runtimes", {})
        option_rows = []
        for key in RUNTIME_ORDER:
            entry = entries.get(key)
            if not entry:
                continue
            values = entry.get("values") or []
            option_rows.append(
                "| "
                + " | ".join(
                    [
                        runtime_name(key),
                        status_cell(entry),
                        ", ".join(code(value) for value in values) if values else "—",
                        entry.get("note") or "—",
                    ]
                )
            )
        lines.append('[cols="1,1,3,3"]')
        lines.append("|===")
        lines.append("| Runtime | Status | Values | Note")
        lines.append("")
        lines += option_rows
        lines.append("|===")
        lines.append("")
    # surface notation
    conventions = meta.get("symbol_conventions", {})
    lines += [
        "== Surface notation",
        "",
        "How a symbol in the Public surface column is resolved by each",
        "runtime's contract test:",
        "",
    ]
    for key in RUNTIME_ORDER:
        if key in conventions:
            lines.append(f"* *{runtime_name(key)}* — {conventions[key]}.")
    lines.append("")
    # provenance
    source = meta.get("source") or PARITY_REL
    generator = meta.get("generator") or "scripts/parity_matrix_report.rb"
    schema_version = manifest.get("schema_version", 1)
    lines += [
        "== Provenance",
        "",
        f"* Manifest: `{source}` (schema version {schema_version}).",
        f"* Generator: `{generator}` — regenerate the page with `rake parity:report`.",
        "* Review gates: `spec/canon/docs/parity_matrix_spec.rb` fails when this "
        "page drifts from the manifest; `spec/canon/parity_matrix_spec.rb` asserts "
        "the Ruby surface against every shipped entry.",
        "* Sibling contract tests (each repository fetches the generated manifest "
        "into its test data): `moxml/canon-rs` `tests/parity_surface.rs`, "
        "`moxml/canon-py` `tests/test_parity_surface.py`, `moxml/canon-ts` "
        "`test/parity.test.mjs`.",
        "",
    ]
    return "\n".join(lines).rstrip("\n") + "\n"


def build_pins(versions: dict) -> dict:
    packages = {pkg["id"]: pkg for pkg in versions["packages"]}
    pins = []
    for pin in versions.get("pins", []):
        consumer = packages[pin["consumer"]]
        dependency = packages[pin["dependency"]]
        version = dependency["version"]
        name = dependency["package"]["name"]
        if pin["kind"] == "cargo-dependency":
            snippet = f'{name} = "{version}"'
        elif pin["kind"] == "gemspec-dependency":
            snippet = f'spec.add_dependency "{name}", "~> {version}"'
        elif pin["kind"] == "wasm-release":
            snippet = f"CANON_RS_RELEASE={pin.get('tag_prefix', 'v')}{version}"
        else:
            snippet = None
        pins.append(
            {
                "id": pin["id"],
                "consumer": pin["consumer"],
                "consumer_repo": consumer["repo"],
                "dependency": pin["dependency"],
                "dependency_package": name,
                "dependency_version": version,
                "kind": pin["kind"],
                "policy": pin["policy"],
                "file": pin["file"],
                "snippet": snippet,
            }
        )
    corpus = versions["corpus"]
    corpus_ref = corpus["tag"] if corpus["tag_status"] == "released" else corpus.get(
        "fallback_commit", corpus["tag"]
    )
    return {
        "schema": PINS_SCHEMA,
        "registry": VERSIONS_REL,
        "updated": versions["updated"],
        "corpus": {
            "repo": corpus["repo"],
            "version": corpus["version"],
            "tag": corpus["tag"],
            "tag_status": corpus["tag_status"],
            "fallback_commit": corpus.get("fallback_commit"),
            "ref": corpus_ref,
            "snippet": f"CORPUS_REF={corpus_ref}",
        },
        "pins": pins,
    }


def generate(root: Path, require_schema: bool) -> tuple[dict, list]:
    registry_dir = root / "registry"
    schema_dir = root / "schema"
    versions = load_json(registry_dir / "versions.json")
    parity = load_json(registry_dir / "parity-matrix.json")
    errors = validate_versions(versions, schema_dir, require_schema)
    errors += validate_registry_coherence(versions)
    errors += validate_parity_source(parity, versions)
    if errors:
        return {}, errors
    generated = build_parity_matrix(parity, versions)
    matrix_json = json.dumps(
        generated, indent=2, ensure_ascii=False, sort_keys=True
    ) + "\n"
    return {
        DIST_JSON_REL: matrix_json,
        DIST_ADOC_REL: render_adoc(generated),
        DIST_PINS_REL: json.dumps(build_pins(versions), indent=2, ensure_ascii=False) + "\n",
    }, []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=str(REPO_ROOT),
                        help="repository root (default: repository root)")
    parser.add_argument("--check", action="store_true",
                        help="verify committed dist/ files match the generated bytes")
    parser.add_argument("--require-schema", action="store_true",
                        help="fail unless jsonschema validation runs")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    generated, errors = generate(root, args.require_schema)
    if errors:
        for error in errors:
            print(f"INVALID: {error}", file=sys.stderr)
        return 1
    if args.check:
        drift = []
        for rel, content in generated.items():
            path = root / rel
            if not path.is_file():
                drift.append(f"{rel}: missing (run tools/generate_parity_matrix.py)")
            elif path.read_text(encoding="utf-8") != content:
                drift.append(f"{rel}: differs from the registry (run tools/generate_parity_matrix.py)")
        if drift:
            for item in drift:
                print(f"DRIFT: {item}", file=sys.stderr)
            return 1
        print("OK: dist/parity-matrix.json, dist/parity-matrix.adoc and dist/pins.json are up to date")
        return 0
    for rel, content in generated.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        print(f"wrote {rel}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
