# moxml conformance corpus

Normative conformance vectors and manifests for the canon/moxml contract:
canonical forms, canonical digests, signing preimages, schema-aware
diff/merge semantics, hazard behaviour and cross-runtime identity.

The corpus is the single source of truth. Implementations do not define
conformance by their own test suites: they are measured against a pinned
corpus tag with the runner contract below, and the resulting report is the
release gate (see [Release-gate contract](#release-gate-contract)).

Engine SPI semantics are defined in leptris/leptris#2687. Tracking issues:
moxml/conformance#1 (bootstrap), #2 (migration and consumer pinning),
#3 (version registry and parity matrix), #4 (standards horizon),
#5 (hazard vectors), #6 (external conformance kit).

## Repository layout

```
corpus.json                      corpus index: version, families, counts
manifests/<family>.json          one vector manifest per family
vectors/<family>/<case>/         raw input and expected bytes, one dir per case
registry/
  versions.json                  version registry (moxml/conformance#3)
  parity-matrix.json             canonical API parity source
  standards-horizon.json         standards-horizon registry (moxml/conformance#4)
  standards-horizon.coverage.json generated coverage report (do not edit)
dist/
  parity-matrix.json             generated parity manifest (do not edit)
  parity-matrix.adoc             generated parity page (do not edit)
  pins.json                      generated dependency-pin snippets (do not edit)
docs/registry.md                 version registry / parity / skew update flow
docs/standards-horizon.md        generated standards-horizon page (do not edit)
docs/standards-horizon-review.md quarterly review process
schema/
  corpus-index.schema.json       JSON Schema (draft 2020-12) for corpus.json
  vector-manifest.schema.json    JSON Schema (draft 2020-12) for manifests
  conformance-report.schema.json JSON Schema (draft 2020-12) for reports
  standards-horizon.schema.json  JSON Schema (draft 2020-12) for the horizon registry
  versions.schema.json           JSON Schema (draft 2020-12) for versions.json
tools/
  conformance_runner.py          reference runner (stdlib-only Python 3.9+)
  verify_report.py               report verification and release-gate check
  generate_horizon_coverage.py   horizon coverage/docs generator + cross-check
  generate_parity_matrix.py      parity matrix and pin-snippet generator
  check_skew.py                  cross-repo version and pin skew check
  update_registry_releases.py    refresh released state from package registries
  adapters/canon_ruby.rb         reference adapter over the Ruby canon gem
  tests/                         runner, registry and skew unit tests (unittest)
.github/workflows/ci.yml         schema validation, unit tests, reference run
.github/workflows/skew.yml       scheduled cross-repo skew and release checks
.github/workflows/release.yml    tag-triggered corpus release
```

## Quick start

```bash
# 1. Validate the corpus against the JSON Schemas and its own digest pins.
python3 -m pip install jsonschema          # validation dependency only
python3 tools/conformance_runner.py validate --require-schema

# 2. Run the whole corpus through an implementation adapter.
gem install canon -v 0.3.157 --no-document
python3 tools/conformance_runner.py run \
  --adapter "ruby tools/adapters/canon_ruby.rb" \
  --out conformance-report.json

# 3. Verify the report and apply the release gate.
python3 tools/verify_report.py conformance-report.json --corpus . --strict
```

The runner needs no third-party packages (Python 3.9+ standard library
only). `jsonschema` is installed in CI and recommended locally for schema
validation.

## Registries

### Version registry and parity matrix (`registry/versions.json`)

`registry/versions.json` (`moxml-versions/1`, schema
`schema/versions.schema.json`) is the single source of truth for every
package in the program — engines and bindings, moxml runtimes and canon
runtimes — with repo, language, package name, current source version,
released status, corpus tag, manifest probes and the enforced dependency
pins. `registry/parity-matrix.json` is the canonical API parity source.

`tools/generate_parity_matrix.py` validates both, injects runtime
versions from the registry and regenerates `dist/parity-matrix.json`,
`dist/parity-matrix.adoc` and `dist/pins.json`; CI fails on drift.
`tools/check_skew.py` compares package manifests, lockfiles and
dependency pins (exact-current pins such as canon-py → canon-rs and the
canon-ts wasm release, plus Cargo/Ruby ranges) against the registry and
fails on mismatch or a stale pin. `tools/update_registry_releases.py`
refreshes the published-release state from rubygems/crates.io/npm/PyPI.
The scheduled `skew` workflow runs the GitHub skew check, the generated
artifact drift check and the released-state check. The update flow and
pin-bump procedure are documented in `docs/registry.md`.

### Standards horizon (`registry/standards-horizon.json`)

The standards-horizon registry is the single source of truth for 2027
standards versions, publication status, enforcement deadlines and corpus
coverage (moxml/conformance#4). Roadmaps, corpus coverage, tests and the
website (moxml/moxml.github.io#78) read it instead of hard-coded dates.

Each entry carries `id`, `family`, `standard`, `version`, `status`,
`publication_date`, `target_date`, `deadlines[]` (`date`, `kind`,
`jurisdiction`, `note`), `jurisdictions`, `url`, `corpus` (`families`,
`coverage`, `gaps`), `owner` and `last_reviewed`. The schema is
`schema/standards-horizon.schema.json`.

`tools/generate_horizon_coverage.py` cross-checks every entry's declared
coverage against the corpus manifests and regenerates the derived
artifacts:

```bash
python3 tools/generate_horizon_coverage.py --require-schema   # regenerate
python3 tools/generate_horizon_coverage.py --check --require-schema
```

- `registry/standards-horizon.coverage.json` — machine-readable coverage
  report (`moxml-standards-horizon-coverage/1`): per-entry case counts by
  family, computed coverage, gaps, sorted deadlines, plus the corpus
  version/digest it was computed against.
- `docs/standards-horizon.md` — generated human-readable view.
- Never edit the generated files by hand; CI fails on drift.

Coverage is computed, not asserted: `covered` means the listed corpus
families carry cases and no gaps are declared; `partial` means cases
exist but gaps are declared; `none` means no listed family or no cases.
A declared `corpus.coverage` that disagrees with the computation is an
error.

**Quarterly review.** The review cadence is quarterly; `review.
next_review_due` in the registry is a hard CI gate — generation fails
when the date passes until the review is performed and the review block
advanced. The full procedure is in `docs/standards-horizon-review.md`.

## Vector model

Each family has one manifest (`manifests/<family>.json`) and one directory
per case under `vectors/<family>/<case>/`. Every vector file is raw bytes;
nothing is stored base64 or hex in the manifest — hex is only used inside
`provenance`/`notes` prose where a source is hex-defined (e.g. an IEEE 754
bit pattern).

### Manifest

```json
{
  "schema": "moxml-conformance-manifest/1",
  "family": "jcs",
  "corpus_version": "0.1.0",
  "title": "JSON Canonicalization Scheme (RFC 8785 / OSTERA TS 1000 v1.0)",
  "spec": { "standard": "RFC 8785 + OSTERA TS 1000 v1.0", "section": "§3.2", "url": "https://pub.ostera.org/jcs/v1.0/" },
  "provenance": { "source": "...", "url": "...", "commit": "..." },
  "license": "BSD-2-Clause",
  "cases": [
    {
      "id": "jcs/worked-example",
      "operation": "canonicalize",
      "spec": { "standard": "RFC 8785 + OSTERA TS 1000 v1.0", "section": "§3.2.2–§3.2.4" },
      "inputs": {
        "input": { "path": "vectors/jcs/worked-example/input.json", "sha256": "…", "bytes": 214, "media_type": "application/json" }
      },
      "expected": {
        "output": { "path": "vectors/jcs/worked-example/expected.json", "sha256": "…", "bytes": 135, "media_type": "application/json" }
      },
      "options": { "format": "json", "lane": "jcs" },
      "capabilities": ["format/json", "operation/canonicalize", "spec/oster-ts-1000", "spec/rfc8785"],
      "hazard": false,
      "provenance": { "source": "moxml JCS conformance vectors (worked-example)" }
    }
  ]
}
```

Case fields (all required unless noted):

| Field | Meaning |
| --- | --- |
| `id` | `<family>/<case>` — prefix must equal the family id; unique corpus-wide |
| `operation` | one of `canonicalize`, `digest`, `verify`, `preimage`, `diff`, `merge`, `parse`, `serialize`, `validate` |
| `spec` | string or `{standard, section, url?}` — the normative source and section |
| `inputs` | named input file refs (at least one); names are operation-defined (`input`, `header`, `payload`, `context:<url>`, `expand_context`, …) |
| `options` | operation parameters, forwarded verbatim to the adapter (e.g. `format`, `lane`, `mode`, `with_comments`, `xpath`, `inclusive_ns_prefixes`, `base`, `rdfDirection`, `input_kind`) |
| `expected` | `{ "output": fileRef, "digest"?: {algorithm:"sha-256", value} }` or `{ "error": { "kind": "limit"\|"refusal", "code": "...", "limit_type"?: "...", "message_contains"?: "..." } }` |
| `compare` | optional: `bytes` (default), `json` (parsed JSON equality) or `digest` (lowercase hex equality) |
| `normalization` | optional: what the implementation is allowed/required to normalize |
| `capabilities` | capability tokens required to be held to this case (see below) |
| `hazard` | true for adversarial/bounded-resource vectors; then `limits.max_seconds` is required |
| `limits` | `{ "max_seconds": n, "max_bytes"?: n, "max_memory_bytes"?: n }` |
| `provenance` | `{ "source": "...", "url"?, "commit"?, "note"? }` |
| `license` | optional per-case licence override (default: manifest licence) |
| `notes` | optional free text |

A file ref is `{path, sha256, bytes?, media_type?, encoding?}` where `path`
is `vectors/<family>/<case>/<name>`. `sha256` and `bytes` are verified by
`validate`; `expected.digest`, when present, must equal the SHA-256 of the
expected output bytes.

### Capabilities

Capabilities are namespaced tokens `<namespace>/<name>`:

* `operation/<operation>` — the operation the case exercises.
* `format/<format>` — `json`, `xml`, `html`, `yaml`, `toml`, `cbor`,
  `nquads`, `jsonld`, `jws`, `jwk`, `cose`, `c2pa`, `a2a`, `scitt`.
* `spec/<spec>` — `rfc8785`, `oster-ts-1000`, `c14n-1.0`, `c14n-1.1`,
  `exc-c14n`, `c14n-subset`, `canon-c14n-w1.1`, `rdfc-1.0`, `rfc8949`,
  `jsonld-1.1`, `jsonld-1.2`, `rfc7515`, `rfc7638`, `rfc9052`, `c2pa-2.2`,
  `a2a-1.0`, `scitt`, `data-integrity`.
* `profile/<name>` — a canonical-form profile, where a case needs one.
  `profile/spec-bytes` means the implementation emits the specification's
  canonical bytes (for W3C C14N 1.1: inter-element whitespace retained and
  DTD ATTLIST default attributes applied); an implementation whose canonical
  form normalizes those (e.g. canon's W1.1 comparison form) must not claim
  it, and the case is reported as a capability skip.
* `selection/xpath-subset` — node-set (XPath) subset canonicalization.
* `hazard/bounded` — the implementation enforces the bounded-resource
  guarantee required by hazard vectors.

An adapter declares the capabilities it holds in its `initialize`
response. A case whose required capabilities are not a subset of the
adapter's declared capabilities is reported `skip` with reason
`missing capability: <tokens>`; it is neither a pass nor a failure. This is
how partial conformance is reported truthfully: an implementation claims
only the capabilities it implements, and the report shows exactly which
cases that leaves unverified.

### Error model

Two expected-error kinds:

* `refusal` — the input is rejected by the specification or a documented
  strict surface. `code` is a refusal reason in snake_case: `duplicate_key`,
  `lone_surrogate`, `non_finite`, `integer_out_of_range`, `invalid_utf8`,
  `malformed_json`, `malformed_cbor`, `malformed_toml`, `jsonld_error`,
  `rdfc_work_budget`.
* `limit` — a resource bound was exceeded and the implementation must fail
  fast with a structured error naming the limit. `code` is the canonical
  limit name (uppercase), e.g. `CANON_MAX_FILE_SIZE`,
  `CANON_MAX_NODE_COUNT`, `CANON_MAX_DEPTH`, `CANON_MAX_ENTITY_EXPANSION`.
  `limit_type` is an optional finer taxonomy token (e.g. `document_depth`).
  The engine → moxml → canon limit-name mapping lives in the hazard vector
  family documentation (moxml/conformance#5).

The adapter returns `{"status":"error","error":{"code":…,"limit_type"?…,"message"?…}}`;
the runner compares `code` case-insensitively, `limit_type` when the case
pins one, and `message_contains` when present.

## Adapter protocol (moxml-conformance-adapter/1)

The runner spawns the adapter command as a child process and speaks
newline-delimited JSON-RPC 2.0 (one JSON object per line, UTF-8) on
stdin/stdout. Adapters may log to stderr; non-JSON stdout lines are ignored.

### `initialize`

Request params:

```json
{ "protocol": "moxml-conformance-adapter/1",
  "runner": { "name": "moxml-conformance-runner", "version": "0.1.0" } }
```

Result:

```json
{ "protocol": "moxml-conformance-adapter/1",
  "implementation": {
    "name": "canon",
    "version": "0.3.157",
    "language": "ruby",
    "digest": "sha256:<hex of the implementation artifact>",
    "homepage": "https://github.com/moxml/canon"
  },
  "capabilities": ["format/json", "operation/canonicalize", "spec/rfc8785"] }
```

`implementation.name`, `version` and `language` are required; `digest` and
`homepage` are optional. The `digest` binds a compatibility claim to the
exact artifact (see moxml/conformance#6).

### `execute`

Request params:

```json
{ "case": {
    "id": "jcs/worked-example",
    "family": "jcs",
    "operation": "canonicalize",
    "spec": { "standard": "…", "section": "…" },
    "inputs": {
      "input": { "media_type": "application/json", "data_b64": "…" }
    },
    "options": { "format": "json", "lane": "jcs" },
    "hazard": false } }
```

Result — one of:

```json
{ "status": "ok", "output_b64": "…", "media_type": "application/json" }
{ "status": "error", "error": { "code": "duplicate_key", "limit_type": "optional", "message": "…" } }
{ "status": "unsupported", "reason": "…" }
```

An adapter that declared a capability must not answer `unsupported` for a
case requiring it; the runner records that as a failure.

### `shutdown`

Request params `{}`; result `null`; the adapter exits.

## Runner contract

`tools/conformance_runner.py` implements the language-neutral runner
contract:

```
conformance_runner.py validate [--require-schema]
conformance_runner.py digest
conformance_runner.py list [--family F] [--operation O] [--capability C] [--hazards include|exclude|only] [--json]
conformance_runner.py run --adapter "CMD ARGS" [--out REPORT.json]
                          [--family F] [--operation O] [--capability C]
                          [--hazards include|exclude|only] [--timeout SECONDS]
                          [--fail-on-skip]
                          [--implementation-name N] [--implementation-version V]
                          [--implementation-language L]
                          [--implementation-digest sha256:HEX]
                          [--corpus-tag TAG] [--corpus-commit SHA]
```

`--adapter` is split with shell quoting rules (`shlex.split`); use
`--adapter-env KEY=VALUE` to pass environment variables. `--corpus`
(default `.` or `$CONFORMANCE_CORPUS`) is the corpus root.

Selection filters combine with AND: `--family`/`--operation` limit the
cases, `--hazards` includes (default), excludes or selects only hazard
cases, `--capability` keeps cases that require the named capability.

Per-case timeout: `limits.max_seconds` when the manifest sets it (hazard
cases must), otherwise `--timeout` (default 15 s). A timeout fails the case
as `timeout after Ns`; the adapter process is killed and restarted, and
the run continues. An adapter that exits mid-case fails that case with
`adapter exited before answering: …` and is restarted.

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | every selected case passed or was skipped for a missing capability (and `--fail-on-skip` is off) |
| 1 | at least one selected case failed (in `run`) or the corpus is invalid (in `validate`); skipped cases also fail with `--fail-on-skip` |
| 2 | usage error, invalid corpus, or the adapter could not be started / violated the protocol |

### Report schema

A run emits a report matching `schema/conformance-report.schema.json`:

```json
{
  "schema": "moxml-conformance-report/1",
  "generated_at": "2027-01-01T00:00:00Z",
  "corpus": { "tag": "v0.1.0", "version": "0.1.0",
              "digest": "sha256:…", "commit": "…" },
  "runner": { "name": "moxml-conformance-runner", "version": "0.1.0" },
  "implementation": { "name": "canon", "version": "0.3.157",
                      "language": "ruby", "digest": "sha256:…", "adapter": "…" },
  "capabilities": ["format/json", "…"],
  "selection": { "families": [], "operations": [], "capabilities": [],
                 "hazards": "include", "timeout_seconds": 15.0 },
  "summary": { "total": 55, "passed": 55, "failed": 0, "skipped": 0 },
  "results": [
    { "id": "jcs/worked-example", "family": "jcs",
      "operation": "canonicalize", "status": "pass", "reason": null,
      "hazard": false, "spec": { "…": "…" },
      "capabilities": ["format/json", "…"], "elapsed_ms": 1.234 }
  ],
  "report_digest": "sha256:…"
}
```

`status` is `pass`, `fail` or `skip`. `summary` always satisfies
`total = passed + failed + skipped`.

### Digests

**Canonical JSON** (used by every digest): UTF-8 JSON with object keys
sorted by code point, `,` and `:` separators with no whitespace, no
trailing newline, non-ASCII emitted as UTF-8. Equivalent to Python
`json.dumps(value, sort_keys=True, separators=(",", ":"),
ensure_ascii=False).encode("utf-8")`.

**Corpus digest** — `sha256:` + SHA-256 of the canonical JSON of
`{ "<relative path>": "<sha256 hex of file bytes>" }` over `corpus.json`,
`manifests/*.json` and every file under `vectors/`, sorted by path.
Schemas and tooling are not vector content and do not affect it.

**Report digest** — `sha256:` + SHA-256 of the canonical JSON of the
deterministic report projection:

* `schema`
* `corpus`: `{tag, version, digest}` (commit excluded)
* `runner`: `{name, version}`
* `implementation`: `{name, version, language, digest?}` (homepage and
  adapter command excluded)
* `capabilities`: sorted
* `selection`
* `summary`
* `results`: for each case, sorted by `id`, the tuple
  `{id, family, operation, status, reason, hazard}` — timings, specs and
  capability lists are excluded.

`generated_at`, `elapsed_ms`, adapter error messages and the digest field
itself therefore never perturb the digest; a passing report is byte-stable
across machines and reruns, and the digest binds the exact verdict set to
the corpus tag/digest and the implementation identity.

`tools/verify_report.py REPORT.json [--corpus DIR] [--strict]
[--require-capability CAP]` validates the report against the schema,
recomputes the report digest, checks the summary, and binds the report to a
on-disk corpus digest. `--strict` turns any skip into a gate failure;
`--require-capability` fails if any case requiring that capability did not
pass.

### XML canonicalization: W3C specification bytes vs canon W1.1

The `xml-c14n` family carries two canonical forms:

* **W3C Canonical XML 1.0/1.1 specification bytes** — the cases whose input
  distinguishes specification behavior (inter-element whitespace and DTD
  ATTLIST default attributes) require `profile/spec-bytes`. The W3C C14N 1.1
  §3.3 vector (`w3c-example-3-3-start-end-tags`) expects the specification
  output: inter-element whitespace retained and the DTD-declared
  `attr="default"` on `e9` (verified byte-for-byte against libxml2 2.9.13
  and the Recommendation text). An implementation that applies canon's
  comparison normalization does not claim `profile/spec-bytes` and reports
  a capability skip instead of a false pass or a spurious failure.
* **canon XML canonical form (W1.1)** — canon's documented
  comparison-and-digest canonical form (canon
  `docs/_references/xml-canonical-form.adoc` §1) drops inter-element
  indentation blank runs (libxml2 `XML_PARSE_NOBLANKS` / libleptris
  `DROP_WS_TEXT`) and does not materialize DTD ATTLIST defaults by default.
  `canon-comparison-start-end-tags` pins that output for the same input and
  requires `spec/canon-c14n-w1.1`.

The reference canon adapter declares `spec/canon-c14n-w1.1` and
`selection/xpath-subset` (subset and Exclusive C14N with XPath selection)
but not `profile/spec-bytes`: canon's reference run therefore reports the
two W3C specification-bytes examples as skips and passes every other
`xml-c14n` case, including Exclusive C14N (spec bytes: whitespace
retained, DTD defaults applied) and subset canonicalization.

## Versioning

* The corpus version is semantic (`corpus.json` `version`), and release
  tags are `v<version>`.
* **Additive changes are minor** (`0.1.0 → 0.2.0`): new families, new
  cases, new optional manifest fields, new capability tokens.
* **Breaking changes are major** (`0.x → 1.0.0`, `1.0.0 → 2.0.0`):
  changing an existing case's input, expected bytes, operation or
  semantics; removing or re-naming a case; changing the manifest/report
  schema incompatibly; changing a digest formula.
* Families and cases are never silently edited: a corrected vector is a
  new case id (e.g. `test003-v2`) or a major bump, documented in the
  release notes.
* Consumers pin a corpus tag (or, before the first tag exists, a commit
  SHA) and record the report's `corpus.digest` in the release notes.
* Every manifest's `corpus_version` must equal `corpus.json`'s `version`.

## Pinning and consumption

Consumers fetch the corpus at a pinned ref and run it in CI:

```bash
CORPUS_REF=v0.1.0            # or a full commit SHA before the first tag
CORPUS_SHA256=<sha256 of the tarball>
curl -fsSL -o corpus.tar.gz \
  "https://github.com/moxml/conformance/archive/refs/tags/${CORPUS_REF}.tar.gz"
echo "${CORPUS_SHA256}  corpus.tar.gz" | shasum -a 256 -c -
mkdir -p vendor/conformance && tar xzf corpus.tar.gz -C vendor/conformance --strip-components=1
python3 vendor/conformance/tools/conformance_runner.py \
  --corpus vendor/conformance run --adapter "<your adapter>" --out conformance-report.json
python3 vendor/conformance/tools/verify_report.py conformance-report.json \
  --corpus vendor/conformance
```

The pin lives in one place per consumer (the consumer's fetch script or CI
workflow), and bumping it is driven by the version registry
(moxml/conformance#3). Consumers must not vendor normative vector copies
into their own repositories; a CI check in each consumer ensures no
duplicated fixture copy reappears (moxml/conformance#2).

## Release-gate contract

A release of a canon/moxml implementation is gated on a conformance
report against the pinned corpus:

1. The corpus tag/commit is pinned by the consumer.
2. `conformance_runner.py run` produces a report with **zero failed
   cases**.
3. Every case is either `pass` or `skip` solely because the
   implementation does not declare a required capability (a skip is never
   counted as a pass; `--strict`/`--fail-on-skip` forbids skips for a full
   conformance claim).
4. The report validates against
   `schema/conformance-report.schema.json` and passes
   `verify_report.py --corpus <pinned corpus>`.
5. The report (its `corpus.tag`, `corpus.digest`, `implementation`
   metadata and `report_digest`) is attached as a CI artifact and
   referenced from the release notes.

The reference implementation (Ruby `canon` via
`tools/adapters/canon_ruby.rb`) runs this gate in this repository's CI on
every push and pull request.

## Adding vectors

1. Add raw bytes under `vectors/<family>/<case>/` and a case entry in
   `manifests/<family>.json` (unique id, spec reference, provenance,
   capability list, hash pins).
2. Run `python3 tools/conformance_runner.py validate --require-schema`.
3. Run the reference adapter and `verify_report.py`; the CI reference job
   must be green.
4. Never edit expected bytes of an existing case (see Versioning).

## Licences and provenance

Every manifest carries its family licence and provenance (upstream,
commit where applicable); a case may override `license` or `provenance`.
The repository tooling, schemas and documentation are BSD-3-Clause (see
`LICENSE.md`). Upstream suites keep their own terms:

* W3C test suites (RDFC-1.0, JSON-LD 1.1): W3C Test Suite License or
  W3C 3-Clause BSD License.
* RFC 8785 / OSTERA TS 1000, RFC 8949, RFC 7515/7638/9052, C2PA,
  A2A, SCITT vectors: see each family manifest.
