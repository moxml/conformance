# External conformance kit

A standard is only a standard if outsiders can test against it. The kit is
the standalone, implementation-agnostic way to run the moxml conformance
corpus against any XML/JSON/RDF library in any language and to make a
truthful, machine-checkable compatibility claim (moxml/conformance#6).

The kit has **no canon dependency**: the runner is a single-file Python 3.9+
stdlib program (also packaged as a `python3` zipapp), reproduces the
corpus runner contract of moxml/conformance#1, and talks to an
implementation through a newline-delimited JSON-RPC 2.0 adapter
(`moxml-conformance-adapter/1`, specified in the corpus
[README](../README.md#adapter-protocol-moxml-conformance-adapter1)).

## Kit contents

`python3 tools/build_kit.py` builds `dist/kit/`:

| File | Purpose |
| --- | --- |
| `conformance-runner.pyz` | standalone runner executable (`./conformance-runner.pyz run --corpus CORPUS --adapter "..."`) |
| `conformance-report.schema.json` | the report schema every emitted report matches (`moxml-conformance-report/1`) |
| `compatibility-claim.schema.json` | the claim schema (`moxml-compatibility-claim/1`) |
| `README.md` | this manual |
| `adapters/canon_ruby.rb` | reference adapter over the Ruby `canon` gem |
| `adapters/lxml_c14n_adapter.py` | non-canon reference adapter: lxml (libxml2) XML C14N 1.0/1.1 + Exclusive C14N + SHA-256 digest |
| `adapters/preproduced_adapter.py` | serves pre-produced case outputs to the runner |
| `conformance-kit-<version>.tar.gz` | all of the above bundled |

Releases are tag-driven (`v<corpus-version>`): the release workflow attaches
the runner zipapp, both schemas and the tarball to the GitHub release. The
report schema is also published at
`schema/conformance-report.schema.json` in the repository and in the
release assets. The runner has no third-party dependencies; `jsonschema`
is optional (schema validation in the corpus repository's own CI, and in
`verify_report.py`).

## Run the kit against your implementation

1. **Fetch the corpus at a pinned ref** (tag, or commit while the first
   tag is pending) and verify its checksum — see the corpus README
   [Pinning and consumption](../README.md#pinning-and-consumption).

2. **Write an adapter** (or reuse a reference adapter). An adapter is any
   process speaking `moxml-conformance-adapter/1` on stdio:

   * `initialize` → `{protocol, implementation: {name, version, language,
     digest?, homepage?}, capabilities: [...]}`;
   * `execute` → `{status:"ok", output_b64, media_type?}` |
     `{status:"error", error:{code, limit_type?, message?}}` |
     `{status:"unsupported", reason}`;
   * `shutdown` → `null`.

   Implement only the capabilities you actually hold and list them in
   `initialize`: the runner reports every case requiring a capability you
   did not declare as `skip` ("missing capability"), never as a pass.
   Report an `implementation.digest` (`sha256:<64 hex>`) of the artifact
   you are certifying (gem, wheel, crate, npm bundle or adapter script) —
   compatibility claims are bound to it. The reference canon adapter
   hashes the installed gem's file list; the lxml adapter hashes its script
   plus the lxml version.

3. **Run a corpus subset** (all flags documented in the corpus README):

   ```bash
   python3 conformance-runner.pyz --corpus vendor/conformance run \
     --adapter "python3 adapters/lxml_c14n_adapter.py" \
     --family xml-c14n --out lxml-report.json
   ```

   Filter with `--family`, `--operation`, `--capability` and
   `--hazards include|exclude|only`. Exit codes: `0` zero failures
   (capability skips allowed), `1` at least one failure, `2` invalid corpus
   or adapter protocol error. `--fail-on-skip` turns skips into a failure
   for a full-conformance run.

4. **Verify the report**:

   ```bash
   python3 tools/verify_report.py lxml-report.json --corpus vendor/conformance
   ```

   The report carries the corpus tag/version/digest, runner version,
   implementation identity (with digest), declared capabilities, the
   selection, per-case `pass`/`fail`/`skip` with reasons, and
   `report_digest` — the SHA-256 over the deterministic report projection
   (formula in the corpus README). Any tool emitting a schema-valid report
   is accepted by the verifier.

5. **Make a claim** (next section):

   ```bash
   python3 tools/make_claim.py lxml-report.json --level 1 \
     --corpus vendor/conformance --out lxml-claim.json --badge lxml-badge.svg
   ```

### Reference adapter examples

* **Canon (Ruby/CLI surface)** — `adapters/canon_ruby.rb` wraps the
  released `canon` gem (`gem install canon --no-document`) and speaks the
  full adapter protocol for the families it implements. It is the
  reference implementation adapter and declares an implementation digest
  over the installed gem contents.
* **Non-canon implementation (lxml / libxml2)** — `adapters/lxml_c14n_adapter.py`
  implements XML Canonicalization 1.0/1.1, Exclusive C14N (with inclusive
  namespace prefixes) and SHA-256 of the canonical form with `lxml`
  (`pip install lxml`). It does not claim node-set (XPath) subset
  canonicalization or canon's W1.1 comparison canonical form, so the
  runner skips those cases. Because it applies DTD ATTLIST default
  attributes and retains inter-element whitespace, it passes the W3C
  C14N 1.1 example 3.3 specification-bytes vector that canon's
  comparison canonical form does not claim — the report shows both
  truthfully.
* **Pre-produced outputs** — `adapters/preproduced_adapter.py --outputs DIR`
  serves `DIR/adapter.json` (implementation metadata + capabilities) and
  per-case `<case__id>.bin` (output bytes) or `<case__id>.error.json`
  (structured error). This lets a language/CI that cannot run an
  interactive adapter still be measured, reported and claimed: produce the
  outputs offline, let the runner score them.

## Compatibility claim procedure

A compatibility claim states exactly what was verified, against which
corpus, by which implementation artifact. Claims are JSON documents
matching `schema/compatibility-claim.schema.json`; `tools/make_claim.py`
computes the achieved level from a report and refuses a claim the report
does not support.

### Levels

| Level | Name | Requirement | Claim string | Badge color |
| --- | --- | --- | --- | --- |
| 1 | `corpus-tested` | report has zero failures (capability skips allowed); claim scope = the families present in the report and the declared capabilities | `corpus-tested <passed>/<total> <corpus-tag>` | yellow |
| 2 | `family-conformant` | for every `--family` claimed, **every** case of that family passed (zero failures and zero skips inside the family); zero failures overall | `canon-conformant <family>[,<family>…] <corpus-tag>` | green |
| 3 | `full-corpus-conformant` | every case of every corpus family passed with zero failures and zero skips; `--corpus` is required so the claim can prove the report covers the whole corpus | `canon-conformant corpus <corpus-tag>` | brightgreen |

A `skip` is never a pass. Level 1 claims are partial and must be read with
their `cases` counts and `families` list; levels 2 and 3 are the
"canon-conformant" claims.

### Binding

Every claim pins:

* `corpus.tag`, `corpus.version` and `corpus.digest` (the corpus content
  digest from the report);
* `implementation.name`, `version`, `language` and a `sha256:` `digest` of
  the certified artifact (required — `make_claim.py` refuses a report
  without one);
* `capabilities` (the adapter's declared capability set);
* `report_digest` and `report_schema` (the evidence report);
* `families` and `cases` counts;
* `issued` date and the `badge` block (label, message, colour, SVG file
  name and a shields.io static endpoint JSON
  `{"schemaVersion":1,"label":…,"message":…,"color":…}`).

A badge is valid only together with its claim JSON. Publish them together
(e.g. in the implementation's repository under `conformance/`) and link
the pinned corpus tag; re-issue the claim when the corpus tag or the
implementation digest changes.

### Procedure

1. Pin the corpus ref (`CORPUS_REF`) and the expected corpus digest.
2. Run the kit against your adapter at that ref (`run ... --out report.json`);
   keep the report as the evidence artifact.
3. `verify_report.py report.json --corpus <corpus>` — exit 0 required.
4. `make_claim.py report.json --level N [--family X ...] --corpus <corpus>
   --out claim.json --badge badge.svg` — emits the claim JSON and the SVG
   badge (plus the shields.io static JSON in `badge.shields`).
5. Publish `report.json`, `claim.json` and `badge.svg` together; state the
   corpus tag, implementation digest and level in your release notes.
6. Re-run at every corpus tag bump; an old claim is not evidence for a new
   corpus tag.

### Example

```bash
# level 2: every jcs case passes with the reference canon adapter
python3 conformance-runner.pyz --corpus vendor/conformance run \
  --adapter "ruby adapters/canon_ruby.rb" --family jcs --out canon-jcs-report.json
python3 tools/make_claim.py canon-jcs-report.json --level 2 --family jcs \
  --corpus vendor/conformance --out canon-jcs-claim.json --badge canon-jcs-badge.svg
# -> claim: canon-conformant jcs v0.1.0 (level 2 family-conformant)

# level 1: the non-canon lxml adapter on the XML C14N family (subset
# canonicalization is skipped, not claimed)
python3 conformance-runner.pyz --corpus vendor/conformance run \
  --adapter "python3 adapters/lxml_c14n_adapter.py" --family xml-c14n \
  --out lxml-report.json
python3 tools/make_claim.py lxml-report.json --level 1 --corpus vendor/conformance \
  --out lxml-claim.json --badge lxml-badge.svg
# -> claim: corpus-tested 9/13 v0.1.0 (level 1 corpus-tested)
```

(Counts depend on the corpus tag: the xml-c14n family grows as vectors
are migrated in moxml/conformance#2; the examples above reflect the
2027-01-01 corpus.)

## Notes

* Claim verification is reproducible: `verify_report.py` recomputes
  `report_digest` from the deterministic report projection and
  `make_claim.py` repeats the check before emitting a claim.
* Implementations may publish several claims (per family or per corpus
  tag); each claim stands alone and names its scope.
* Site/docs consumers link this page and the published claim JSON for the
  reference implementations (moxml/moxml.github.io#78).
