# Standards-horizon quarterly review

`registry/standards-horizon.json` is the single source of truth for the
2027 standards versions, publication status, enforcement deadlines and
corpus coverage of the canon/moxml programme (moxml/conformance#4).
Roadmaps, corpus coverage, tests and the site read this registry instead
of hard-coded dates.

## Cadence

- **Quarterly**, on the first business day of January, April, July and
  October.
- The due date is `review.next_review_due` in the registry.
- `tools/generate_horizon_coverage.py` runs in CI on every pull request
  and push and **fails when the review is overdue**
  (`today > next_review_due`). The gate is lifted by performing the review
  and advancing `review.last_reviewed` and `review.next_review_due`.
- Owner: `review.owner` (`moxml conformance maintainers`). Any maintainer
  can run the review; the change lands through a normal pull request.

## Procedure

1. Open `registry/standards-horizon.json`.
2. For every entry, verify against the authoritative source linked in
   `url`:
   - `status`, `version`, `publication_date` / `target_date`;
   - every `deadlines[]` date, kind and jurisdiction;
   - the URL is live and still points at the current document.
   Record the source in `notes` when a date or status is non-obvious.
3. Update `last_reviewed` on every entry you verified.
4. Cross-check corpus coverage:
   - add/remove corpus family ids in `corpus.families` as vector families
     land in `manifests/`;
   - list every uncovered aspect in `corpus.gaps`;
   - set the declared `corpus.coverage` (`covered` / `partial` / `none`) —
     the generator recomputes it and fails on a mismatch:
     * `covered` — listed families carry cases and `gaps` is empty;
     * `partial` — listed families carry cases and `gaps` is non-empty;
     * `none` — no listed family, or no cases.
5. Regenerate the derived artifacts:

   ```bash
   python3 tools/generate_horizon_coverage.py --require-schema
   ```

   This rewrites `registry/standards-horizon.coverage.json` and
   `docs/standards-horizon.md`. Never edit the generated files by hand.
6. Advance the review block: `review.last_reviewed` = today,
   `review.next_review_due` = first business day of the next quarter,
   `updated` = today.
7. Verify:

   ```bash
   python3 tools/generate_horizon_coverage.py --check --require-schema
   ```

8. Open a pull request titled `chore(horizon): quarterly standards review`
   and merge it when CI is green.

## Adding or removing an entry

- Add an entry to `entries[]` following
  `schema/standards-horizon.schema.json`: `id`, `family`, `standard`,
  `version`, `status`, `publication_date` (or `null`), `target_date`,
  `deadlines[]` (`date`, `kind`, `jurisdiction`, `note`), `jurisdictions`,
  `url`, `corpus` (`families`, `coverage`, `gaps`), `owner`,
  `last_reviewed`, `notes`.
- A new entry starts with `corpus.families: []`, `coverage: "none"` and a
  gap sentence explaining what is missing; it becomes `partial`/`covered`
  when vectors land.
- Never delete a published entry because it was superseded: set
  `status: "superseded"` and point `status_note` at the successor (as
  `rfc-8785-jcs` does for OSTERA TS 1000 v1.0).
- Removing an entry requires the same review and a pull request.

## Machine consumers

- `registry/standards-horizon.json` — the source of truth (schema
  `moxml-standards-horizon/1`).
- `registry/standards-horizon.coverage.json` — generated coverage report
  (schema `moxml-standards-horizon-coverage/1`), including the corpus
  version/digest it was computed against and the sorted deadline list.
- `docs/standards-horizon.md` — generated human-readable view.
- The website (moxml/moxml.github.io#78) reads the registry and/or the
  coverage report at a pinned commit; it must not hard-code dates or
  versions.

## Provenance of seed dates

Seed entries were reviewed on 2027-01-01. Dates sourced from official
pages at that review: RDFC-1.0 Recommendation 2024-05-21 (w3.org/TR/rdf-canon),
VC Data Integrity 1.0 and EdDSA cryptosuites Recommendation 2025-05-15
(w3.org/TR/vc-data-integrity, w3.org/TR/vc-di-eddsa), RDF 1.2 Candidate
Recommendation Draft 2026-11-16 (w3.org/TR/rdf12-concepts), RFC 9942
2026-06-15 and RFC 9943 2026-06-30 (rfc-editor.org), OSTERA TS 1000 v1.0
2026-12-30 (pub.ostera.org/jcs/v1.0, cross-checked in the jcs vector
provenance), EN 16931-1:2026 approved 2026-02 and EU Implementing
Decision 2026/2692 window 2027-10-01–2028-09-30
(canon docs/_references/e-invoicing.adoc §7). Dates supplied by the
2027 roadmap issue without a verifiable official page are marked
`unverified at the 2027-01-01 review` in `status_note`/`notes` and are
the first items to confirm at the next review.
