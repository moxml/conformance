# Consumer fixture view templates

Static metadata used by `tools/export_fixture_views.py` to render the
vendored fixture views that moxml/canon and moxml/canon-rs tests read
(moxml/conformance#2).

Vector bytes never live here: every input and expected byte comes from the
corpus `vectors/` tree. This directory only holds suite metadata that is
not vector content and therefore has no corpus case of its own:

* `jcs.json` — the `canon-jcs-vectors/1` wrapper (schema, description,
  provenance including the OSTERA TS 1000 PDF SHA-512, kinds, error kinds)
  and the source ordering of the 80 JCS vectors;
* `agent_payload.json` — the `canon-agent-payload-vectors/1` wrapper,
  per-section ordering, payload kinds/synthetic flags and CBOR vector
  descriptions;
* `jsonld.json` — the W3C JSON-LD 1.1 toRdf manifest metadata and test
  ordering, plus the JSON-LD 1.2 draft delta manifest metadata and order;
* `rdfc10/` — the W3C rdf-canon suite `manifest.csv`, `LICENCE.md` and
  `PROVENANCE.md`;
* `jsonld/` — the W3C JSON-LD suite `LICENSE.md` and `PROVENANCE.md`.

These files are tooling assets: they are not covered by the corpus
digest, but they are versioned with the corpus and fetched with it at the
pinned corpus ref.
