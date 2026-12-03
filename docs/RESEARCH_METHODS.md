# Research scope and reproducibility

## Questions and intended user

The terminal helps a student or analyst answer: what transactions were disclosed, by which reporting members and stated owners, when did each version become available, what documented context connects them, and how did a defined sample of purchases perform after assumed publication? The Suspicious Factor prioritizes records for further inspection. It does not predict guilt, insider information, profit or legal liability. Narrative hypotheses and unresolved checks remain distinguishable from cited facts.

## Data and exclusions

The main source-checking archive indexes 2,730 House P filings from the Clerk’s 2021–2025 annual indexes: 1,967 searchable filings and 11,543 accepted rows; 763 documents need review. The new pinned Hugging Face snapshot separately contains 2,736 filing-year PDFs, 63,417 raw rows and 62,236 versions of 62,228 identified House events first publicly available in 2021–2025. At 2025-12-31 end of day, all 62,228 events have one active version, across 231 Bioguide identities. Two non-member filings remain in raw tables and are excluded from member-event analyses. Counts reflect different source populations and methods, not an asserted correction to the Clerk index.

The importer fetches all 45 Parquet shards across all source years (filings, raw trades, event versions) to preserve complete version chains, then selects the five-year House sample. Every shard’s byte count and SHA-256 must agree with the manifest; source-row joins, original document hashes and consecutive non-overlapping version chains must validate. Raw tables, contributor lineage, source notice, pinned commit, download time and original manifest hash are retained. Dataset-generated time and actual retrieval time are separate. Dates may precede the sampling period; filing-index year, filing date, trade year and first availability are not interchangeable.

Publisher extraction includes model-assisted records. Its `ok` status is not independently verified correctness. Open-ended bounds, absent ownership/tickers, identity ambiguity, scanned forms and date errors remain limitations. See the field audit below. The application is House-focused; it does not contain all Senate transactions, all members of Congress, complete lobbying relationships, private portfolios, or a comprehensive historical newspaper corpus.

To rebuild from the exact pinned source (network required on the first run):

```sh
PYTHONPATH=backend .venv/bin/python -m app.hf_disclosures
# Revalidate cached inputs without fetching new bytes:
PYTHONPATH=backend .venv/bin/python -m app.hf_disclosures --offline
# Independent source-field comparison and score sensitivity:
PYTHONPATH=backend .venv/bin/python tools/validate_research.py
# Run the two predeclared study examples; --online permits missing price downloads:
PYTHONPATH=backend .venv/bin/python tools/run_validation_studies.py --online --output /tmp/capitol-studies
```

The data-use notice applies independently of MIT software licensing. Local cached originals are optional; the validation command reports originals that are missing rather than downloading silently.

## As-of research and amendments

Disclosures → Reconciled events uses one version satisfying `available_at <= cutoff < superseded_at`. Selecting an earlier date shows the earlier amount/source. Version history may show later corrections, clearly separated from the selected historical version. A source row index is zero based and never fabricated into a printed PDF row ID. CSV exports retain dataset commit and cutoff. THREAD jobs transferred from an event pin the dataset revision, event and cutoff, preserve exact source coordinates, and fail if the dataset changes before execution. Online contextual research may use later reporting and is explicitly not a point-in-time trading signal.

## Suspicious Factor

Production `trade-review-v1` rules are fixed: filing interval over 60 calendar days contributes 20 points at day 61 and one additional point per day, capped at 70; an earlier opposite-direction disclosure in 30 days for the same reporting identity, named security and stated owner contributes 20; a disclosed minimum above four times the median prior daily range ceiling contributes 10, requiring five earlier trade dates in 90 days. Comparison records must already have been filed. Repeated identical observations count once in comparison baselines. Amendments and invalid/inconsistent dates are unscored. Unknown owner or bounds disable affected checks. No party, affiliation, religion, donor or protected trait affects this score.

`validation-results.json` evaluates predeclared interval, window, range and weight alternatives plus a timing-only baseline on the fixed five-year sample. Rankings are sensitive to these choices. This is stability analysis, not accuracy against adjudicated misconduct: there is no such labeled validation set here. Do not rank people’s culpability using this score. Thresholds are research choices, not legal deadlines.

## Source-field validation

The fixed `capitol-source-audit-v1` SHA-256 selection samples up to four original PDFs per year and edge-case stratum (amendment, missing ticker, owner or bound). Each entire PDF is assigned to development or held-out by its hash. Nine normalized fields are compared as multisets within an identical SHA-verified document, retaining duplicates. The held-out set is not used to tune the parser, score or prediction model. Missing originals and unsupported layouts are reported separately; agreement is conditional on parser support and is not population-wide accuracy.

See `VALIDATION.md` for measured findings, visible PDF spot checks, unresolved issues and study outcomes. Test suites check behavior and failure handling; they do not substitute for the source audit.

## Laboratory experiment

The recommended **Reconciled events** source forms its symbol cohort using only eligible stock purchases known at the first selected year end. That formation year is excluded from evaluation. The 20 most frequently disclosed stock symbols by default are fixed before subsequent years. Annual quotas are fixed in advance and take the earliest eligible events, ordered by availability/event ID. This is deterministic and favors early-year arrivals; it is not a representative random sample. Events with unknown bounds, non-stock codes, invalid ticker formats or inconsistent dates are excluded. Owner categories stay explicit.

Entry is at the first full available daily session close strictly after the filing-derived availability date in New York. The event version active at the actual entry-decision close is used; a correction changing eligibility or ticker before entry is excluded. Later corrections cannot alter earlier feature values. Exit follows 20 or 60 stock sessions with SPY closes matched on the same dates. Missing/delisted/stale symbols are omitted transparently; no guessed historical alias mapping is used. Provider-adjusted prices may contain current corporate-action revisions. Session-close entry may differ from achievable executions, especially on early-close days, for which the fixed 16:00 decision proxy is conservative about label timing but not observed intraday execution.

Six features are log lower/upper disclosed bounds, disclosure delay, earlier knowable member/ticker purchases in 90 days, and lagged 20-session stock return. A fixed standardized logistic regression uses training data only; annual test folds train only on outcomes whose exits precede the test-year boundary. The baseline is each training fold’s positive-class rate. Metrics include Brier probability error, AUC and accuracy; performance worse than baseline remains visible. A member-cluster bootstrap gives an exploratory interval, with residual market/ticker dependence acknowledged.

Cost defaults to an assumed 20 basis points round trip, adjustable from 0–500. A flat equal-capital cost is applied to both stock and benchmark; excess return therefore stays unchanged. Gross and net levels remain visible. Event-return standard deviation, loss rate, fifth percentile and worst event describe overlapping event outcomes, not portfolio risk. No Sharpe/drawdown, investment recommendation or strategy-profitability claim is made. Spread changes, market impact, taxes, implementation latency, selection bias and multiple-comparison risk are not fully modeled.

Existing legacy studies retain their original results and methodology. Their evenly spaced retrospective sampling and later amendments are identified; they are not relabeled as historical-version-correct experiments.


## Possible repeated disclosures and organization display

The event browser groups possible repeated disclosures across different filings only when member ID, reported owner and raw owner code, action/partial-sale status, trade date, exact asset label, ticker, asset type and both amount bounds match. Missing dates or bounds do not qualify. If matching rows occur more than once within a filing, that candidate set stays separate to avoid hiding legitimate repeated trades. Unknown ownership remains unknown and is explicitly cautioned. These are presentation groups, not verified economic-event merges.

Grouping uses active versions available at the selected cutoff and only records matching the current filters. Pagination counts displayed groups; the event count, asset-label counts, scores, laboratory studies and CSV rows retain individual upstream event identities. CSV exports add possible-repeat group IDs and filing counts for the selection. Event-to-THREAD evidence carries a possible-repeat warning without replacing source coordinates. No later filing or amendment is used to group an earlier historical selection.

Organization panels and ranking previews show one person per supplied FEC candidate ID (or Bioguide ID, otherwise exact reported name plus district), with expandable dated source entries. Unresolved names without identifiers or districts remain separate. The leaderboard still counts distinct covered candidate keys. Saved entries are selected examples, not a complete contribution ledger, and are not summed into donation totals.
