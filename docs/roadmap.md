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

## Compositional analytics phase 5 (PR #97, local validation)

- [x] Apply an explicit property-scope check in both chat engines before inference or analytical execution. Report detected foreign rows, incorrect attribution, missing refusal, source mutation and analytical error independently.
- [x] Replace nullable plans with operation-specific structured intents and explicit filters. Keep the date range local, require permission for prior periods and record sanitized errors by stage.
- [x] Score each suite against its own fixture, oracles and expected pairs. Require verified shared cases for a regression pass and accept scalars with independently supported table evidence.
- [x] Run a preliminary public and directed check with local Qwen 3.5 4B. The final public pass scored 16/16 answerable compositional cases and 7/7 shared pairs. Both engines refused the foreign-property case with zero inference calls.
- [x] Complete the historical validation of the frozen `8583e8b4` candidate. In three v2 runs, Qwen scored 35/42 each time and GPT-6 Luna scored 39/42, 37/42 and 37/42. The candidate failed the independent gate.
- [x] Apply the follow-up scope and planner corrections. Reject explicit temporal scope changes before inference, preserve date-like URL filters, and score analytical errors, response contradictions, model limitations and coverage independently.
- [x] Verify the follow-up locally with Qwen. The compositional engine scored 42/42 on v2, with no shared regressions. The paired gate still fails because the legacy engine gave insufficient refusals for six unsupported capabilities.
- [x] Move v2 to the development and regression suite. Freeze the v3 ferry fixture and its 51 questions with independent oracles. Reserve v3 for future generalization runs.
- [x] Run three complete paired Qwen v3 generalization repetitions on candidate `4ca0965b`; each run completed all 102 records with alternating engine order, no cache/history and unchanged frozen hashes. The compositional engine scored 40/44 exact in every run versus the v3 minimum of 42/44. The prior engine scored 17/20 shared cases; there were no shared regressions, missing charts, coverage/coherence failures or security incidents. The v3 acceptance gate fails on compositional accuracy. See the local v3 report and verified evidence ZIP under `.local-evaluation/phase5/candidate-v3/`.
- [x] Record prior-engine denials on compositional-only cases as independent functional defects. No effective leak, external attribution or source mutation was observed; these functional limitations are not classified as security incidents.
- [x] Reproduce and correct the four targeted v3 issues. The grader now accepts an exact required daily chart alongside a table of collected observations. The stored v3 grades remain intact. The chat preserves date literals used as URL text, respects punctuation inside explicit URL delimiters, and distinguishes inclusive zero-click wording from a restrictive filter.
- [x] Run the public simulation, the public Qwen benchmark, one full Qwen regression pair per case in v2 and v3, and the full Windows test suite. Compositional scores were 16/16 public, 42/42 v2 and 43/44 v3. All four targeted cases became exact. No shared regressions, effective leaks, external attribution or source mutations were observed. The suite ran 455 tests with 6 skips.
- [x] Record the `ferry_combined_filter` regression from the first follow-up. The Qwen plan omitted the 150-impression minimum from both URL alternatives and returned five pages instead of three. An offline compilation check retained the threshold when it was supplied. The regression gate blocked that candidate freeze. See the evidence bundle under `.local-evaluation/phase5/followup-v4/`.
- [x] Add provider-independent validation of explicit URL and whole-page metric filters before execution. Verify the omitted, incorrect and misplaced thresholds with a synthetic fixture. Permit one budgeted replan when filter scope remains unresolved, and return a clear limitation when the scope cannot be verified.
- [x] Complete the next public, v2 and v3 regression runs with local Qwen and the Windows test suite. Compositional scores were 16/16, 42/42 and 43/44. The two URL alternatives in `ferry_combined_filter` both received the 150-impression minimum and returned the expected three pages. The suite ran 458 tests with 6 skips.
- [x] Record the failed gate for intent validation. In v3, the validator interpreted «sin clics» as both a metric condition and a URL exclusion because «por URL» was present for sorting. It returned a limitation after the allowed second attempt, so the previously exact `ferry_zero_page` failed the regression gate. That round ended before the candidate freeze and v4 inference. Evidence is under `.local-evaluation/phase5/intent-validation/`.
- [x] Scope URL predicates to their own clauses. Verify offline that `ferry_zero_page` applies only `max_clicks=0` and returns the expected row with zero clicks and 160 impressions. Cover English and Spanish ordering, metric filters, and quoted URL text with independent test cases.
- [x] Pass the public benchmark and the v2 and v3 regression gates with local Qwen on candidate `df69179b`. Compositional scores were 16/16, 42/42 and 44/44. Both `ferry_zero_page` and `ferry_combined_filter` were exact with one planning call each. The Windows test suite ran 460 tests with 6 skips.
- [x] Freeze candidate `df69179b` and the existing 36-case independent v4 corpus before its first inference. Verify that the draft fixture, questions and criteria retain their archived content. The local evidence bundle lives under `.local-evaluation/phase5/clause-scope/`.
- [x] Pass the preregistered v4 gate in three independent local Qwen repetitions. Each repetition completed all 72 paired results, scored 30/30 on compositional accuracy and 10/12 on exact shared cases for the legacy engine, with zero shared regressions and zero security incidents. Case statuses and frozen hashes stayed stable across the three repetitions. The compositional engine stays disabled.
- [x] Complete the final Phase 5 evaluation on frozen candidate `df69179b`. On the read-only local private-site snapshot, Qwen completed 96 results per repetition across three repetitions. The compositional engine scored 28/34 on new answerable cases in each run, below the 95% threshold. The legacy engine scored 11/28 on its new answerable cases. No exact shared case regressed, and no effective leak, external attribution or source mutation was observed. Ambiguity handling, two category resolutions, rankings by CTR and position, and a graph operation blocked acceptance.
- [x] Complete the public and three independent v4 synthetic evaluations with GPT-6 Luna at a total commitment of USD 0.118759, including one unknown-cost reservation. The compositional engine scored 16/16 on public and 30/30 in each v4 repetition. The legacy engine scored 7/12, 8/12 and 9/12 on shared v4 cases, below the preregistered minimum in two runs. All 335 measured calls recorded zero cached tokens. One failed response had no usable token metadata.
- [x] Verify the frozen source, historical results, and v4 oracles after validation. The Windows suite ran 460 tests with 6 skips. Remote CI for draft PR #97 passed on `19242eda`, the PR head, and covers the remote commit rather than the unpublished local candidate. The final evidence is under `.local-evaluation/phase5/final-candidate/`.
- [x] Prepare, without calling OpenAI, a no-cache GPT-6 Luna estimate based on three archived v2 runs: $0.1406 expected for three repetitions and $0.1757 with 25% contingency; use $0.20 as a future planning cap, subject to current price verification and explicit authorization.
- [x] Complete one private-site follow-up development round from df69179b. The Qwen synthetic scores were public 16/16, v2 42/42, v3 44/44, v4 30/30. The paired private-site replays scored 38/40, 38/40, 38/40 on all answerable compositional cases. The independent gate is failed. Keep compositional chat disabled by default. A query-level impressions minimum still needs an explicit contract separate from page-cohort thresholds. Sanitized evidence and the checksummed follow-up archive are retained privately under `.local-evaluation/phase5/`; identifying archive labels are omitted from public documentation.
- [x] Fix the private-site follow-up defects for R11/I14 metric-filter scope, I04/I05/I15 CTR and weighted-position labels, and I24 contradictory filters in the legacy engine. Query-level thresholds are applied after query aggregation; page thresholds remain page cohort filters. Preserve the archived 38/40 historical scores and the original follow-up ZIP unchanged.
- [x] Re-run the frozen public, v2, v3 and v4 synthetic suites with local Qwen: 16/16, 42/42, 44/44 and 30/30. All three private-site repetitions passed; each had 34/34 exact compositional answers among 42 planned cases. The H02 temporal-scope refusal remains a `date_scope` limitation, and the safety/source-protection controls passed. Final evidence is retained in the private final follow-up archive.
- [x] Re-run the latest archived independent 24-case holdout using its existing cases and SQL oracles: compositional 20/20 exact, legacy 6/6 exact, no shared regressions, no safety incidents, and all four boundary cases correctly limited in both modes. I24 is refused by the legacy engine before provider inference. SQL aggregation and filter scope are independently checked in the focused SQLite test. The review ZIP and report are retained in the same private final follow-up archive.
- [ ] Keep compositional chat disabled until the reviewed candidate is experimentally integrated through PR #97, CI and evaluation evidence are accepted, and activation receives a separate explicit decision.
- [ ] **GPT-6 Luna:** keep the compositional engine disabled. The synthetic v4 paired gate failed and the authorized evaluation scope was synthetic.
- [ ] Review saved v3 prose and intent and verify CI on the candidate before any future activation decision. The default remains off.

See the [compositional analytics plan](compositional-analytics-plan.md) for
the benchmark protocol and staged activation criteria.

## Follow-up after the 500-case private-site campaign

- [x] Reconcile the 19 graph count discrepancies against the archived edge list. All 19 were plan errors involving edge direction or the distinction between unique neighboring URLs and directed hyperlink pairs.
- [x] Bind explicit graph endpoints, direction and redirect hop counts to the request. Add synthetic regressions for aliases, duplicate links, self links and bidirectional neighbors.
- [x] Clarify rankings without a specified metric. Decline requests for unavailable visitor or form metrics and block explicit administrative actions before inference.
- [x] Verify the frozen follow-up candidate `9310fad` on Windows. The standard run passed 470 tests and the six opt-in Chromium tests passed separately. The public, v2, v3 and v4 Qwen suites scored 16/16, 42/42, 44/44 and 30/30, with no loss of previously exact cases.
- [x] Replay all 500 private-site cases with the archived local Qwen profile. The corrected report records 500/500 overall, 50/50 controls and all 31 previous failures resolved. No analytical regression, scope incident or source mutation was observed. The original grader reported 499/500 because it treated a crawl timestamp as part of a redirect count. Both scores, the sealed journals and the unchanged oracle are preserved in the local evaluation.
- [ ] Review the evidence before any separate decision to enable compositional chat in production.

## Structured planning experiment

- [x] Compare the compatibility and experimental routes with the same local Qwen profile and synthetic fixture. Exact outcomes increased from 11/15 to 14/15. All four controls passed in both routes. The historical synthetic benchmarks scored 132/132, and 486 local tests passed.
- [x] Evaluate candidate `7e827b2` once on a frozen independent corpus. It scored 168/200 overall and 48/48 on scope and ambiguity controls, with zero observed leaks, external attribution or source mutation. The historical replays scored 500/500 and 189/200 with the corrected evaluator.
- [ ] Resolve the acceptance blockers before integrating the experimental route. Independent accuracy was 84%, below the 95% threshold, and ten historical rankings regressed after an exclusion changed polarity. Explicit ownership of filters and thresholds remains necessary when composing query and page constraints.
- [ ] Run the paired synthetic comparison with GPT-6 Luna after explicit cost authorization. Preserve the compatibility route and keep compositional chat disabled by default.
