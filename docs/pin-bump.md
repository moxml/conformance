# Pin-bump procedure (corpus tag / generated artifacts)

The corpus and its generated artifacts are pinned by consumers at a single
ref. This procedure is driven by the version registry
(`registry/versions.json`, moxml/conformance#3) and applies to every
consumer (`moxml/canon`, `moxml/canon-rs`, `moxml/canon-py`,
`moxml/canon-ts`).

## Where the pins live

| Artifact | Source of truth | Consumer pin |
| --- | --- | --- |
| corpus (`corpus.json`, `manifests/`, `vectors/`) | tag `v<version>` of `moxml/conformance` | `CORPUS_REF` + `CORPUS_SHA256` in the consumer fetch script |
| parity matrix (`dist/parity-matrix.json`) | generated from `registry/parity-matrix.json` + `registry/versions.json` | `CONFORMANCE_REF` + `PARITY_MATRIX_SHA256` |
| generated parity page (`dist/parity-matrix.adoc`) | `tools/generate_parity_matrix.py` | canon: `docs/_references/parity-matrix.adoc` (rendered from the fetched manifest by `rake parity:report`) |
| pin snippets | `dist/pins.json` (`corpus.ref`, per-pin `snippet`) | copy the snippet into the consumer fetch script |

Current consumer pins (2027-01-02):

| Consumer | Fetch script(s) | Pins |
| --- | --- | --- |
| `moxml/canon` | `scripts/fetch-parity-matrix.sh`, `scripts/fetch-conformance-views.sh`, `scripts/fetch-conformance-corpus.sh` | `CONFORMANCE_REF`, `PARITY_MATRIX_SHA256`, view/corpus digests |
| `moxml/canon-rs` | `scripts/fetch-parity-matrix.sh`, `scripts/fetch-conformance-views.sh`, `scripts/fetch-conformance-corpus.sh` | `CONFORMANCE_REF`, `PARITY_MATRIX_SHA256`, view/corpus digests |
| `moxml/canon-py` | `scripts/fetch-conformance.sh`, `scripts/fetch-conformance-corpus.sh` | `CONFORMANCE_REF`, `PARITY_MATRIX_SHA256`, view/corpus digests |
| `moxml/canon-ts` | `scripts/fetch-wasm.sh`, `scripts/fetch-conformance-corpus.sh` | `CONFORMANCE_REF`, `PARITY_MATRIX_SHA256`, view/corpus digests (plus `CANON_RS_RELEASE`/wasm sha from `dist/pins.json`) |

The consumers' `CONFORMANCE_REF` values are checked against
`dist/pins.json` `corpus.ref` by `tools/check_conformance_pins.py
--github`, which runs in the scheduled `skew` workflow as the
per-consumer pin-bump lane: a consumer fetch script pinned to a different
ref (or missing the pin) turns the lane red until its bump PR lands.

While `registry/versions.json` has `corpus.tag_status:
pending-owner-release`, consumers pin `corpus.fallback_commit` (the `ref`
in `dist/pins.json`); once the owner creates the `v<version>` tag the
registry block flips to `released` and `dist/pins.json` yields the tag.

## Bumping the corpus tag or generated artifacts

1. **Fetch the canonical pins** from `dist/pins.json` (never hand-compute):

   ```bash
   curl -fsSL https://raw.githubusercontent.com/moxml/conformance/main/dist/pins.json | jq '.corpus'
   ```

   For the tarball checksum: download
   `https://github.com/moxml/conformance/archive/refs/tags/<tag>.tar.gz`
   and record its SHA-256; commit it next to the ref in the consumer fetch
   script.

2. **Update the consumer fetch script** (one pin per line — a bump is a
   one-line diff): `CONFORMANCE_REF` / `CORPUS_REF` and the matching
   SHA-256. Keep the verify-on-download check; a mismatch fails the fetch.

3. **Refresh derived files** in the consumer:

   * canon: run the fetch, then `bundle exec rake parity:report` to
     re-render `docs/_references/parity-matrix.adoc` from the fetched
     manifest; commit the regenerated page. The parity contract specs
     (`spec/canon/parity_matrix_spec.rb`,
     `spec/canon/docs/parity_matrix_spec.rb`) must stay green.
   * canon-rs / canon-py / canon-ts: run the fetch script and the existing
     contract tests (the generated manifest is gitignored; nothing is
     committed besides the fetch script change).

4. **Run the corpus report** at the new pin and attach it as CI evidence:

   ```bash
   python3 vendor/conformance/tools/conformance_runner.py --corpus vendor/conformance run \
     --adapter "<consumer adapter>" --out conformance-report.json
   python3 vendor/conformance/tools/verify_report.py conformance-report.json \
     --corpus vendor/conformance
   ```

   The release-gate contract (`README.md`, Release-gate contract) requires
   zero failures; capability skips are reported, never counted as passes.
   Consumers without an adapter yet add one in their corpus-adoption PR
   (moxml/conformance#2).

5. **Open the PR** titled `chore: bump moxml/conformance pin to <ref>` with
   the fetch-script diff, the regenerated canon parity page (if any), and
   the report artifact link. CI runs the pinned corpus lane and the skew
   check verifies the pin matches the registry.

6. **After merge**, the scheduled `skew` workflow in
   `moxml/conformance` confirms the consumer manifest/pin state matches
   `registry/versions.json` and `dist/pins.json`.

## Package version bumps

Dependency pins (canon-py/canon-ts → canon-rs, Cargo/Ruby ranges) follow
`docs/registry.md` ("When a dependency pin changes"): read the expected
version from `dist/pins.json`, update the manifest/lockfile, regenerate,
and confirm `tools/check_skew.py` is clean for the repo.

## Failure modes

* **Stale pin** — `tools/check_skew.py` reports `stale pin`/`stale lock`;
  the skew workflow is red until the consumer bumps.
* **Corpus drift** — a consumer's vendored copy diverges from the pinned
  corpus; `tools/check_no_vendored_vectors.py` flags remaining vendored
  copies (and fails under `--enforce` once the consumer is wired).
* **Drifted parity page** — canon's `spec/canon/docs/parity_matrix_spec.rb`
  fails when `docs/_references/parity-matrix.adoc` differs from the render
  of the fetched manifest; re-run `rake parity:report`.
