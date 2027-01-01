#!/usr/bin/env python3
"""Non-canon reference adapter for the moxml conformance kit:
XML canonicalization and digest backed by lxml (libxml2), not canon.

Speaks moxml-conformance-adapter/1 over newline-delimited JSON-RPC 2.0 on
stdio. It implements the W3C Canonical XML 1.0/1.1 and Exclusive C14N
profiles (specification bytes: inter-element whitespace retained, DTD
ATTLIST default attributes applied), plus SHA-256 of the canonical form.
It does NOT implement node-set (XPath) subset canonicalization and does
not claim the canon W1.1 comparison canonical form, so those cases are
reported as capability skips by the runner.

Install: pip install lxml
"""
import base64
import hashlib
import io
import json
import sys
from pathlib import Path

try:
    from lxml import etree
except ImportError:
    print("lxml is not installed (pip install lxml)", file=sys.stderr)
    sys.exit(1)

PROTOCOL = "moxml-conformance-adapter/1"

CAPABILITIES = [
    "format/xml",
    "operation/canonicalize",
    "operation/digest",
    "profile/spec-bytes",
    "spec/c14n-1.0",
    "spec/c14n-1.1",
    "spec/exc-c14n",
]


def implementation_digest() -> str:
    """Bind the adapter script and the lxml (libxml2) engine version."""
    h = hashlib.sha256()
    h.update(Path(__file__).read_bytes())
    h.update(b"\x00lxml==" + etree.__version__.encode("ascii"))
    return "sha256:" + h.hexdigest()


def canonicalize(case):
    options = case.get("options") or {}
    if options.get("format") not in (None, "xml"):
        return {"status": "unsupported", "reason": "only format/xml is supported"}
    if options.get("mode") == "subset" or options.get("xpath"):
        return {
            "status": "unsupported",
            "reason": "node-set subset canonicalization is not implemented",
        }
    raw = base64.b64decode(case["inputs"]["input"]["data_b64"])
    parser = etree.XMLParser(
        load_dtd=True,
        attribute_defaults=True,
        no_network=True,
        resolve_entities=False,
        huge_tree=False,
    )
    tree = etree.parse(io.BytesIO(raw), parser)
    exclusive = options.get("mode") == "exclusive"
    kwargs = {
        "method": "c14n",
        "with_comments": bool(options.get("with_comments")),
        "exclusive": exclusive,
    }
    if exclusive:
        prefixes = options.get("inclusive_ns_prefixes")
        if prefixes:
            kwargs["inclusive_ns_prefixes"] = list(prefixes)
    return etree.tostring(tree, **kwargs)


def digest(case):
    options = case.get("options") or {}
    if options.get("format") not in (None, "xml"):
        return {"status": "unsupported", "reason": "only format/xml is supported"}
    canonical = canonicalize(case)
    if isinstance(canonical, dict):
        return canonical
    return hashlib.sha256(canonical).hexdigest().encode("ascii")


def respond(request_id, result):
    sys.stdout.write(
        json.dumps({"jsonrpc": "2.0", "id": request_id, "result": result}) + "\n"
    )
    sys.stdout.flush()


def execute(case):
    try:
        if case["operation"] == "canonicalize":
            output = canonicalize(case)
        elif case["operation"] == "digest":
            output = digest(case)
        else:
            return {
                "status": "unsupported",
                "reason": f"operation {case['operation']!r}",
            }
        if isinstance(output, dict):
            return output
        return {
            "status": "ok",
            "output_b64": base64.b64encode(output).decode("ascii"),
            "media_type": "application/xml"
            if case["operation"] == "canonicalize"
            else "text/plain",
        }
    except etree.XMLSyntaxError as exc:
        return {"status": "error", "error": {"code": "malformed_xml", "message": str(exc)}}
    except Exception as exc:  # pragma: no cover - defensive
        return {
            "status": "error",
            "error": {"code": "implementation_error", "message": f"{type(exc).__name__}: {exc}"},
        }


for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    request = json.loads(line)
    request_id = request.get("id")
    method = request.get("method")
    params = request.get("params") or {}
    if method == "initialize":
        respond(
            request_id,
            {
                "protocol": PROTOCOL,
                "implementation": {
                    "name": "lxml-libxml2-c14n",
                    "version": etree.__version__,
                    "language": "python",
                    "homepage": "https://lxml.de/",
                    "digest": implementation_digest(),
                },
                "capabilities": CAPABILITIES,
            },
        )
    elif method == "execute":
        respond(request_id, execute(params.get("case") or {}))
    elif method == "shutdown":
        respond(request_id, None)
        break
    else:
        respond(request_id, None)
