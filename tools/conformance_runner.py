#!/usr/bin/env python3
"""moxml conformance reference runner.

Language-neutral CLI implementing the runner contract of moxml/conformance#1.
It consumes a conformance corpus (corpus.json + manifests/<family>.json +
vectors/<family>/<case>/ raw bytes), drives an implementation adapter over
newline-delimited JSON-RPC 2.0 on stdio, and emits a conformance report
matching schema/conformance-report.schema.json.

No third-party dependencies are required: only the Python 3.9+ standard
library. ``validate --require-schema`` additionally validates the corpus
against the JSON Schema files when the ``jsonschema`` package is installed.

Exit codes
----------
run:      0  every selected case passed or was skipped for a missing capability
          1  at least one selected case failed
          2  usage error, invalid corpus, or the adapter could not be started
validate: 0  corpus is valid
          1  corpus is invalid
list:     0  vectors listed

Adapter protocol (moxml-conformance-adapter/1)
-----------------------------------------------
The adapter is spawned as a child process. Requests and responses are one
JSON object per line on stdin / stdout (UTF-8). Requests carry ``jsonrpc``
"2.0" and a monotonically increasing ``id``.

  initialize
    params: {"protocol": "moxml-conformance-adapter/1",
             "runner": {"name": ..., "version": ...},
             "corpus": {"version": ...}}
    result: {"protocol": "moxml-conformance-adapter/1",
             "implementation": {"name": ..., "version": ..., "language": ...,
                                "digest": optional "sha256:<hex>",
                                "homepage": optional url},
             "capabilities": ["format/json", "spec/rfc8785", ...]}

  execute
    params: {"case": {"id": ..., "family": ..., "operation": ...,
                      "spec": <manifest spec value>,
                      "inputs": {"<name>": {"media_type": ..., "data_b64": ...}},
                      "options": {...}, "hazard": bool}}
    result (one of):
      {"status": "ok", "output_b64": "<base64 of the output bytes>",
       "media_type": optional string}
      {"status": "error",
       "error": {"code": "<canonical error code>",
                 "limit_type": optional string, "message": optional string}}
      {"status": "unsupported", "reason": "..."}

  shutdown
    params: {}
    result: null (the adapter exits)
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import queue
import shlex
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

RUNNER_NAME = "moxml-conformance-runner"
RUNNER_VERSION = "0.1.0"
CORPUS_SCHEMA = "moxml-conformance-corpus/1"
MANIFEST_SCHEMA = "moxml-conformance-manifest/1"
REPORT_SCHEMA = "moxml-conformance-report/1"
ADAPTER_PROTOCOL = "moxml-conformance-adapter/1"

OPERATIONS = (
    "canonicalize",
    "digest",
    "verify",
    "preimage",
    "diff",
    "merge",
    "patch",
    "parse",
    "serialize",
    "validate",
)
STATUSES = ("pass", "fail", "skip")


class RunnerError(Exception):
    """Fatal runner / adapter-session error (exit code 2)."""


class AdapterTimeout(Exception):
    """The adapter did not answer a request within the timeout."""


class AdapterClosed(Exception):
    """The adapter exited or closed its stdout."""


# ---------------------------------------------------------------------------
# Canonical JSON and digests
# ---------------------------------------------------------------------------


def canonical_json(value) -> bytes:
    """The canonical JSON serialization used for every digest in the contract.

    Object keys are sorted, separators are ``,`` and ``:`` with no
    whitespace, non-ASCII characters are emitted as UTF-8, and no trailing
    newline is added. Every language can reproduce it: sort keys by code
    point (which matches UTF-8 byte order), then serialize.
    """
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_ref(data: bytes) -> str:
    return "sha256:" + sha256_hex(data)


def read_bytes(path: Path) -> bytes:
    return path.read_bytes()


# ---------------------------------------------------------------------------
# Corpus model
# ---------------------------------------------------------------------------


class Corpus:
    """An opened conformance corpus: index, manifests, cases and digest."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        index_path = self.root / "corpus.json"
        if not index_path.is_file():
            raise RunnerError(f"not a corpus: {index_path} is missing")
        self.index = json.loads(index_path.read_text(encoding="utf-8"))
        self.version = self.index.get("version", "")
        self.families = []
        self.cases = []
        self._manifest_files = {}
        self._load()

    def _load(self) -> None:
        if self.index.get("schema") != CORPUS_SCHEMA:
            raise RunnerError(
                f"corpus.json schema is {self.index.get('schema')!r}, "
                f"expected {CORPUS_SCHEMA!r}"
            )
        seen = set()
        for entry in self.index.get("families", []):
            family = entry["id"]
            manifest_path = self.root / entry["manifest"]
            if not manifest_path.is_file():
                raise RunnerError(f"manifest missing: {entry['manifest']}")
            raw = read_bytes(manifest_path)
            self._manifest_files[entry["manifest"]] = raw
            manifest = json.loads(raw.decode("utf-8"))
            if manifest.get("schema") != MANIFEST_SCHEMA:
                raise RunnerError(
                    f"{entry['manifest']}: schema is {manifest.get('schema')!r}"
                )
            if manifest.get("family") != family:
                raise RunnerError(
                    f"{entry['manifest']}: family {manifest.get('family')!r} "
                    f"does not match index family {family!r}"
                )
            self.families.append(entry)
            for case in manifest.get("cases", []):
                if case["id"] in seen:
                    raise RunnerError(f"duplicate case id: {case['id']}")
                seen.add(case["id"])
                self.cases.append(
                    {
                        "family": family,
                        "manifest": entry["manifest"],
                        "case": case,
                    }
                )

    def case_inputs(self, case: dict) -> dict:
        """Load the raw input bytes for a case, keyed by input name."""
        inputs = {}
        for name, ref in sorted(case["inputs"].items()):
            inputs[name] = read_bytes(self.root / ref["path"])
        return inputs

    def expected_bytes(self, case: dict) -> bytes | None:
        expected = case["expected"]
        if "output" not in expected:
            return None
        return read_bytes(self.root / expected["output"]["path"])

    def corpus_digest(self) -> str:
        """SHA-256 over the sorted ``{path: sha256}`` map of corpus files.

        Covered: corpus.json, manifests/*.json and every file under
        vectors/. Schemas and tooling are not vector content and do not
        change the corpus digest.
        """
        files = {"corpus.json": sha256_hex(read_bytes(self.root / "corpus.json"))}
        files.update(
            {rel: sha256_hex(raw) for rel, raw in sorted(self._manifest_files.items())}
        )
        vectors_dir = self.root / "vectors"
        if vectors_dir.is_dir():
            for path in sorted(vectors_dir.rglob("*")):
                if path.is_file():
                    rel = path.relative_to(self.root).as_posix()
                    files[rel] = sha256_hex(read_bytes(path))
        return sha256_ref(canonical_json(files))


def load_schema(root: Path, name: str) -> dict:
    return json.loads((root / "schema" / name).read_text(encoding="utf-8"))


def _jsonschema_validate(instance, schema, label: str, errors: list) -> None:
    import jsonschema  # type: ignore

    validator = jsonschema.Draft202012Validator(schema)
    for error in sorted(validator.iter_errors(instance), key=lambda e: list(e.path)):
        path = "/".join(str(part) for part in error.path) or "<root>"
        errors.append(f"{label}: {path}: {error.message}")


def validate_corpus(root: Path, require_schema: bool = False) -> list:
    """Validate corpus.json, the manifests and the vector bytes.

    Returns a list of error strings (empty means valid). JSON Schema
    validation runs when the ``jsonschema`` package is importable, and is
    mandatory with ``require_schema=True``.
    """
    errors: list[str] = []
    try:
        import jsonschema  # noqa: F401

        have_jsonschema = True
    except ImportError:
        have_jsonschema = False
    if require_schema and not have_jsonschema:
        return [
            "jsonschema is not installed (pip install jsonschema) and "
            "--require-schema was given"
        ]

    index_path = root / "corpus.json"
    if not index_path.is_file():
        return [f"{index_path} is missing"]
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"corpus.json: invalid JSON: {exc}"]

    if have_jsonschema:
        _jsonschema_validate(
            index, load_schema(root, "corpus-index.schema.json"), "corpus.json", errors
        )
    else:
        print(
            "warning: jsonschema is not installed; schema validation skipped",
            file=sys.stderr,
        )

    version = index.get("version")
    manifest_schema = load_schema(root, "vector-manifest.schema.json")
    seen_ids: set[str] = set()
    referenced: set[str] = set()
    family_ids = set()

    for entry in index.get("families", []) or []:
        if not isinstance(entry, dict):
            continue
        family = entry.get("id")
        if family in family_ids:
            errors.append(f"corpus.json: duplicate family {family!r}")
        family_ids.add(family)
        manifest_rel = entry.get("manifest")
        manifest_path = root / str(manifest_rel)
        if not manifest_path.is_file():
            errors.append(f"corpus.json: manifest missing: {manifest_rel}")
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"{manifest_rel}: invalid JSON: {exc}")
            continue
        if have_jsonschema:
            _jsonschema_validate(manifest, manifest_schema, str(manifest_rel), errors)
        if manifest.get("family") != family:
            errors.append(
                f"{manifest_rel}: family {manifest.get('family')!r} != index {family!r}"
            )
        if manifest.get("corpus_version") != version:
            errors.append(
                f"{manifest_rel}: corpus_version {manifest.get('corpus_version')!r} "
                f"!= corpus.json version {version!r}"
            )
        cases = manifest.get("cases")
        if not isinstance(cases, list):
            continue
        if entry.get("case_count") != len(cases):
            errors.append(
                f"{manifest_rel}: case_count {entry.get('case_count')} != {len(cases)}"
            )
        hazards = sum(1 for c in cases if isinstance(c, dict) and c.get("hazard"))
        if entry.get("hazard_count") != hazards:
            errors.append(
                f"{manifest_rel}: hazard_count {entry.get('hazard_count')} != {hazards}"
            )
        ops = []
        for case in cases:
            if not isinstance(case, dict):
                continue
            cid = case.get("id", "")
            if cid in seen_ids:
                errors.append(f"{manifest_rel}: duplicate case id {cid!r}")
            seen_ids.add(cid)
            if cid.split("/", 1)[0] != family:
                errors.append(
                    f"{manifest_rel}: case id {cid!r} must be prefixed {family!r}/"
                )
            op = case.get("operation")
            if op not in ops:
                ops.append(op)
            for name, ref in (case.get("inputs") or {}).items():
                if not isinstance(ref, dict):
                    continue
                path = ref.get("path", "")
                referenced.add(path)
                _check_file_ref(root, path, ref, f"{cid} input {name}", errors)
            expected = case.get("expected") or {}
            if "output" in expected and isinstance(expected["output"], dict):
                ref = expected["output"]
                path = ref.get("path", "")
                referenced.add(path)
                data = _check_file_ref(root, path, ref, f"{cid} expected output", errors)
                digest = expected.get("digest")
                if data is not None and digest is not None:
                    if digest.get("value") != sha256_hex(data):
                        errors.append(
                            f"{cid}: expected.digest {digest.get('value')} != "
                            f"sha256 of expected output {sha256_hex(data)}"
                        )
            if case.get("compare") not in (None, "bytes", "json", "digest"):
                errors.append(f"{cid}: unknown compare {case.get('compare')!r}")
            if case.get("hazard") and not (case.get("limits") or {}).get("max_seconds"):
                errors.append(f"{cid}: hazard case must set limits.max_seconds")
        if sorted(ops) != sorted(entry.get("operations") or []):
            errors.append(
                f"{manifest_rel}: operations {sorted(ops)} != index "
                f"{sorted(entry.get('operations') or [])}"
            )

    vectors_dir = root / "vectors"
    if vectors_dir.is_dir():
        for path in sorted(vectors_dir.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            if rel not in referenced:
                errors.append(f"{rel}: vector file is not referenced by any manifest case")
    return errors


def _check_file_ref(root: Path, rel: str, ref: dict, label: str, errors: list):
    path = root / rel
    if not path.is_file():
        errors.append(f"{label}: file missing: {rel}")
        return None
    data = read_bytes(path)
    if ref.get("sha256") != sha256_hex(data):
        errors.append(
            f"{label}: sha256 {ref.get('sha256')} != actual {sha256_hex(data)} ({rel})"
        )
    if "bytes" in ref and ref["bytes"] != len(data):
        errors.append(f"{label}: bytes {ref['bytes']} != actual {len(data)} ({rel})")
    return data


# ---------------------------------------------------------------------------
# Adapter session
# ---------------------------------------------------------------------------


class AdapterSession:
    """A running adapter child process speaking moxml-conformance-adapter/1."""

    def __init__(self, argv: list[str], env: dict | None = None):
        self.argv = argv
        self.env = env
        self.proc: subprocess.Popen | None = None
        self.lines: queue.Queue = queue.Queue()
        self.next_id = 0
        self._reader: threading.Thread | None = None

    def start(self) -> None:
        try:
            self.proc = subprocess.Popen(
                self.argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                env=self.env,
                bufsize=1,
                text=True,
                encoding="utf-8",
            )
        except OSError as exc:
            raise RunnerError(f"cannot start adapter {self.argv!r}: {exc}") from exc
        self.lines = queue.Queue()
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self) -> None:
        assert self.proc is not None and self.proc.stdout is not None
        try:
            for line in self.proc.stdout:
                self.lines.put(line)
        finally:
            self.lines.put(None)

    def call(self, method: str, params: dict, timeout: float):
        if self.proc is None or self.proc.stdin is None:
            raise AdapterClosed("adapter is not running")
        self.next_id += 1
        request_id = self.next_id
        request = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        try:
            self.proc.stdin.write(json.dumps(request, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise AdapterClosed(f"adapter stdin closed: {exc}") from exc
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AdapterTimeout(f"no response to {method} within {timeout:g}s")
            try:
                line = self.lines.get(timeout=remaining)
            except queue.Empty:
                raise AdapterTimeout(f"no response to {method} within {timeout:g}s")
            if line is None:
                raise AdapterClosed("adapter closed stdout")
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                # Adapters may log to stdout; a non-JSON line is not a response.
                continue
            if message.get("id") != request_id:
                continue
            if "error" in message:
                err = message["error"]
                raise RunnerError(
                    f"adapter {method} error: {err.get('message', err)}"
                )
            return message.get("result")

    def initialize(self) -> dict:
        result = self.call(
            "initialize",
            {
                "protocol": ADAPTER_PROTOCOL,
                "runner": {"name": RUNNER_NAME, "version": RUNNER_VERSION},
            },
            timeout=30.0,
        )
        if not isinstance(result, dict):
            raise RunnerError("adapter initialize returned no result object")
        if result.get("protocol") != ADAPTER_PROTOCOL:
            raise RunnerError(
                f"adapter speaks protocol {result.get('protocol')!r}, "
                f"expected {ADAPTER_PROTOCOL!r}"
            )
        implementation = result.get("implementation")
        if not isinstance(implementation, dict) or not {
            "name",
            "version",
            "language",
        } <= set(implementation):
            raise RunnerError(
                "adapter initialize must report implementation "
                "{name, version, language}"
            )
        capabilities = result.get("capabilities", [])
        if not isinstance(capabilities, list) or not all(
            isinstance(c, str) for c in capabilities
        ):
            raise RunnerError("adapter initialize capabilities must be a string list")
        return result

    def close(self) -> None:
        if self.proc is None:
            return
        try:
            if self.proc.poll() is None and self.proc.stdin is not None:
                self.call("shutdown", {}, timeout=5.0)
        except Exception:
            pass
        try:
            self.proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=5.0)
        self.proc = None

    def kill(self) -> None:
        if self.proc is None:
            return
        try:
            self.proc.kill()
            self.proc.wait(timeout=5.0)
        except Exception:
            pass
        self.proc = None


# ---------------------------------------------------------------------------
# Case selection and evaluation
# ---------------------------------------------------------------------------


def select_cases(corpus: Corpus, args) -> list:
    families = set(args.family or [])
    operations = set(args.operation or [])
    required_caps = set(args.capability or [])
    selected = []
    for entry in corpus.cases:
        case = entry["case"]
        if families and entry["family"] not in families:
            continue
        if operations and case["operation"] not in operations:
            continue
        if required_caps and not required_caps <= set(case["capabilities"]):
            continue
        if args.hazards == "exclude" and case["hazard"]:
            continue
        if args.hazards == "only" and not case["hazard"]:
            continue
        selected.append(entry)
    return selected


def selection_descriptor(args) -> dict:
    return {
        "families": sorted(args.family or []),
        "operations": sorted(args.operation or []),
        "capabilities": sorted(args.capability or []),
        "hazards": args.hazards,
        "timeout_seconds": float(args.timeout),
    }


def evaluate_output(case: dict, output: bytes, expected: bytes) -> tuple[bool, str | None]:
    compare = case.get("compare", "bytes")
    if compare == "bytes":
        if output == expected:
            return True, None
        limit = (case.get("limits") or {}).get("max_bytes")
        if limit is not None and len(output) > limit:
            return False, f"output exceeds limits.max_bytes ({len(output)} > {limit})"
        offset = next(
            (i for i, (a, b) in enumerate(zip(output, expected)) if a != b),
            min(len(output), len(expected)),
        )
        return (
            False,
            f"output mismatch: expected {len(expected)} bytes, got "
            f"{len(output)} bytes (first difference at byte {offset})",
        )
    if compare == "json":
        try:
            got = json.loads(output.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return False, f"output is not valid JSON: {exc}"
        want = json.loads(expected.decode("utf-8"))
        if got == want:
            return True, None
        return False, "JSON value mismatch"
    if compare == "digest":
        got = output.decode("ascii", errors="replace").strip().lower()
        want = expected.decode("ascii", errors="replace").strip().lower()
        if got == want:
            return True, None
        return False, f"digest mismatch: expected {want}, got {got}"
    return False, f"unknown compare mode {compare!r}"


def evaluate_error(expected_error: dict, observed: dict) -> tuple[bool, str | None]:
    want_code = str(expected_error.get("code", "")).lower()
    got_code = str(observed.get("code", "")).lower()
    if want_code != got_code:
        return (
            False,
            f"error code mismatch: expected {expected_error.get('code')}, "
            f"got {observed.get('code')}",
        )
    want_type = expected_error.get("limit_type")
    if want_type is not None:
        got_type = str(observed.get("limit_type", "")).lower()
        if want_type.lower() != got_type:
            return (
                False,
                f"limit_type mismatch: expected {want_type}, got {observed.get('limit_type')}",
            )
    needle = expected_error.get("message_contains")
    if needle is not None:
        message = str(observed.get("message", ""))
        if needle not in message:
            return False, f"error message lacks {needle!r}"
    return True, None


def execute_case(session: AdapterSession, corpus: Corpus, entry: dict, args) -> tuple[dict, bool]:
    """Run one case against the adapter. Returns (result, adapter_alive)."""
    case = entry["case"]
    family = entry["family"]
    inputs = corpus.case_inputs(case)
    params = {
        "case": {
            "id": case["id"],
            "family": family,
            "operation": case["operation"],
            "spec": case.get("spec"),
            "inputs": {
                name: {
                    "media_type": case["inputs"][name].get("media_type", "application/octet-stream"),
                    "data_b64": base64.b64encode(data).decode("ascii"),
                }
                for name, data in inputs.items()
            },
            "options": case.get("options") or {},
            "hazard": bool(case.get("hazard")),
        }
    }
    limits = case.get("limits") or {}
    if limits.get("max_seconds") is not None:
        timeout = float(limits["max_seconds"])
    else:
        timeout = float(args.timeout)
    started = time.monotonic()
    alive = True
    try:
        response = session.call("execute", params, timeout=timeout)
        elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
    except AdapterTimeout:
        session.kill()
        alive = False
        return (
            {
                "id": case["id"],
                "family": family,
                "operation": case["operation"],
                "status": "fail",
                "reason": f"timeout after {timeout:g}s",
                "hazard": bool(case.get("hazard")),
                "spec": case.get("spec"),
                "capabilities": list(case["capabilities"]),
                "elapsed_ms": round(timeout * 1000.0, 3),
            },
            alive,
        )
    except AdapterClosed as exc:
        session.kill()
        alive = False
        return (
            {
                "id": case["id"],
                "family": family,
                "operation": case["operation"],
                "status": "fail",
                "reason": f"adapter exited before answering: {exc}",
                "hazard": bool(case.get("hazard")),
                "spec": case.get("spec"),
                "capabilities": list(case["capabilities"]),
                "elapsed_ms": round((time.monotonic() - started) * 1000.0, 3),
            },
            alive,
        )

    result = {
        "id": case["id"],
        "family": family,
        "operation": case["operation"],
        "status": "fail",
        "reason": None,
        "hazard": bool(case.get("hazard")),
        "spec": case.get("spec"),
        "capabilities": list(case["capabilities"]),
        "elapsed_ms": elapsed_ms,
    }
    if not isinstance(response, dict):
        result["reason"] = "adapter returned no result object"
        return result, alive
    status = response.get("status")
    expected = case["expected"]
    if status == "unsupported":
        result["reason"] = (
            "adapter returned unsupported after declaring the required "
            f"capabilities: {response.get('reason', '')}"
        ).strip()
        return result, alive
    if status == "error":
        observed = response.get("error") or {}
        if "error" in expected:
            ok, reason = evaluate_error(expected["error"], observed)
        else:
            message = str(observed.get("message", ""))[:120]
            ok, reason = False, f"unexpected error {observed.get('code')}: {message}".strip()
        result["status"] = "pass" if ok else "fail"
        result["reason"] = reason
        return result, alive
    if status != "ok":
        result["reason"] = f"adapter returned unknown status {status!r}"
        return result, alive
    if "output" not in expected:
        result["reason"] = (
            f"expected error {expected['error'].get('code')}, got output"
        )
        return result, alive
    output_b64 = response.get("output_b64")
    if not isinstance(output_b64, str):
        result["reason"] = "adapter ok result lacks output_b64"
        return result, alive
    try:
        output = base64.b64decode(output_b64, validate=True)
    except Exception as exc:
        result["reason"] = f"adapter output_b64 is not valid base64: {exc}"
        return result, alive
    expected_bytes = corpus.expected_bytes(case)
    ok, reason = evaluate_output(case, output, expected_bytes)
    result["status"] = "pass" if ok else "fail"
    result["reason"] = reason
    return result, alive


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def report_projection(report: dict) -> dict:
    """The deterministic projection of a report that ``report_digest`` binds.

    Excludes ``generated_at``, per-result timings, adapter messages and the
    digest itself. Results are sorted by case id so the digest is
    independent of manifest iteration order.
    """
    implementation = report["implementation"]
    implementation_projection = {
        key: implementation[key]
        for key in ("name", "version", "language", "digest")
        if key in implementation
    }
    return {
        "schema": report["schema"],
        "corpus": {
            "tag": report["corpus"]["tag"],
            "version": report["corpus"]["version"],
            "digest": report["corpus"]["digest"],
        },
        "runner": {
            "name": report["runner"]["name"],
            "version": report["runner"]["version"],
        },
        "implementation": implementation_projection,
        "capabilities": sorted(report["capabilities"]),
        "selection": report["selection"],
        "summary": report["summary"],
        "results": [
            {
                "id": item["id"],
                "family": item["family"],
                "operation": item["operation"],
                "status": item["status"],
                "reason": item.get("reason"),
                "hazard": item["hazard"],
            }
            for item in sorted(report["results"], key=lambda item: item["id"])
        ],
    }


def compute_report_digest(report: dict) -> str:
    return sha256_ref(canonical_json(report_projection(report)))


def build_report(
    corpus: Corpus,
    results: list,
    implementation: dict,
    capabilities: list,
    args,
    corpus_tag: str,
    corpus_commit: str | None,
) -> dict:
    summary = {
        "total": len(results),
        "passed": sum(1 for r in results if r["status"] == "pass"),
        "failed": sum(1 for r in results if r["status"] == "fail"),
        "skipped": sum(1 for r in results if r["status"] == "skip"),
    }
    corpus_block = {
        "tag": corpus_tag,
        "version": corpus.version,
        "digest": corpus.corpus_digest(),
    }
    if corpus_commit:
        corpus_block["commit"] = corpus_commit
    report = {
        "schema": REPORT_SCHEMA,
        "generated_at": datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
        "corpus": corpus_block,
        "runner": {"name": RUNNER_NAME, "version": RUNNER_VERSION},
        "implementation": implementation,
        "capabilities": sorted(capabilities),
        "selection": selection_descriptor(args),
        "summary": summary,
        "results": results,
    }
    report["report_digest"] = compute_report_digest(report)
    return report


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def cmd_validate(args) -> int:
    root = Path(args.corpus).resolve()
    errors = validate_corpus(root, require_schema=args.require_schema)
    if errors:
        for error in errors:
            print(f"INVALID: {error}", file=sys.stderr)
        return 1
    corpus = Corpus(root)
    print(
        f"OK: {len(corpus.families)} families, {len(corpus.cases)} cases, "
        f"corpus {corpus.version}, digest {corpus.corpus_digest()}"
    )
    return 0


def cmd_digest(args) -> int:
    corpus = Corpus(Path(args.corpus).resolve())
    print(corpus.corpus_digest())
    return 0


def cmd_list(args) -> int:
    corpus = Corpus(Path(args.corpus).resolve())
    selected = select_cases(corpus, args)
    rows = [
        {
            "id": entry["case"]["id"],
            "family": entry["family"],
            "operation": entry["case"]["operation"],
            "hazard": bool(entry["case"].get("hazard")),
            "capabilities": entry["case"]["capabilities"],
            "spec": entry["case"].get("spec"),
        }
        for entry in selected
    ]
    if args.json:
        json.dump(rows, sys.stdout, indent=2, ensure_ascii=False)
        sys.stdout.write("\n")
    else:
        for row in rows:
            hazard = " [hazard]" if row["hazard"] else ""
            print(f"{row['id']}\t{row['operation']}{hazard}")
        print(f"{len(rows)} cases", file=sys.stderr)
    return 0


def cmd_run(args) -> int:
    root = Path(args.corpus).resolve()
    errors = validate_corpus(root, require_schema=False)
    if errors:
        for error in errors:
            print(f"INVALID: {error}", file=sys.stderr)
        return 2
    corpus = Corpus(root)
    selected = select_cases(corpus, args)
    argv = shlex.split(args.adapter) if isinstance(args.adapter, str) else list(args.adapter)
    if not argv:
        print("error: --adapter is empty", file=sys.stderr)
        return 2
    env = os.environ.copy()
    for item in args.adapter_env or []:
        key, _, value = item.partition("=")
        env[key] = value

    session = AdapterSession(argv, env=env)
    session.start()
    try:
        init = session.initialize()
        implementation = dict(init["implementation"])
        if args.implementation_name:
            implementation["name"] = args.implementation_name
        if args.implementation_version:
            implementation["version"] = args.implementation_version
        if args.implementation_language:
            implementation["language"] = args.implementation_language
        if args.implementation_digest:
            implementation["digest"] = args.implementation_digest
        implementation.setdefault("adapter", " ".join(argv))
        capabilities = sorted(set(init.get("capabilities", [])))
        adapter_caps = set(capabilities)

        results = []
        for entry in selected:
            case = entry["case"]
            missing = sorted(set(case["capabilities"]) - adapter_caps)
            if missing:
                results.append(
                    {
                        "id": case["id"],
                        "family": entry["family"],
                        "operation": case["operation"],
                        "status": "skip",
                        "reason": "missing capability: " + ", ".join(missing),
                        "hazard": bool(case.get("hazard")),
                        "spec": case.get("spec"),
                        "capabilities": list(case["capabilities"]),
                    }
                )
                continue
            if session.proc is None or session.proc.poll() is not None:
                session.close()
                session.start()
                session.initialize()
            result, alive = execute_case(session, corpus, entry, args)
            results.append(result)
            if not alive:
                session.close()
                session.start()
                session.initialize()
    except RunnerError as exc:
        session.kill()
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        session.close()

    corpus_tag = args.corpus_tag or os.environ.get("CORPUS_TAG") or f"v{corpus.version}"
    corpus_commit = args.corpus_commit or os.environ.get("CORPUS_COMMIT")
    report = build_report(
        corpus, results, implementation, capabilities, args, corpus_tag, corpus_commit
    )
    text = json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    if args.out and args.out != "-":
        Path(args.out).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)

    summary = report["summary"]
    print(
        f"{summary['passed']}/{summary['total']} passed, {summary['failed']} failed, "
        f"{summary['skipped']} skipped; report digest {report['report_digest']}",
        file=sys.stderr,
    )
    if summary["failed"] > 0:
        return 1
    if args.fail_on_skip and summary["skipped"] > 0:
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=RUNNER_NAME,
        description="moxml conformance corpus runner (runner contract v1)",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"{RUNNER_NAME} {RUNNER_VERSION}",
    )
    parser.add_argument(
        "--corpus",
        default=os.environ.get("CONFORMANCE_CORPUS", "."),
        help="corpus root directory (default: $CONFORMANCE_CORPUS or .)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    validate = sub.add_parser("validate", help="validate corpus, manifests and vectors")
    validate.add_argument(
        "--require-schema",
        action="store_true",
        help="fail unless jsonschema is installed and schema validation runs",
    )
    validate.set_defaults(func=cmd_validate)

    digest = sub.add_parser("digest", help="print the corpus digest")
    digest.set_defaults(func=cmd_digest)

    def add_filters(p):
        p.add_argument("--family", action="append", help="select a family (repeatable)")
        p.add_argument(
            "--operation", action="append", choices=OPERATIONS, help="select an operation"
        )
        p.add_argument(
            "--capability",
            action="append",
            help="select cases requiring this capability (repeatable)",
        )
        p.add_argument(
            "--hazards",
            choices=("include", "exclude", "only"),
            default="include",
            help="include (default), exclude or only hazard cases",
        )

    list_parser = sub.add_parser("list", help="list selected cases")
    add_filters(list_parser)
    list_parser.add_argument("--json", action="store_true", help="JSON output")
    list_parser.set_defaults(func=cmd_list)

    run = sub.add_parser("run", help="run a manifest subset through an adapter")
    add_filters(run)
    run.add_argument(
        "--adapter",
        required=True,
        help="adapter command line, e.g. 'ruby tools/adapters/canon_ruby.rb'",
    )
    run.add_argument(
        "--adapter-env",
        action="append",
        metavar="KEY=VALUE",
        help="environment variable for the adapter (repeatable)",
    )
    run.add_argument("--out", help="report output path (default stdout)")
    run.add_argument(
        "--timeout",
        type=float,
        default=15.0,
        help="default per-case timeout in seconds (default 15)",
    )
    run.add_argument("--implementation-name", help="override implementation name")
    run.add_argument("--implementation-version", help="override implementation version")
    run.add_argument("--implementation-language", help="override implementation language")
    run.add_argument(
        "--implementation-digest",
        help="artifact digest bound into the report (sha256:<hex>)",
    )
    run.add_argument("--corpus-tag", help="corpus tag recorded in the report")
    run.add_argument("--corpus-commit", help="corpus commit recorded in the report")
    run.add_argument(
        "--fail-on-skip",
        action="store_true",
        help="treat capability-skipped cases as a failure (full-conformance gate)",
    )
    run.set_defaults(func=cmd_run)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
