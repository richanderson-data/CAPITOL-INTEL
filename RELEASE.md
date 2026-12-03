# CAPITOL INTEL release 1.0.1

This is a local academic research release with a prebuilt interface, pinned public snapshots, reproducible analytical examples and source code. The code is MIT licensed; data and third-party records have separate terms in DATA_NOTICE.md. Creator branding is omitted from the interface and package metadata. GitHub authorship records contributions.

## Start on macOS

1. Extract the release ZIP into a writable folder and open **Start CAPITOL INTEL.command**.
2. Install Python 3.12 or newer first. If project dependencies are missing, the launcher offers an explicit `SETUP` prompt to install the locked packages. A prebuilt release needs no Node build; a source checkout needs Node/npm to build the interface.
3. Open the local address it prints and leave the launcher window open. The server listens only on `127.0.0.1`; it is not a hosted multi-user service. Ollama is optional for archive browsing and deterministic analysis, and required for local-model-assisted tasks.

Automatic maintenance and discovery start off on a new installation. Enable them deliberately in Activity; they run while the local server is running. Existing explicit settings and saved work are preserved on an existing installation.

## What is included

- Five consolidated workspaces: Disclosures with briefing and original-source/reconciled-event views; Network Map/Rankings; THREAD; Research Laboratory; ARGUS. Shared Activity, profiles and evidence inspection avoid separate management tabs.
- Original House source archive: 2,730 indexed filings, 1,967 searchable, 11,543 rows, 763 needing review.
- Pinned Hugging Face House events: 63,417 source rows, 62,236 versions of 62,228 events first available in 2021–2025, across 231 identified reporting members at the default cutoff. Earlier/later source dates and corrections remain explicit.
- As-of filtering, owner/member/type/year filters, CSV export, correction histories, exact source coordinates and revision-pinned event-to-THREAD research.
- A transparent, unvalidated Suspicious Factor with evidence references; score sensitivity is reported rather than presented as misconduct detection accuracy.
- Point-in-time event studies with a formation year excluded from evaluation, version-at-entry features, purged later-year tests, a baseline, configurable cost assumptions, gross/net outcomes and event-level risk.
- Data dictionary, scope/methods, a fixed development/held-out source audit, measured validation results and two complete analytical examples in docs.

Saved research databases, private questions, local jobs, downloaded bulk originals, market/news caches, installed dependencies, credentials and Ollama models are excluded. The demo ZIP adds four specified House PDFs only after their fingerprints match. The software/data licensing distinction applies to both ZIPs.

## Verification on November 30, 2026

Behavioral checks cover archive parsing, sources, entities, narratives, graphs, persistence, failure recovery, schedules, queue pause/resume, version cutoffs, corrupt download preservation, source joins, exports, event-to-THREAD handoff, future corrections, historical universe selection, costs and purged evaluation. The production interface builds successfully. 140 backend tests, five packaging/launcher tests and 20 interface-logic tests pass (165 total). The exact dependency lock contains 31 packages. The original archive review index takes about 0.16 seconds locally; the larger 62,228-event score calculation took 4.77 seconds on its first uncached run. Later cached score views reuse that result. These are single-Mac measurements, not load guarantees. The working data directory uses approximately 335 MiB, below the 20 GB cap.

The source audit compared nine fields per row on 29 selected original PDFs, with supported-layout exact-row agreement of 96% development and 95% held out. Nine PDFs remained unsupported by the independent parser. Four original first pages were also inspected visually. This is limited evidence, not complete extraction or narrative verification. A known legacy asset-label issue and held-out formatting difference are documented without silently reclassifying them as passes.

The 20- and 60-session event studies each retained 194 outcomes across 33 member identities. Six events lacked usable market history. The predictive model was worse than its baseline in all three later-year 20-session folds and better in two of three 60-session folds. Gross/net returns, losses, risk and cost sensitivities remain in the reports. Neither this nor Suspicious Factor establishes investment profitability or misconduct. See docs/VALIDATION.md for exact results and exclusions.

## Limits

This is not a complete House-and-Senate archive, holdings database or historical newspaper corpus. ARGUS archive calculations, automatic THREAD discovery and Network still use the original archive population; event research and the recommended laboratory explicitly use the larger pinned event population. Publisher reconciliation/model-assisted extraction and filing-derived posting times are assumptions. Scores, co-disclosures, donations, affiliations and narrative hypotheses do not establish coordination or wrongdoing. News discovery and accessible-page collection are best effort; unread headlines remain leads.

An extracted release is exercised on this Mac with the existing pinned Python environment; a second clean computer has not been tested. No comprehensive accessibility, multi-user security or production load certification is claimed. The source-field audit and heuristic analysis intentionally preserve unresolved weaknesses. Class summary/slides/individual reflections remain group deliverables; see docs/GROUP_HANDOFF.md.

## Maintainer commands

Run from the project root:

```sh
python3 tools/manage.py doctor
python3 tools/manage.py serve
python3 tools/manage.py serve --port 8080
python3 tools/manage.py serve --setup
PYTHONPATH=backend .venv/bin/python -m pytest backend/tests tools/tests -q
node --test tools/tests/*.test.mjs
npm --prefix frontend run build
python3 tools/manage.py bundle --output /tmp/CAPITOL-INTEL-v1.0.2.zip
python3 tools/manage.py bundle --output /tmp/CAPITOL-INTEL-v1.0.2-demo.zip --include-demo-pdfs
```

Every package contains a file-level SHA-256 manifest. Fixed entry times/order produce the same bytes for unchanged inputs on the same Python/zlib toolchain. Old milestone and Suspicious Factor ZIPs are historical builds, superseded by v1.0.2. GitHub source downloads need a frontend build; use the attached release ZIP for its prebuilt interface.

## Packaging update 1.0.1

This update keeps the standard MIT grant in LICENSE and the separate third-party data terms in DATA_NOTICE.md. Application code, public snapshots and compiled interface are unchanged from the verified 1.0.0 release.


## Usability update 1.0.2

Organization panels and ranking previews group each candidate's dated source entries under one name without changing distinct-candidate reach. Reconciled events group possible repeated disclosures across filings for display while preserving source identities, availability, individual analytical observations and annotated CSV rows. Uncertain repeats remain a limitation rather than confirmed merges.

Readable asset-type names follow the official House definitions in event filters, cards, details and ARGUS summaries. ET correctly denotes exchange-traded notes. Missing and unknown classifications remain explicit. Original codes and datasets are preserved.

Validation: 148 backend/packaging checks and 21 interface checks, plus the interface build. Live checks verified the Shreve JP Morgan group, separate Prudential products, historical cutoffs, Pelosi's dated contribution records and the readable annuity filter. Personal local research databases and recovery backups are excluded from source and release ZIPs.
