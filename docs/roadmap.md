# Implementation roadmap

This is the maintained development checklist. Update it in each implementation PR, record what actually passed, and never mark a gate complete merely because code exists. Unchecked items are remaining work; a PR containing checked items is not integrated until merged and verified on main.

See [delivery plan](delivery-plan.md) for ordered blocks, dependencies and acceptance gates.

## Phase 0: foundations
- [x] Initialize repository, documentation, ignore rules and synthetic CI on Linux and Windows.
- [x] Stable URL identity, directed hyperlink graph, observed/discovered nodes, shortest navigation depth, atomic JSON export.
- [x] Static HTML metadata extraction and link resolution.
- [x] Strict TOML and Python 3.11+ standard-library foundation.
- [x] Establish MIT licensing for project-authored software.
- [ ] Verify third-party dependency and asset licensing before release.

## Phase 1: native crawler
- [x] Exact-host URL policy, public IPv4/IPv6 DNS validation, pinned TCP, verified TLS (PR #2).
- [x] Sequential HTTP transport, attempt budget, response body bound, redirects and authorization hook (PR #3).
- [x] Implement conservative robots rules and origin-bound acquisition; parse bounded uncompressed XML sitemaps/indexes (PR #4).
- [x] Verify robots and sitemap regression suite on Linux/Windows; integrate PR #4.
- [x] Implement origin-bound site session, crawl-delay pacing, cooperative session duration and bounded sitemap traversal (PR #5, integrated).
- [x] Review robots matching against RFC 9309, add conservative overlap handling and parser checkpoints; unsupported request-rate still fails closed (PR #10, integrated).
- [ ] Full protocol compatibility review, including octet specificity and redirected robots resources.
- [x] Isolate each HTTP hop in a time-bounded subprocess; terminate/reap blocked attempts (PR #6, integrated).
- [x] Bound plaintext HTTP bytes including headers and chunk framing (PR #6, integrated).
- [x] Add cancellation of active HTTP workers and cooperative HTML/XML parsing checkpoints (PR #9, integrated).
- [x] Add shared accepted-document body budget and record usage (PR #13, integrated).
- [ ] Verify hard crawl-wide CPU/time bounds, extended slow-peer coverage and process startup overhead; cooperative checkpoints are not hard CPU limits.
- [x] Integrate per-origin robots policy and shared-budget sitemap discovery for explicitly admitted hosts (PR #10, integrated).
- [x] Queue additional-origin sitemap declarations lazily, sharing cumulative sitemap and discovery budgets (PR #13, integrated).
- [x] Implement internal deterministic page frontier with page/depth/discovery/link budgets, deduplication and basic error accounting (PR #7, integrated).
- [ ] Verify frontier regressions, CPU/cancellation and coverage semantics; integrate live CLI only after safety gates.
- [x] Record successful redirect chains and separate sitemap discoveries from hyperlink edges in the draft graph (PR #7, integrated).
- [x] Preserve observed redirect hops on failed page acquisitions, add node discovery sources and detailed coverage, and export complete snapshots atomically (PR #8, integrated).
- [x] Preserve sitemap acquisition and partial redirect provenance (PR #10, integrated).
- [x] Implement bounded structural graph v1 import validation (PR #11, integrated).
- [ ] Stabilize final graph schema and validate optional crawl diagnostics.
- [x] Support explicit hosts, route exclusions and query-variant exclusion without URL rewriting; extend graph contract (PR #10, integrated).
- [x] Reject ambiguous path traversal without rewriting URL identity and stop globally on secondary robots throttling (PR #11, integrated).
- [x] Record scope and configured budgets in complete crawl snapshots (PR #12, integrated).
- [ ] Complete scope edge-case review.
- [x] Implement offline configuration CLI and internal crawl orchestration with unique atomic outputs, logs and exit codes (PR #10, integrated).
- [x] Add an explicit restricted single-host HTTPS pilot CLI, with mandatory authorization and synthetic regressions (PR #18, integrated).
- [x] Enable a bounded operator-run HTTPS `crawl` profile following operator-reported functional pilot acceptance (2026-12-03); retain authorization, robots and transport safeguards. Independent security and expanded live validation remain open.
- [x] Add synthetic full-pipeline integration tests for multiple origins, scope, robots and export (PR #10, integrated).
- [ ] Complete security regressions and authorized controlled end-to-end smoke test only after security gates pass.

Phase exit: reproducible bounded native crawl, truthful coverage/errors and versioned graph; no production claim before security review and tests.

## Phase 2: offline structural viewer
- [x] Define bounded validated structural graph import and legacy v1 compatibility (PR #11, integrated).
- [x] Generate self-contained HTML with embedded structural graph and restrictive CSP (PR #11, integrated).
- [x] Add real Chromium file:// smoke test in Linux CI (PR #11, integrated).
- [x] Add real Chromium interaction coverage for search, filters, selection focus, language and analytics (PR #14, integrated).
- [ ] Extended keyboard/assistive-technology and asset/licensing verification.
- [x] Implement paginated search, selection, filters, page details and bounded directed neighborhood (PR #11, integrated).
- [x] Add bounded global depth distribution and filter navigation (PR #12, integrated).
- [x] Add bounded global directed graph sample with real edges and explicit truncation (PR #16, integrated).
- [x] Add filtered paginated global graph navigation and metric sizing (PR #19, integrated).
- [ ] Evaluate simultaneous large-graph layout only if the pilot demonstrates a need.
- [x] Implement initial ES/EN interface, inert data embedding and render caps (PR #11, integrated).
- [ ] Broader accessibility review and larger-data performance validation.

## Phase 3: Search Console and SQLite
- [x] Verify current Google Search Analytics query, pagination, data limits and read-only scope; document credential boundary (PR #12, integrated).
- [x] Implement optional desktop read-only OAuth with ephemeral tokens and bounded API responses (PR #15, integrated).
- [x] Add real optional-library installation and constructor/signature checks without authorization (PR #17, integrated).
- [ ] Validate real consent, property authorization and secure unattended credential policy.
- [x] Implement injectable daily final web page/query collector with bounded pagination and coverage (PR #12, integrated).
- [x] Implement bounded sequential date-range collection, daily checkpoints and stop-on-quota policy (PR #15, integrated).
- [x] Add offline checkpoint planning and resumable collection of missing/capped dates (PR #20, integrated).
- [ ] Validate live collection; evaluate quota-aware retry and unattended scheduling.
- [x] Implement SQLite v1 daily atomic replacement and missing-vs-zero semantics (PR #12, integrated).
- [x] Preserve property and fixed aggregation provenance; exact raw URL joins and synthetic API/DB tests (PR #12, integrated).
- [ ] Validate live collection and property selection.

## Phase 4: analytics viewer
- [x] Embed application-produced SQLite page summaries in offline HTML with exact graph association and unmatched sample (PR #12, integrated).
- [x] Add portable page-level CSV/JSON export, complete unmatched rows, coverage and private query exclusion (PR #22, integrated).
- [ ] Harden arbitrary external database import.
- [x] Add opt-in bounded interactive date filtering, query drilldown, daily observations and unmatched coverage (PR #14, integrated).
- [x] Compute query-visible page CTR and impression-weighted position in local store (PR #12, integrated).
- [x] Expose selected-page query-visible metrics, coverage and missing data in viewer (PR #12, integrated).
- [x] Add equal-length period comparison and shared-query inspection with coverage and missing-data safeguards (PR #19, integrated).
- [x] Add representative 2,000-node/10,000-edge/14,000-row Chromium scale regression and timing output (PR #23, integrated).
- [ ] Validate larger datasets, constrained target platforms and pilot usefulness.

## Phase 5: explainable opportunities
- [x] Define initial explicit structural and query-visible CTR review signals (PR #16, integrated).
- [x] Surface bounded review signals in the offline viewer with evidence and category filter (PR #16, integrated).
- [x] Add offline demo and partial-coverage regression (PR #16, integrated).
- [x] Add actual Chromium demo graph, review filter and navigation checks (PR #17, integrated).
- [ ] Evaluate signal usefulness on an authorized pilot; adjust thresholds only from evidence.

## Phase 6: optional CrawlSEO adapter
- [x] Verify pinned CrawlSEO 0.3.6 source, API router, license, graph persistence cap and incompatible GSC granularity (PR #21, integrated).
- [x] Add bounded read-only SQL export and offline structural import with provenance and omission counts (PR #21, integrated).
- [ ] Validate an authorized real instance, export permissions and coverage.
- [x] Keep optional structural adapter offline and dependency-free (PR #21, integrated).

## Phase 7: automation and distribution
- [x] Document operator-run weekly incremental refresh with explicit historical dates and existing report export (PR #20, integrated).
- [x] Add historical graph comparison with source/scope checks and explicit missing-snapshot semantics (PR #22, integrated).
- [x] Add coherent local report bundle generation, completion manifest and artifact verification (PR #23, integrated).
- [ ] Unattended scheduler/credential policy and retention.
- [x] Add local development package, CLI entry point, bundled template and installed-package smoke checks (PR #17, integrated).
- [x] Document beginner-native setup, Google Cloud configuration, private credential paths, upgrades and report workflow (PR #24, integrated).
- [ ] Distribution, unattended retention and validated real deployment.
- [ ] Validate Windows/Linux x64; evaluate Linux ARM64 separately before claiming support.

## Phase 8: consolidation
- [ ] Review architecture for overengineering, consistent contracts, accessibility and performance.
- [ ] Full regression/security review and reproducible release procedure; document supported scope and limitations.
- [ ] Release only with verified license, dependencies and tests.

## Current baseline

PRs #1 through #27 are merged and main CI passed. The analyst workspace increment expands the portable viewer with rankings, query inspection, daily history, shortest paths over the full snapshot, structural review and CSV/JSON reports. CI pending. Actual Google consent remains unverified. Cross-snapshot structural history and period comparisons remain available in the older report commands.

## Operational profile (2026-12-03)

The operator reports successful functional pilot validation and requests routine internal use. The bounded HTTPS CLI and configuration example enable that workflow without an unlimited mode. Pilot and Google checkpoints remain available. No raw acceptance logs, independent security certification or actual expanded-site results were provided; release-specific third-party compliance, larger real workloads and unattended operation remain unresolved. Portable viewer improvements through PR #34 are merged; see its documentation for supported modes and limits.


## Phase 9: optional web platform (PR #36)

- [x] Authenticated single-operator catalog and read-only bounded HTTP analytics API.
- [x] Shared served viewer without changing the committed portable artifact.
- [x] Explicit llama.cpp/OpenAI profiles, schema validation, no automatic fallback, cache and durable budget reservations.
- [x] Single-turn structured analytics chat and authorized stored-content search.
- [x] Versioned lexical taxonomy, optional TF-IDF grouping, incremental model labels and operator review.
- [x] Equal-window trends, explainable opportunities and technology/sector combinations.
- [x] Durable single-worker jobs, cancellation, recovery, status and JSON reports.
- [x] Native Windows/Linux and private Docker deployment; synthetic browser, wheel and container tests.
- [x] Synthetic functional validation reported on SHA 47127ce6f00f80b2ebd336b8fe6dd44680f1e3cf; four CI jobs independently verified.
- [ ] Accept each enabled real provider, real Search Console consent/property access and authorized corporate data.
- [ ] Characterize target concurrency, resource use and recovery; review outstanding container CVEs.
- [ ] Verify third-party compliance before distribution; no public release or production certification.
- [ ] Evaluate optional embeddings against a representative corpus before adding a second model.

See [acceptance evidence and gates](aceptacion-plataforma.md) for the
distinction between integration and operational acceptance.
