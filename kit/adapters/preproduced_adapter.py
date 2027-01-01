#!/usr/bin/env python3
"""Pre-produced-outputs adapter for the moxml conformance kit.

Serves pre-computed case outcomes to the runner, so an implementation that
cannot (or does not want to) expose a live adapter process can still be
measured by the kit: produce one file per case and let the runner score,
report and certify it.

Usage:
    python3 preproduced_adapter.py --outputs DIR

DIR is a directory with an ``adapter.json`` metadata file:

    {
      "implementation": {"name": "my-impl", "version": "1.2.3",
                         "language": "go", "digest": "sha256:..."},
      "capabilities": ["format/json", "operation/canonicalize", "spec/rfc8785"]
    }

and one file per case, named from the case id with ``/`` replaced by
``__``:

    <case__id>.bin          content = the adapter's output bytes
    <case__id>.error.json   {"code": "...", "limit_type"?: "...", "message"?: "..."}

A case with neither file is answered ``unsupported``. Files are read on
demand, so outputs may be produced incrementally.
"""
import argparse
import base64
import json
import sys
from pathlib import Path

PROTOCOL = "moxml-conformance-adapter/1"


def respond(request_id, result):
    sys.stdout.write(
        json.dumps({"jsonrpc": "2.0", "id": request_id, "result": result}) + "\n"
    )
    sys.stdout.flush()


def answer(outputs_dir: Path, implementation: dict, capabilities: list, case: dict):
    stem = case["id"].replace("/", "__")
    error_path = outputs_dir / f"{stem}.error.json"
    if error_path.is_file():
        return {"status": "error", "error": json.loads(error_path.read_text(encoding="utf-8"))}
    output_path = outputs_dir / f"{stem}.bin"
    if output_path.is_file():
        data = output_path.read_bytes()
        return {
            "status": "ok",
            "output_b64": base64.b64encode(data).decode("ascii"),
            "media_type": "application/octet-stream",
        }
    return {"status": "unsupported", "reason": f"no pre-produced output for {case['id']}"}


def main() -> int:
    parser = argparse.ArgumentParser(description="pre-produced outputs adapter")
    parser.add_argument("--outputs", required=True, help="directory of pre-produced outputs")
    args = parser.parse_args()
    outputs_dir = Path(args.outputs).resolve()
    metadata_path = outputs_dir / "adapter.json"
    metadata = (
        json.loads(metadata_path.read_text(encoding="utf-8"))
        if metadata_path.is_file()
        else {"implementation": {"name": "preproduced", "version": "0", "language": "unknown"},
              "capabilities": []}
    )
    implementation = metadata.get("implementation", {})
    capabilities = metadata.get("capabilities", [])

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
                    "implementation": implementation,
                    "capabilities": capabilities,
                },
            )
        elif method == "execute":
            respond(
                request_id,
                answer(outputs_dir, implementation, capabilities, params.get("case") or {}),
            )
        elif method == "shutdown":
            respond(request_id, None)
            break
        else:
            respond(request_id, None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
