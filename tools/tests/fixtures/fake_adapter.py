#!/usr/bin/env python3
"""Protocol self-test adapter for the runner unit tests (NOT a conformance
implementation of anything). Exercises the adapter protocol branches:
ok, error, unsupported, crash and timeout."""
import base64
import json
import sys
import time

CAPABILITIES = [
    "format/text",
    "operation/canonicalize",
    "operation/digest",
]


def respond(request_id, result):
    sys.stdout.write(
        json.dumps({"jsonrpc": "2.0", "id": request_id, "result": result}) + "\n"
    )
    sys.stdout.flush()


def output(data: bytes, media="text/plain"):
    return {
        "status": "ok",
        "output_b64": base64.b64encode(data).decode("ascii"),
        "media_type": media,
    }


for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    request = json.loads(line)
    request_id = request["id"]
    method = request["method"]
    params = request.get("params", {})
    if method == "initialize":
        respond(
            request_id,
            {
                "protocol": "moxml-conformance-adapter/1",
                "implementation": {
                    "name": "fake-self-test",
                    "version": "0.1.0",
                    "language": "python",
                },
                "capabilities": CAPABILITIES,
            },
        )
    elif method == "shutdown":
        respond(request_id, None)
        break
    elif method == "execute":
        case = params["case"]
        case_id = case["id"]
        data = base64.b64decode(case["inputs"]["input"]["data_b64"])
        if case_id == "demo/pass":
            respond(request_id, output(data))
        elif case_id == "demo/fail":
            respond(request_id, output(b"wrong"))
        elif case_id == "demo/error-pass":
            respond(
                request_id,
                {
                    "status": "error",
                    "error": {"code": "duplicate_key", "message": "dup"},
                },
            )
        elif case_id == "demo/error-fail":
            respond(
                request_id,
                {"status": "error", "error": {"code": "non_finite"}},
            )
        elif case_id == "demo/limit-pass":
            respond(
                request_id,
                {
                    "status": "error",
                    "error": {
                        "code": "CANON_MAX_DEPTH",
                        "limit_type": "document_depth",
                        "message": "depth exceeded",
                    },
                },
            )
        elif case_id == "demo/unsupported":
            respond(request_id, {"status": "unsupported", "reason": "nope"})
        elif case_id == "demo/json-compare":
            respond(request_id, output(b'{"b": 2, "a": [1, 2]}'))
        elif case_id == "demo/digest-compare":
            respond(request_id, output(data.upper()))
        elif case_id == "demo/timeout":
            time.sleep(5)
            respond(request_id, output(data))
        elif case_id == "demo/crash":
            sys.stdout.close()
            sys.exit(1)
        elif case_id == "demo/after-restart":
            respond(request_id, output(data))
        else:
            respond(request_id, {"status": "unsupported", "reason": "unknown case"})
    else:
        respond(request_id, None)
