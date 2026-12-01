# Validation findings — 2026-11-30

## Source integrity and sample audit

All 45 downloaded Parquet shards matched the pinned manifest’s byte sizes and SHA-256 values. Complete source tables contained 10,916 filings, 187,985 extracted rows and 183,292 event versions across 2012–2026. The House five-year selection retained 63,417 raw rows and 62,236 versions of 62,228 events. Event/source joins, contributor lineage coordinates and complete, non-overlapping version chains were checked. These integrity checks do not establish the truth of the source assertions or perfect extraction.

The reproducible source audit selected 29 PDFs across annual and edge-case strata; all original bytes were retrieved and fingerprint-verified. The strict independent parser supported 20 files and could not handle nine. Within supported files it compared nine fields per transaction as multiset rows:

| Sample | PDFs | Fully agreeing PDFs | PDFs with field differences | Unsupported PDFs | Exactly agreeing rows / compared rows |
|---|---:|---:|---:|---:|---:|
| Development | 13 | 9 | 1 | 3 | 48 / 50 (96%) |
| Held out | 16 | 9 | 1 | 6 | 19 / 20 (95%) |

These are conditional exact-row agreement rates against another parser, not population extraction accuracy. Unsupported files include missing/open-ended bounds and other layouts. Model-assisted upstream extraction remains unverified on most of the archive. No unsupported file was counted as a pass, and no held-out-driven parser adjustment was made.

Visible original-PDF spot checks, performed separately from the text comparison:

- **20023767, page 1 (development, amendment):** the printed IDs 2000111428/2000111429 are separate from the Boeing and Simon bond descriptions. The independent parser included those IDs in the asset label; the upstream label correctly kept them separate. Both amount/date/action fields visibly agree. This is a known legacy-parser formatting issue; it was not silently treated as zero disagreement.
- **20022919, page 1 (held out):** the Banc of California preferred-share label wraps `Non-` and `Cumulative` across lines. The exact comparator preserves a spacing disagreement. The visible sale date 2022-03-15, notification 2022-03-31, unstated owner and $1,001–$15,000 range agree. Its nonstandard preferred ticker stays unresolved rather than guessed into a common-stock price series.
- **20019621, page 1 (held out, missing bound):** the first two spouse municipal-bond rows show $50,001–$100,000; the third spouse Treasury sale says “Spouse/DC Over $1,000,000.” An absent upper bound is appropriate; replacing it with zero would be wrong. The strict parser’s refusal remains reported.
- **20023987, page 1 (development, missing bound):** the visible spouse Treasury rows show the same open-ended “Spouse/DC Over $1,000,000” category. The page and rows were inspected, without claiming that this spot check validates the full multi-page document or all unsupported files.

Machine-readable filenames, source URLs, hashes, splits, strata and mismatch tuples are in [validation-results.json](validation-results.json). Rerunning the audit requires the optional local original PDFs; otherwise their status changes to original_not_cached. No private research databases are needed.

## Heuristic stability

At 2025-12-31, production Suspicious Factor returned 61,957 scored/partially scored events and 271 unscored events. 9,910 had a nonzero score and 4,004 reached 50 points. These are research flags, not verified misconduct.

| Predeclared alternative | Top-100 overlap with production |
|---|---:|
| Filing interval 45 days | 80% |
| Filing interval 90 days | 83% |
| Shorter pattern windows | 75% |
| Longer pattern windows | 63% |
| Range threshold 2× / 8× | 97% / 98% |
| Weights 40/30/30 | 50% |
| Timing-only baseline | 45% |

Ties are broken by event ID. Parameter sensitivity is substantial; rankings should not be presented as objective culpability. There is no adjudicated misconduct label set, measured misconduct precision/recall or calibrated probability. Production thresholds were not optimized using the held-out PDFs.

## Completed historical experiments

Two predeclared studies use a 2021 formation cohort, evaluation entries in 2022–2025, a 200-event cap, 20-stock limit and fixed earliest-arrival annual quotas. Each produced 194 complete observations across 33 member identities. Six selected events lacked usable market history. ENLC and the historical FB label were unavailable/unconfirmed; the system did not infer aliases. Current adjusted-price revisions, cohort/early-year selection and overlapping exposures limit interpretation.

| Holding sessions | Mean stock return gross / net at 20 bp | Matched SPY gross / net | Mean excess | Event net SD | Net 5th percentile | Worst net event |
|---|---:|---:|---:|---:|---:|---:|
| 20 | 1.360% / 1.160% | 1.077% / 0.877% | +0.283 pp | 9.562 pp | −10.194% | −27.151% |
| 60 | 2.048% / 1.848% | −0.384% / −0.584% | +2.432 pp | 19.450 pp | −22.727% | −41.279% |

The 20-session model’s Brier error was worse than the constant training-rate baseline in all three later-year folds (2023–2025). The 60-session model improved in two of three. Results do not establish a dependable predictive edge. Costs of 0, 20 and 100 basis points were compared on the identical observations; equal flat costs lower stock and benchmark equally, leaving excess return unchanged. This is a deliberately simple cost sensitivity, not an execution model. Risk metrics describe event outcomes, not an implementable portfolio.

Complete settings, observations, active version/decision timestamps, features, purged fold cutoffs, source fingerprints, market retrieval dates, omissions and cost scenarios are in [laboratory-20-sessions.json](laboratory-20-sessions.json) and [laboratory-60-sessions.json](laboratory-60-sessions.json). Earlier saved studies retain their original methodology; these new results do not rewrite them.

## Software and usability verification

The final release record in RELEASE.md records the test/build totals and local launch/browser checks. Behavioral tests cover date-boundary changes, version/source joins, unknown values, corrupt download preservation, exports, revision-pinned THREAD handoff, future correction exclusion, formation-year separation, changed ticker before entry, costs and purged evaluation. Tests are not independent validation of every source or every narrative claim. This Mac has been tested; no second clean computer, exhaustive accessibility audit or production multi-user security/load test is claimed.

The live event-to-THREAD check found and corrected two integration errors before publication: distinct event IDs in one PDF were being grouped as conflicting versions, and a topic’s “as of” cutoff year was being mistaken for a trade-year filter. Regression tests now distinguish separate trades from genuine versions of the same event and retain older trades under an availability cutoff. Earlier saved case versions are preserved rather than rewritten.
