# Provenance

The fixtures in this directory are a curated subset of the W3C JSON-LD
1.1 Processing Algorithms and API `toRdf` evaluation test suite.

- Upstream repository: <https://github.com/w3c/json-ld-api>
- Commit: `fd4f7eb41f679fb73a54923143c473c3a1d06093` (2026-11-18)
- Upstream test directory: `tests/toRdf/` (manifest: `tests/toRdf-manifest.jsonld`)
- License: W3C Test Suite License / BSD 3-Clause (see `LICENSE.md`)

`manifest.json` lists the 78 selected tests (`id`, `name`,
`input`, `expect` or `expect_error`, and the relevant options). The
fixture files keep their upstream relative paths under `toRdf/`,
including the remote context documents (`*-context*.jsonld`) they
reference; tests resolve those through the offline static context
loader keyed by `https://w3c.github.io/json-ld-api/tests/<relative
path>`, never over the network.

Tests whose upstream `specVersion` is `json-ld-1.0` (the JSON-LD 1.0
processing mode) or that require generalised RDF are not included.

## JSON-LD 1.2 draft delta subset (`draft12/`)

`draft12/` vendors the open W3C JSON-LD 1.2 draft `toRdf` delta tests
tracked for moxml/canon#529 (retrieved 2026-12-31 from
`w3c/json-ld-api` PR branches / PR head forks; the upstream
repository's `LICENSE.md` W3C Software and Document License applies):

| Local test | Upstream PR | Source ref |
| --- | --- | --- |
| `#t0135` | w3c/json-ld-api#770 | `w3c/json-ld-api` branch `anatoly/750-container-null` |
| `#t0200`-`#t0203` | w3c/json-ld-api#585 | `w3c/json-ld-api` branch `add-graph-container-array-tests` |
| `#tc039`, `#tc040` | w3c/json-ld-api#720 | `skydudie/json-ld-api` branch `test/embedded-and-isolated-type-scoped-contexts` |
| `#tpr44` | w3c/json-ld-api#721 | `skydudie/json-ld-api` branch `test/protected-term-redefinition-spellings` |

`draft12/manifest.json` lists the 8 selected tests with their draft
sources and the ledger families for known divergences (`container_null`
for `#t0135`, `graph_container_array` for `#t0200`-`#t0203`). The
remaining 3 tests pass as shipped.
