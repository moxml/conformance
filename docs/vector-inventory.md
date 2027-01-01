# Vector and fixture inventory (moxml/conformance#2)

Every fixture in `moxml/canon`, `moxml/canon-rs`, `moxml/canon-py` and
`moxml/canon-ts`, classified as:

* **corpus vector** — normative cross-runtime data; the single home is this
  corpus. Consumers must fetch it from a pinned corpus ref, not vendor it.
* **external suite** — a third-party suite vendored for an implementation
  gate (XML Conformance, JSONTestSuite, yaml-test-suite, json-csc,
  exc-c14n, toml-test); referenced by upstream commit, not owned here.
* **implementation fixture** — used only by one runtime's unit tests
  (diff/merge/redline/patch/projection shapes, isodoc, e-invoice, keyed,
  rebaseliner, semantic goldens); stays in its repository.

Status legend: **migrated** (present in the corpus and passing the canon
reference adapter), **planned** (identified for migration, converter or
adapter work still open), **external** (upstream suite), **stays**
(implementation fixture), **removed** (duplicate removed by the parity
work, moxml/conformance#3).

## moxml/canon — `spec/fixtures/`

| Fixture | Files | Size | Classification | Status / corpus family |
| --- | --- | --- | --- | --- |
| `jcs_vectors/vectors.json` (+ PROVENANCE.txt) | 2 | 41 KiB | corpus (shared, byte-identical with canon-rs) | **migrated** → `jcs` (80 source vectors + digest seed = 81 cases) by `tools/migrations/migrate_jcs_vectors.py`; vendored copy removal tracked below |
| `agent_payload/vectors.json` (+ PROVENANCE.md) | 2 | 44 KiB | corpus (shared, byte-identical with canon-rs) | **migrated** → `signing-preimages` (83 cases) by `tools/migrations/migrate_agent_payload_vectors.py`; vendored copy removal tracked below |
| `rdfc10/` (W3C rdf-canon suite) | 153 | 55 KiB | corpus (shared; `manifest.csv` differs slightly from canon-rs copy) | **migrated** → `rdfc10` (63 SHA-256 eval + 20 identifiers-map + §4.4.2 example + digest seed = 85 cases) by `tools/migrations/migrate_rdfc10_vectors.py`; test074 is `hazard/rdfc-poison-clique`; test075 (SHA-384) documented gap |
| `jsonld/` (W3C json-ld-api toRdf subset) | 149 | 63 KiB | corpus (shared, byte-identical with canon-rs) | **migrated** → `jsonld11` (78 cases: 64 positive, 14 negative, 4 context documents) by `tools/migrations/migrate_jsonld_vectors.py`; vendored copy removal tracked below |
| `jsonld/draft12/` (W3C JSON-LD 1.2 draft toRdf delta subset) | 17 | 14 KiB | corpus (canon-only; added in moxml/canon#529) | **migrated** → `jsonld12` (3 expected-pass cases, upstream `specVersion: json-ld-1.1`) by `tools/migrations/migrate_jsonld12_draft.py`; the 5 ledgered divergences (`container_null` 1, `graph_container_array` 4) stay recorded as canon-rs R5 / horizon gaps |
| `c14n/` (W3C C14N 1.0 examples 3.1, 3.3) | 4 | 1 KiB | corpus (W3C examples) | **migrated** → `xml-c14n` (`w3c-example-3-1-pis-comments`, `w3c-example-3-3-start-end-tags`; 3.3 corrected to the W3C specification bytes); the 3.3 canon comparison-form output is pinned by `canon-comparison-start-end-tags` |
| `toml/toml-test/` (toml-test corpus) | 41 | 7 KiB | external suite (shared with canon-rs) | **external** — upstream `toml-test`; canon's `toml` family carries the 12 cross-runtime TOML canonical rows instead |
| `corpora/xml-conformance/` (libxml2 instance corpus) | 971 total across `corpora/` | 795 KiB | external suite | **external** — upstream XML Conformance; gate remains in canon |
| `corpora/json-test-suite/` | (in `corpora/`) | — | external suite | **external** — JSONTestSuite (MIT) |
| `corpora/yaml-test-suite/` | (in `corpora/`) | — | external suite | **external** — yaml-test-suite (MIT) |
| `corpora/json-csc/` | (in `corpora/`) | — | external suite | **external** — RFC 8785 reference vectors (Apache-2.0) |
| `corpora/exc-c14n/` | (in `corpora/`) | — | external suite | **external** — Exclusive C14N test vectors |
| `canon/` (isodoc html, reflow) | 4 | 6 KiB | implementation fixture | **stays** |
| `html/` | 11 | 20 KiB | implementation fixture (HTML pretty-printer/formatter expectations) | **stays**; the cross-runtime HTML canonical rows (`html_conformance.json`) are **migrated** → `html-canonical` / `equivalence` |
| `json/` | 4 | 1 KiB | implementation fixture; byte-identical with canon-rs | **stays** — shared tiny sample pair (`sample.raw`, `sample.c14n`, config), also listed under canon-rs |
| `yaml/` | 2 | <1 KiB | implementation fixture; byte-identical with canon-rs | **stays** — sample pair |
| `xml/` | 16 | 34 KiB | implementation fixture | **stays** |
| `merge/` | 72 | 5 KiB | implementation fixture | **stays** |
| `redline/` | 4 | 22 KiB | implementation fixture | **stays** |
| `semantic_golden/` | 13 | 3 KiB | implementation fixture | **stays** |
| `keyed/` | 9 | 1 KiB | implementation fixture | **stays** |
| `einvoice/` | 15 | 53 KiB | implementation fixture (EN 16931 profile fixtures) | **stays**; standards-horizon `en-16931-1-2026` records the coverage gap |
| `rebaseliner/` | 6 | 2 KiB | implementation fixture | **stays** |

`canon/spec/fixtures/corpora` also contains the cross-runtime exemplar
`w3c-example-3.3` row used to seed `xml-c14n`; the conformance-form ledger
(`xml_c14n` 60 rows, `xml_excl_c14n` 71, `xml_c14n_subset` 47, `digests` 9,
`digest_stability` 3, `streaming_digests` 63, `json_formatter` 13,
`yaml_canon` 18, `toml_canonical` 12 → migrated to `toml`, equivalence 69,
`json_diffs`/`yaml_diffs` 12, `semantic_diff` 40, `patch` 4 groups) lives in
`canon-rs/tests/fixtures/conformance.json` (below).

## moxml/canon-rs — `tests/fixtures/`

| Fixture | Files | Size | Classification | Status / corpus family |
| --- | --- | --- | --- | --- |
| `jcs_vectors/vectors.json` (+ PROVENANCE.txt) | 2 | 41 KiB | corpus (byte-identical with canon) | **migrated** → `jcs`; vendored copy removal pending |
| `agent_payload/vectors.json` (+ PROVENANCE.md) | 2 | 44 KiB | corpus (byte-identical with canon) | **migrated** → `signing-preimages`; vendored copy removal pending |
| `rdfc10/` | 153 | 55 KiB | corpus (W3C suite) | **migrated** → `rdfc10`; vendored copy removal pending |
| `jsonld/` | 149 | 63 KiB | corpus (W3C suite subset) | **migrated** → `jsonld11`; vendored copy removal pending |
| `c14n/` (example 3.3) | 2 | 1 KiB | corpus (W3C example) | **migrated** → `xml-c14n`; vendored copy removal pending |
| `toml/toml-test/` | 41 | 7 KiB | external suite | **external** (upstream toml-test) |
| `conformance.json` | 1 | 249 KiB | corpus (cross-runtime identity ledger) | **migrated** by `tools/migrations/migrate_conformance_ledger.py` — `cbor_canonical` → `cbor`, `toml_canonical` → `toml`, `jcs` ledger rows → `jcs` (10 new: 9 canonical + `astral-keys` malformed-JSON refusal; the other 4 refusal rows are carried by `jcs`/`hazard`), `rdfc_canonical` N-Quads escaping rows → `rdfc10` (2 new; `test074` is `hazard/rdfc-poison-clique`), `xml_c14n`/`xml_excl_c14n`/`xml_c14n_subset` → `xml-c14n` (167 new; 11 rows already carried by seeds), `digests`/`digest_stability`/`streaming_digests` → `digests` (74; `digests/xml-attribute-order` is `xml-c14n/digest-attribute-order`), `json_formatter` → `json-formatter` (13), `yaml_canon` → `yaml-canon` (18), `xml/yaml/json_equivalence` → `equivalence` (52), `json_diffs`/`yaml_diffs` → `diffs` (12), `semantic_diff` → `semantic-diff` (40), `patch` → `patch` (89: `patch_generate` 33, `patch_apply` 37, `merge_apply` 12, `merge_generate` 7) |
| `html_conformance.json` | 1 | 53 KiB | corpus (cross-runtime HTML ledger) | **migrated** by `tools/migrations/migrate_conformance_ledger.py` — `html_canon` → `html-canonical` (37), `html_equivalence` → `equivalence` (17); vendored copy removal pending |
| `parity_matrix.json` | 1 | 30 KiB | generated artifact | **removed** by the canon-rs parity PR (`moxml/conformance#3`); fetched from `moxml/conformance dist/parity-matrix.json` |
| `json/` (`sample.raw`, `sample.c14n`, config1/2) | 4 | 1 KiB | implementation fixture (shared with canon) | **stays** |
| `yaml/` (`sample.raw`, `sample.c14n`) | 2 | <1 KiB | implementation fixture (shared with canon) | **stays** |

## moxml/canon-py — `tests/data/`

| Fixture | Size | Classification | Status |
| --- | --- | --- | --- |
| `conformance.json` | 245 KiB | corpus (vendored snapshot of canon-rs `conformance.json`) | **planned** — drifted from canon-rs (snapshot synced to the canon-rs 0.1.13 fixture in the parity PR; the deduplicated copy goes once the consumer adoption PR lands); all sections are in the corpus; local copy removal pending the adoption PR |
| `html_conformance.json` | 53 KiB | corpus (vendored snapshot) | **planned** — matches canon-rs; `html_canon` and `html_equivalence` are in the corpus (`html-canonical`, `equivalence`), copy removal pending |
| `parity_matrix.json` | 29 KiB | generated artifact | **removed** by the canon-py parity PR (`moxml/conformance#3`) |

The Python test modules (`test_canon.py`, `test_cbor.py`, `test_identity.py`,
`test_rdfc.py`, `test_semantic.py`, `test_streaming.py`, …) are
implementation tests and stay.

## moxml/canon-ts — `test/`

| Fixture | Classification | Status |
| --- | --- | --- |
| `parity-matrix.json` | generated artifact | **removed** by the canon-ts parity PR (`moxml/conformance#3`); fetched by `scripts/fetch-wasm.sh` |
| `test/data/conformance.json`, `html_conformance.json` | corpus (fetched from canon-rs at `CANON_RS_CORPUS_REF`, not committed) | **planned** — repoint the fetch to the pinned corpus tag |

`canon.test.ts`, `identity.test.mjs` and `parity.test.mjs` are
implementation tests and stay.

## Duplicate-copy drift observed at the 2027-01-01 migration review

* `jcs_vectors`, `agent_payload`, `jsonld`, `toml`, `json`, `yaml` are
  byte-identical across canon and canon-rs; `rdfc10/manifest.csv` differs
  slightly between the two copies; `c14n` has two extra examples in canon.
* canon-py's `conformance.json` snapshot had drifted from canon-rs (it
  lacked the `toml_canonical` section and the `xml:base` fixup expectation
  of `base-own-kept` added in canon-rs 0.1.13), turning canon-py's
  corpus-drift CI job red on canon-rs main. The parity PR synced the
  snapshot to the canon-rs 0.1.13 fixture (the pin this repository now
  carries); the corpus migration removes the copy altogether.
* The parity matrix existed in four hand-maintained copies that had
  diverged in runtime status notes and versions; the single source is now
  `moxml/conformance registry/parity-matrix.json` (moxml/conformance#3).

## Duplicate-copy guard

`tools/check_no_vendored_vectors.py` checks consumer repositories against
`tools/vendored_vectors.json` (the paths above that are corpus vectors). In
`audit` mode it lists remaining vendored copies and only fails on rules
marked `wired: true`; in `--enforce` mode (the check each consumer CI runs
after its adoption PR) any tracked copy fails. When a consumer's adoption
PR lands, its rule's `wired` flag flips to `true` so a reappearing copy
fails the conformance skew workflow.

Consumers that still need the legacy `conformance.json` /
`html_conformance.json` JSON views can derive them from the pinned corpus
with `tools/export_legacy_views.py --corpus CORPUS --out-dir DIR` (the
exporter reconstructs the ledger rows from manifests and vectors; the
output is deep-equal to the original canon-rs ledger files, so consumer
test suites run unchanged against untracked fetched views). The exporter
can also reconstruct the W3C C14N example fixtures (`--c14n-dir`).

Adopted (tracked copies removed; derived from the pinned corpus by each
consumer's fetch script; guard rules `wired: true`):

* `moxml/canon` — `spec/fixtures/c14n` via `scripts/fetch-conformance-views.sh`
* `moxml/canon-rs` — `tests/fixtures/{conformance.json,html_conformance.json,c14n}`
  via `scripts/fetch-conformance-views.sh`
* `moxml/canon-py` — `tests/data/{conformance.json,html_conformance.json}`
  via `scripts/fetch-conformance.sh`
* `moxml/canon-ts` — client-side `test/data/{conformance.json,html_conformance.json}`
  and `test/parity-matrix.json` fetched/derived by `scripts/fetch-wasm.sh`
* generated parity-matrix copies removed earlier in canon-rs, canon-py and canon-ts.

Remaining pending vendored copies (8 rules, adoption still open):
`jcs_vectors/vectors.json` and `agent_payload/vectors.json`, the `rdfc10`
and `jsonld` suites in both `moxml/canon` and `moxml/canon-rs`. The
upstream `toml-test` external suite stays in both repositories and is not
a corpus vector (removed from the guard rule list).

## Remaining work (tracked on moxml/conformance#2)

1. Finish consumer adoption for the remaining 8 vendored suites
   (`jcs_vectors`, `agent_payload`, `rdfc10`, `jsonld` in canon and
   canon-rs): corpus-derived fixture views plus deletion and `wired: true`
   flag flips (the ledger views, C14N fixtures and parity matrices are
   adopted).
2. Emit a `moxml-conformance-report/1` artifact per consumer and gate
   releases on a pinned corpus run: needs runtime conformance adapters
   (Ruby, Rust, Python, TypeScript); the corpus ships only the Ruby
   reference adapter and the non-canon lxml/preproduced kit adapters.
3. Add the per-consumer pin-bump CI lane described in
   `docs/pin-bump.md` (the pins themselves were refreshed to the synced
   conformance ref in each consumer PR).

All `conformance.json` and `html_conformance.json` sections are in the
corpus: the ledger migration is complete (17 families, 947 cases).
