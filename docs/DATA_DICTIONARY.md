# Data dictionary

There are three distinct units: a source PDF (filing), its extracted physical rows, and a reconciled economic event with one or more historical versions. Do not add these counts together. A reporting member is not necessarily the owner of the asset.

## Reconciled-event snapshot

`data/snapshots/hf-house-2021-2025.json.gz` contains `provenance`, `coverage`, `filings`, `raw_rows`, `events`, `notices` and `availability_note`. JSON null means unknown/not supplied; zero remains a numeric value. CSV exports leave null values blank. Dollar amounts are disclosed USD bounds, never exact execution values, balances, holdings or calculated profit.

| Field | Meaning and treatment |
|---|---|
| `event_id`, `version` | Publisher’s stable event key and positive version number. Together unique. An event counts once at a cutoff. Reconciliation is a publisher assumption, not independent proof of transaction identity. |
| `member_id`, `member_name` | Bioguide identifier and normalized historical reporting-member label. Exclude unresolved/non-member event identities. This is not a census of current Congress. |
| `filer_name_as_reported`, `state_district` | Preserved filer text and filing district. Officeholder roles and districts can change over time. |
| `owner`, `owner_code_raw` | Normalized ownership category and original code when present (SP spouse, JT joint, DC dependent child). `not_indicated`/null are unknown, never assumed self. Do not pool spouse and dependent transactions as personal purchases. |
| `action`, `partial_sale` | Purchase/sale/exchange and partial-sale indication. A sale does not prove a complete position was closed. |
| `trade_date` | Reported transaction date, possibly null or earlier than the sampled filing years. Not the publication date. |
| `notification_date`, `filing_date` | Reported notice date and source-index filing date, separately retained. A date interval alone is not a legal violation determination. |
| `first_available_at` | Publisher’s first public-availability boundary for the economic event. Controls sample inclusion, not trade year. |
| `available_at`, `superseded_at` | Version validity: available ≤ cutoff < superseded. Null superseded means no later version in this pinned snapshot. Converted to UTC; naive source timestamps mean UTC. |
| `availability_source` | Upstream boundary method. House filing-date end of day is an assumption; exact online posting time was not observed. Calendar cutoffs use America/New_York end of day, with daylight saving. |
| `asset_name`, `ticker` | Reported label and publisher ticker; null ticker remains unknown. No automatic merger of different share classes, preferred securities or historical aliases. Labels are not independent verified issuer IDs. |
| `asset_type_code`, `asset_type_label` | Source code and label where available. ST listed-stock category does not itself validate a market-price match. CT crypto is distinct; a meme-token subcategory is editorial metadata, not a Clerk code. |
| `amount_min_usd`, `amount_max_usd` | Nullable disclosed numeric bounds. Open-ended/missing upper bounds stay null. Laboratory excludes missing bounds; exports and display preserve them. |
| `filing_id`, `source_row_index` | Source document key and **zero-based extraction row index**. The index is not a printed PDF transaction ID or this app’s legacy row number. |
| `source_transaction_id`, `contributor_row_ids` | Printed transaction ID if extracted, and publisher contributor coordinates. Preserved for lineage; no index+1 conversion. |
| `source_url`, `source_sha256` | Official original PDF link and expected document bytes fingerprint. Matching the fingerprint proves copy identity, not truth of assertions in the PDF. |
| `identity_source`, `comment`, `quality_flags` | Attribution/method, source notes and transparent missing/inconsistent-field flags. Upstream extraction `ok` is not our verification grade. |

Raw tables preserve publisher names (`docId`, `rowIndex`, `ownerCodeRaw`, `amountLow`, `amountHigh`, `printedTicker`, `filingStatus`, etc.) alongside the normalized events. Raw filing-year rows and first-availability event years need not have identical document populations. Later versions outside the sampled years remain in the event version chains; `version_source_filings` and `version_source_rows` preserve their out-of-window source records separately from the filing-year counts.

## Original source archive

`2021-2025.json.gz` preserves the Clerk annual index entries, PDF hashes, parser outcomes and accepted transactions. Its `row_number` is this adapter’s one-based parsed row sequence, not necessarily the printed PDF ID. Imported rows, repeated rows and amendments remain visible. Unsupported PDFs are marked Needs review rather than silently parsed. ARGUS’s archive calculations, automatic THREAD discovery and the Network map still use this original adapter; they do not silently mix in the larger event population. The Disclosures selector identifies which population is displayed. Event investigations are explicitly transferred from reconciled events and retain their cutoff/revision.

## Research and analytics

Saved questions, job settings, source excerpts, claims, graph endpoints, versions and results are stored locally in compressed SQLite packets. They are excluded from the repository. Source publication dates, reported event dates, retrieval timestamps and research completion times remain separate. A saved narrative is an interpretation with evidence and gaps, not a verdict.

Suspicious Factor fields expose score, scored/partial/unscored status, checks, points, availability and references. Null is unscored; zero is no detected flags within the available checks. See RESEARCH_METHODS.md for fixed production rules and sensitivity evidence.

Laboratory records retain filing dates, exact entry-decision time/version for event studies, actual session entry/exit dates, six features, gross/net stock and SPY returns, excess return, binary outperformance target, missing-price reasons and source fingerprints. Cost is an explicit assumption in round-trip basis points. No portfolio weights, holdings, Sharpe or misconduct probability are inferred.
