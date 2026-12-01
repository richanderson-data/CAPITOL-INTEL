# CAPITOL INTEL

A local research terminal for inspecting U.S. House periodic transaction reports. Software is [MIT licensed](LICENSE); public records have [separate data-use terms](DATA_NOTICE.md). The Disclosures workspace covers 2,730 reports listed with filing type P in the Clerk’s annual indexes for 2021–2025. [House financial disclosures](https://disclosures-clerk.house.gov/FinancialDisclosure/ViewSearch)

## Five-year event research and validation

In **Disclosures**, switch between the original source archive and **Reconciled events (Hugging Face)**. The latter contains 62,228 House events across 231 identified reporting members, with 62,236 retained versions and 63,417 raw rows. Choose a **Known by** date, member, owner, trade year and asset code; inspect a correction history; export CSV; or develop the selected event in THREAD. The source’s commit, availability assumptions and zero-based source coordinates stay visible. This does not represent all members of Congress or all holdings.

The original archive remains the population for ARGUS archive calculations, Network and automatic THREAD discovery. The larger event population is explicitly used by the reconciled-event browser, event-to-THREAD handoff and recommended laboratory studies. The app does not silently combine their counts.

See the [data dictionary](docs/DATA_DICTIONARY.md), [scope and methods](docs/RESEARCH_METHODS.md), [measured validation findings](docs/VALIDATION.md), and [group handoff](docs/GROUP_HANDOFF.md). The field audit reports unsupported layouts and discrepancies; the Suspicious Factor sensitivity analysis is not a misconduct-accuracy claim. Two reproducible laboratory reports preserve mixed model results, missing prices, costs and risk.

## Disclosures briefing

The opening Disclosures workspace combines the transaction terminal with a compact briefing of recent cited investigations, worker status and the latest completed laboratory result. Political reach and archive context expand on demand. The original transaction artwork forms a faded editorial background rather than a separate poster. Each finding opens its investigation or original citations. Historical observations retain their evidence dates. The briefing uses saved results and works without a model or a fresh internet search. Legacy `#command` links open this combined workspace.

## Disclosures

**Trades** searches imported rows by asset, member, activity, and trade year. **Filings & Coverage** filters the register by Clerk index year and import status and opens the original House PDF. The index year determines where the Clerk publishes the PDF. A report can show an earlier trade date or a later filing date. Reports that need review show the reason and remain accessible as PDFs. Ticker search covers imported transactions.

The compressed release in `data/snapshots/2021-2025.json.gz` records the index and PDF fingerprints, source URLs, import outcomes, and accepted rows. The API builds a local SQLite search database from the release on startup. The original July 2025 snapshot is available as a fallback. Cached documents in `data/raw/` are excluded from Git. The local PDF endpoint checks the file fingerprint before serving it.

## Network: Map and Rankings

Open **Network → Map** for the 3D map of imported disclosures. Drag the map or use the arrow keys to orbit, and use the zoom controls to move closer or farther away. Focus on a member or asset, then select a node or connection to see the rows that support it. Each evidence row opens the corresponding transaction in the terminal and links to the official PDF. Across filings, the graph groups assets when both the reported ticker and asset name match. Filing records that need review remain listed under Disclosures → Filings & Coverage.

Network combines the 3D NEXUS map and political-reach rankings under one navigation item. Member focus carries between views when an explicit FEC candidate ID or an unambiguous full-name/district identity matches the documented member profile. Unmatched identities and missing index-year nodes show a coverage message rather than a substituted officeholder or unfiltered map. Rankings retain their year, group and record-type filters when switching views. Map index years and campaign-record years remain separate. Legacy `#nexus` and `#influence` links open the corresponding Network view.

NEXUS opens on the latest index year. Switch years to explore the historical networks and select a node to inspect its connected records. Transaction links retain the filing row. Affiliation links carry the relationship type and its source. Available profiles include official portraits, the 2024 election party and archive district, dated House roles, selected public links to other officials, 2023–24 FEC committee payments, and sample 2025 LD-203 records. Profiles match the filing name and district. Committee, PAC, and LD-203 entries link to their public records. LD-203 samples use organization reports, match the named honoree, and retain up to four distinct registrants per member. The FEC sample ranks individual reported 24K payments, without combining them into totals.

**Network analysis** compares every eligible reporting-identity pair in the selected index year using a hypergeometric overlap model and Benjamini–Hochberg adjustment over the full family of comparisons. Results expose observed and expected shared securities, adjusted p-values, identity exclusions and original filing rows. The null assumes random selection from observed securities; correlated sectors and incomplete disclosures limit interpretation. Co-disclosed transactions do not establish holdings, coordination or misconduct. Expanding a member adds one selected filing’s assets while retaining direct connections.

The interface serves a local profile snapshot from `frontend/src/memberProfiles.json`. Rebuild it from the cached Clerk XML, FEC 2024 `cn`, `cm`, and `pas2` archives, and cached Senate results with `PYTHONPATH=backend .venv/bin/python -m app.member_profiles --cached-only`. Omit `--cached-only` to fetch missing LDA results.

## ARGUS Assistant

With Ollama running locally, open ARGUS to find or count reported trades, find the most recent matching trade, or find the highest disclosed range ceiling. Select an installed model from the menu. Ollama interprets the question as search filters. CAPITOL INTEL queries the five-year House archive and builds the answer from those records, with links that open the exact filing rows and the official PDFs.

With **Use web sources** selected, ARGUS can look up public questions across topics. Simple archive matches run locally. Date, time, and basis point conversions use local tools. For supported issuer directories, ARGUS reads current leadership directly from the official page. Its broader research path searches public sources, reads accessible pages, and uses the selected local model to summarize cited excerpts. It can combine archive results and public research in one response. It checks source IDs and numeric values against cited excerpts, labels sources by provenance, and displays news headlines and unread search results as leads for review. Clearing the checkbox makes the session local-only.

The built-in **public news service** aggregates BBC Business, CNBC, NPR Business, Federal Reserve and Apple Newsroom RSS/Atom feeds, with optional indexed Google News headlines. It reads permitted original publisher pages, distinguishes publication dates from feed update dates, keeps unread headlines as leads, and reports provider/date coverage. This service also supports THREAD and keyword watches. Recent feeds and partial indexed results are not an exhaustive historical newspaper archive. Inspect `/api/news/providers` and `/api/news/search` for provider details.

**Save sourced answers** adds an evidence packet to the **Saved answers**. Repeated questions share one searchable entry with earlier answers folded beneath it. Exact answer links reopen the original packet, and explicit links connect an answer to investigations developed from it. Notes retain the question, answer, exact filing rows, external source excerpts, and retrieval date. The stable note IDs and evidence payloads are available through `/api/argus/log` and `/api/argus/log/{id}` for the investigation board. The app preserves original links when reopening a note from an older archive revision.

**Keyword watch** checks the Federal Register and recent news headlines. Enter comma-separated phrases to require each phrase to match. **Update info** runs active watches once. **Search past 5 years** collects selected news leads and official documents for the last five completed calendar years. Congressional disclosure and stock-trading watches also link the Clerk's annual filing indexes. It saves dates, publishers and source links, with coverage shown separately for each year. Search results reflect the providers' available coverage. News headlines remain leads for source review.

**ARGUS maintenance** in Research jobs owns the update schedule. Automatic updates are off by default. Once enabled, the running local server refreshes active watches daily and runs evidence audits and available project tests weekly. **Run checks** runs the audit on demand without enabling the schedule. Existing research and watch history are retained locally. Evidence packets are compressed in `data/argus-jobs.sqlite3`, and new evidence writes are limited by a 20 GB budget for the project's `data` directory.

ARGUS can compare publicly traded stocks reported by members whose principal campaign committees received a direct contribution from AIPAC PAC in the 2023–24 FEC data. It uses positive, itemized 24K rows for committee C00797670 with blank memo fields, counting distinct reporting members per stock and preserving the underlying purchase and sale rows. The comparison uses the local House and FEC snapshots. Rebuild the FEC slice from the cached 2024 FEC archives with `PYTHONPATH=backend .venv/bin/python -m app.fec_archive`.

In ARGUS, open **Research jobs** and run the crypto disclosure review. It groups searchable transactions filed under the House crypto code (CT) by reporting member. The brief records archive coverage, purchase and sale row counts, and citations. The job runs without Ollama and saves one brief per archive version in `data/argus-jobs.sqlite3`. The local server can finish a queued review after the tab closes. Completed briefs are available in the same panel after a restart.

## THREAD Investigation Board

THREAD opens to one searchable list of saved investigations, historical tests, and evidence boards, with type filters and Show more. Earlier versions stay within each case rather than appearing as competing cases. A short background status links to Activity. **Find leads** runs discovery using the saved year window. **Automation** opens the shared Activity panel for the year window and daily discovery. Activity also owns the queue and history. **Research a specific question** starts a targeted case from the case inbox. Daily discovery defaults to off for new installations and runs while the local server is running. An unchanged evidence window adds no duplicate cases.

THREAD discovers ranked cases from repeated trades, shared reported assets, and exact issuer matches to campaign or lobbying records. **Find leads** queues up to three unseen cases per scan and develops each with contextual public research. Ranking reflects documented coverage, specificity and dated proximity. Source fingerprints prevent duplicate jobs. Legacy statistical tests remain accessible in saved boards.

Every completed research run opens a **Story** with a concise takeaway, why it matters, a short chronology, three source-backed findings, and explicit unresolved points. The chronology uses valid dates on sourced narrative findings and keeps the sequence’s beginning and ending when sampling a longer sequence. It is a reading preview rather than a complete trade history. Context records and a dated trade are prioritized; headline-only leads and inferences are excluded from the supporting-record selection. Saved excerpts and metadata-only counts remain distinct. Conflicting or corrected evidence stays visible above the story. **Research details & complete evidence** preserves the full saved account, additional findings, checks, coverage, methods, versions and source excerpts. **Evidence wall** and **Full timeline** remain available, with citation tracing into the wall. No saved evidence packet is rewritten by this presentation. Local calculations summarize trading sequences. Public facts use exact readable source excerpts, with publication dates kept separate from event dates. Headlines and search snippets remain leads. A claim links directly to its supporting board nodes. Search cases by person or topic and filter observation years.

Context research checks legislation, committee records, company filings and announcements, reporting, corrections, and exact-recipient USAspending contract awards. Each case shows which sources were retrieved and which checks remain incomplete. Contract performance dates retain their original meaning. Collection is bounded and does not claim exhaustive coverage of these sources.

Company context resolves a unique exact legal issuer through SEC EDGAR search, confirms its CIK against the submissions API, and reads the latest two financial filings and two current reports in the case window. It follows up to two historical index segments, caches bounded JSON responses for ten minutes, and attempts at most two original documents per issuer. A blocked document host stops further document attempts in that run. Metadata-only records explicitly identify unread document text; they cite the exact current or historical SEC index and retain an original-filing link. Filing dates and reporting periods remain separate. Coverage shows document excerpt counts and incomplete historical index checks.

When document text is unavailable, SEC Company Facts supplies revenue and net-income observations matched to the exact issuer, accession, form, filing date and reporting-period end. Quarter and full-year intervals remain explicit; conflicting values are excluded. The cache retains only the required concepts. Microsoft earnings releases have an additional issuer-hosted adapter: fiscal period, issuer, publication date and reporting-period text must match before a release is accepted. These releases remain separate publications with their own citations.

Legislation and committee context use GovInfo's public search directly, reading up to three search hits per collection and retaining up to two relevant documents. Original MODS metadata verifies the package identity and date issued. Sponsor/cosponsor links require the exact named member, Bioguide ID and recorded role; committee metadata does not establish attendance. Hearing mentions remain document mentions. Government metadata and document text have separate citations. The date issued is retained as a document date, while an unknown online publication date stays unset. This avoids depending on general web search for bill and hearing discovery. Public document source copies are sampled, not a complete bulk legislative archive.

Identity checks retain dated member identities, separate securities and issuers, and flag uncertain aliases, amendments and duplicate-looking rows. Only identical filing-row fingerprints are collapsed in derived counts. Verification compares shared record identifiers, contradictory values, explicit corrections, ownership codes and repeated transactions. Confirmed revisions change the narrative; unresolved conflicts remain visible with the original excerpts. The board labels documented relationships and links each one to its source. Case ranking exposes its component scores, evidence dates and review flags. Organization and event-period filters narrow the case inbox.

**Check for updates** creates a new version, preserving the prior evidence packet and showing added, removed or revised sources. Daily discovery is off by default. When enabled, the running local server checks for new candidates and refreshes up to three existing cases that are at least a day old. The queue continues while the tab is closed and resumes after a server restart.

Evidence packets and saved boards are compressed in `data/argus-jobs.sqlite3` under the shared 20 GB data budget. Public research depends on reachable providers and readable source pages. The case, version, citation and graph checks exercise missing and contradictory sources, amendments, identity ambiguity, rejected model output, exact filing rows, duplicate jobs and graph connectivity.

## Influence leaderboard

The **Network → Rankings** leaderboard covers 446 House candidate identities from the 2024 FEC incumbent cohort and original archive cohort. Each group scores one point for each distinct covered candidate with a matching record. Year, member, and record-type filters apply before scoring. The first finding and original filing examples are visible above the leaderboard. FEC records cover 2023–2024. LD-203 honoree samples cover 18 members in 2025. Rebuild the snapshot with `PYTHONPATH=backend .venv/bin/python -m app.influence`. Additional official House profiles come from the dated Clerk roster and can be rebuilt with `PYTHONPATH=backend .venv/bin/python -m app.member_profiles --extend-roster --cached-only`.

## Research Laboratory

Run a saved, publication-aware purchase-event study against matched SPY closes over 20 or 60 stock sessions. Each observation retains the original filing rows, actual entry/exit dates and stock/benchmark outcomes. The recommended reconciled-event study forms a stock cohort in the first selected year and excludes that year from evaluation. It uses versions active at entry and fixed earliest-arrival annual quotas in later years. Legacy studies remain available as explicitly retrospective comparisons. Cost assumptions, gross/net returns and event-level risk remain visible. Missing securities and incomplete windows are disclosed. Adjusted daily prices are cached with retrieval timestamps and SHA-256 fingerprints under the shared data budget. Cached studies run without new price downloads.

A fixed logistic-regression pipeline standardizes features using training data only and evaluates later calendar years. Training observations whose outcome exits cross the test-year boundary are purged. The baseline uses each training fold’s positive-class rate. Fold Brier error, accuracy, AUC, cutoffs and last-fold coefficients are visible; weak performance is preserved. A seeded member-cluster bootstrap reports an exploratory interval for average excess return. Event averages are not portfolio returns; overlapping exposures, sampling and provider price revisions remain limitations; legacy studies also include later archive amendments. Every completed study exports its parameters, source fingerprints, observations and model results as JSON. No model pickle or remote AI service is required.

## Shared Activity panel

Open **Activity** from the header of any workspace. **Work & history** shows jobs, failures, saved-report links and schedule status. **Automation & checks** contains THREAD discovery settings, daily keyword-watch updates, weekly evidence audits, storage usage and manual checks. Closing the panel returns to the same workspace; Escape and keyboard focus trapping are supported. **Pause queue** persists across restarts and prevents new claims across ARGUS reviews, watches, maintenance, THREAD discovery/research and laboratory studies. Already running work can finish. Resume releases queued work without deleting history or changing saved schedules. Activity replaces the separate Agent Control navigation item, ARGUS Research jobs tab and THREAD queue/history settings. Crypto reviews remain accessible as saved reports from Activity, with links selecting the exact review. Legacy Agent Control and THREAD settings links open Activity. Fresh installations leave automatic maintenance and discovery off; explicit user settings are preserved.

## Shared profiles and evidence

Member names, organization profiles and citation buttons use a shared inspector across Disclosures, Network, THREAD, ARGUS and the laboratory. The inspector preserves the underlying workspace, supports Back for related profiles/sources, restores expanded member sections and expanded organization record lists, and closes with Escape. Organization entries start with 20 records and can expand without losing the source evidence.

Profile matching uses explicit identifiers or a unique full-name/district match; uncertain identities remain as reported. Profile dates remain distinct from historical transaction roles. Sources preserve saved excerpts, publication/event dates, metadata-only flags and original links. A saved House PDF can be previewed only when its source URL, filing ID, fingerprint and local archive endpoint match; the server checks the cached PDF fingerprint when serving it. Source inspection does not re-verify a document or fetch arbitrary remote pages. House metadata is loaded locally on demand. A profile can focus its verified identity in Network; missing historical map identities remain explicitly unmatched.

## Local release

Double-click **Start CAPITOL INTEL.command** on macOS. The launcher validates the local environment and serves only the loopback interface. Explicit first-run setup installs the pinned dependencies when needed. See [RELEASE.md](RELEASE.md) for packaging and [DEMO.md](DEMO.md) for an evidence-based interview walkthrough. A release ZIP includes source, a prebuilt interface and public snapshots, while excluding live research databases, credentials, installed dependencies and raw downloads. Optional demo PDFs must pass their source fingerprints. Release manifests list every included file hash.

## Architecture

- React + TypeScript + Vite for the interface
- FastAPI for the local archive and research API
- SQLite for filings and transaction rows
- `pypdf` and a strict adapter for the tested text-based 2025 House PTR layout

Browsing the archive works offline without Ollama. ARGUS uses Ollama on the same computer.

## Reproduce locally

Tested on macOS 15.2 / Apple M4 with Python 3.14.7 and Node 26.8.2. From the project root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.lock
npm --prefix frontend ci
npm --prefix frontend run build
PYTHONPATH=backend .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. The searchable release loads offline. To download the original PDFs and rebuild the five-year release, run the backfill. Append `--cached-only` to work from an existing local cache.

```sh
PYTHONPATH=backend .venv/bin/python -m app.backfill
```

Restart the local server after rebuilding the release.

Run the source regression checks with:

```sh
PYTHONPATH=backend .venv/bin/python -m pytest backend/tests -q
```

## Current limits

The five-year backlog covers U.S. House PTRs. The parser imports supported text-based reports. Image-only filings need transcription and review. Amounts are disclosed ranges. The House disclosure search page lists restrictions on use of these records. [House financial disclosures](https://disclosures-clerk.house.gov/FinancialDisclosure/ViewSearch)

Workflow validation is recorded in [RELEASE.md](RELEASE.md#milestone-6--complete-workflow-validation). Bad saved-case and study links stop explicitly. Pending cases opened from Activity display progress until the board is ready, and an interface-load failure offers a reload recovery screen. Member profiles show selected saved samples rather than complete contribution histories.

## Suspicious Factor

Each selected trade in Disclosures has a **Suspicious Factor** card. Choose **Highest Suspicious Factor** in the existing transaction sort to surface flagged records; existing asset, member, action, and year filters still apply. No additional workspace is added.

This versioned 0–100 score is an unvalidated research heuristic, not a likelihood or finding of corruption, insider trading, profit, or unlawful conduct. Its visible components are a long filing interval (up to 70 points), an earlier opposite-direction trade in the same named security and stated ownership category within 30 days (20), and an unusually large disclosed minimum relative to earlier reported range ceilings (10). Pattern comparisons use earlier trade dates filed by the selected disclosure's index date. The size baseline requires at least five earlier trade dates within 90 days; daily medians prevent one batch from dominating. Identical observations are deduplicated only for comparison baselines, not removed from the archive. Matching reported labels and ownership categories do not establish a single account or closed position.

Missing or inconsistent dates and amended filings are unscored, rather than treated as clean records. Unstated ownership skips pattern comparisons. The 60-day filing-interval threshold is a research choice, not a statutory deadline or violation determination; weekends, exceptions, amendments and original documents need review. Every positive component opens its supporting filing rows. Party, donations, lobbying affiliations and price performance do not contribute points. A zero or incomplete score cannot clear a person of wrongdoing. The current scoring method is `trade-review-v1`; timing context links to [House disclosure guidance](https://ethics.house.gov/financial-disclosure/).

## Rebuild the pinned Hugging Face source

The release includes the normalized five-year event snapshot. To independently download and verify the exact pinned Parquet tables, run `PYTHONPATH=backend .venv/bin/python -m app.hf_disclosures`. Afterward `--offline` rechecks the cached files against their recorded manifest. The cache is excluded from Git; importer writes remain under the shared storage budget. See the methods document and DATA_NOTICE.md before reusing the data.
