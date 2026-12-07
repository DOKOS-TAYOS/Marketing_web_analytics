# Delivery plan

Baseline: main at 1bea41f; PRs 1–11 merged and push CI passed. This plan complements roadmap.md; that checklist is the authoritative evidence of completed gates. Update both when scope or sequencing changes. Independent offline work remains separate from authorized live acquisition. Earlier acceptance gates are historical; see the internal operational acquisition section for the current scope. Never equate implementation with validated release readiness.

| Block | Deliverables | Acceptance / dependencies |
| --- | --- | --- |
| 15 | Crawl budget and provenance; additional-origin sitemap discovery | Shared request, time, discovery and sitemap limits across origins; partial outcomes; synthetic cancellation and cycle tests; no unauthorized bootstrap. |
| 16 | Security consolidation and live CLI | Review DNS/TLS/redirect/robots, bounded processing and slow peers; measure startup cost, check Windows/Linux, and execute an explicitly authorized controlled smoke. Enable live CLI only after these gates. |
| 17 | Structural viewer overview | Bounded global depth summary, real directed neighborhood, coverage and selection; no inferred hyperlink hierarchy. |
| 18 | Browser interaction and accessibility | Test search, selection, filters, language, pagination, keyboard and malicious payloads in real Chromium via file://; measure large inputs and document limits. |
| 19 | Search Console collection and SQLite | Read-only OAuth, final daily web page/query rows, bounded pagination and explicit coverage, atomic per-day replacement, synthetic API and database tests; real OAuth/authorized property test before release. |
| 20 | Analytics association and viewer | Separate property and page/query aggregation, exact conservative joins, weighted metrics, unmatched URLs, date filters, missing versus zero, offline browser tests. |
| 21 | Explainable SEO opportunities | Transparent thresholds and evidence, no causal claims; tests for missing data, partial coverage and false positives. |
| 22 | Optional CrawlSEO adapter | Identify actual upstream and verify API/version/license; map supported fields and provenance; native mode independent of external tooling. |
| 23 | Scheduling and packaging | Weekly local refresh with bounded retention, safe failure/recovery, credential isolation and platform installation tests. |
| 24 | Release consolidation | Third-party license and dependency review, security and performance evidence, Windows/Linux x64 and explicit ARM64 evaluation, documented supported scope. |

## Execution principles

- Use standard library and small explicit contracts where they meet requirements; add dependencies only for measured or functional need.
- Use small logical commits, review complete diffs, run CI on exact heads, merge only validated PRs, and verify main afterwards. Update roadmap with actual results and blockers.
- Keep user data, URLs containing sensitive parameters, tokens and credentials out of Git and logs; no real website or property access without authorization.
- No production claim for the crawler until remaining security gates pass. Offline structural and analytics fixtures are independent of live acquisition.
- Search Console final data is not a census: retain per-day collection status, do not impute zeros for absent rows, never combine incompatible aggregates. Distinguish query-visible metrics from total property traffic.
- Do not infer completion percentages from line counts. A block can be implemented and still await validation.

## Reprioritization after PR #15

The foundations are substantial, but repeated crawler hardening without a user-visible end-to-end milestone risks overengineering. README status has drifted. Do not equate PR or test counts with product readiness. Prioritize a small usable vertical slice over expanding isolated infrastructure.

| Priority | Deliverable | Exit evidence |
| --- | --- | --- |
| P0 offline MVP | One-command fictional example: HTML metadata → graph → SQLite → interactive standalone report; global directed overview and review signals | New user can generate and open the demo without credentials, network or extra runtime dependencies. CI tests the workflow. |
| P1 controlled acquisition pilot | Existing crawler, measured request/processing behavior, minimal documented operational scope | Authorized small site, recorded limits, observed results, fail-closed behavior and no unsafe requests. Close concrete defects, not theoretical completeness. |
| P1 real Search Console | Install optional libraries, complete explicit read-only consent, retrieve historical data for authorized property | Actual API response and database/viewer verification. No tokens in logs or Git. |
| P2 usable installation | Reproducible source or package install on Windows/Linux, local refresh procedure and measured performance | Verified user workflow and recovery; no extra orchestration unless necessary. |
| P3 optional features | CrawlSEO adapter, unattended scheduling, larger graph layout, advanced heuristics | Verify upstream and license, demonstrate need and validate contracts. Do not block native pilot on optional features. |
| Release | Verify distribution-specific third-party compliance, document supported platforms and limits, audit real pilot | No production claim until evidence exists. |

## Stop conditions and decisions

Preserve DNS pinning, verified TLS, explicit scope, robots enforcement, request and byte limits, cancellation and safe offline rendering. Do not add a new generalized abstraction or security mechanism without a concrete failure, a documented threat, or a measured operational requirement. Conservative unsupported cases may be documented instead of implementing every protocol variant. Do not enable the general live crawler by removing its release gate without an authorized controlled pilot. A separate restricted experimental pilot is the means to obtain that evidence; it must retain all safety controls and require explicit operator authorization. OAuth and pilot require explicit access; no invented external results. Global graph sampling is an initial implementation, not a replacement for full graph exploration at scale. Keep the roadmap as acceptance checklist, and this plan as delivery order.

PRs #16–23 integrated and post-merge CI passed: demo, installation, restricted pilot, comparative analysis, incremental Search Console, pinned CrawlSEO offline adapter, historical/portable reports and coherent report bundles. The representative scale regression passed. The Spanish beginner guide and maintenance documentation now explain installation, Google setup, private inputs, native acquisition, report generation and recovery. No application behavior changes in this documentation increment. Next acceptance work: validate real authorized acquisition and measured operator workflows; add unattended scheduling/retention only with a secure credential policy. No production claim.

## Operator feedback: native pilot

The operator installed the native package, completed a crawl (17 requests, 15 acquisitions, 50.7 seconds) and reported that the viewer was inconvenient and required excessive navigation. Prioritize a compact workspace and live crawl counters before continuing Google onboarding. This increment adds periodic aggregate reporting and restructures existing viewer features into an aligned workspace; request safety and pacing remain unchanged. Validate the new experience with the operator's existing snapshot, without requiring another crawl. Investigate actual throughput after the next measured run; do not infer server or worker overhead from the aggregate time alone.

PR #25 integrated and main CI passed. Follow-up: measure actual pacing and HTTP attempt wall time separately, including failures, with remaining acquisition and export/finalization time reported explicitly. Keep graph selection synchronized across its independent pagination boundary. No change to network concurrency, delay, scope or limits; use operator evidence to decide whether throughput work is justified.

## Reusable viewer correction

Operator feedback: compact workspace improved usability but appearance remains inadequate. Replace the circular sample with a graph-first force-directed map, local hover and neighborhood emphasis, and separate the application from its data. A standalone HTML with embedded SQLite WASM is built once in CI; local JSON/SQLite are selected in the browser. Add --data-only acquisition and in-place TTY progress. Keep existing exports for compatibility; verify real browser file loading, repeated replacements and screenshots before acceptance. Prioritize user visual feedback before further expansion. The operator reported 25 seconds on a subsequent crawl; no comparable timing breakdown supplied.

## Analyst workspace increment

Operator requests ranking by pages and queries, connectivity, shortest paths, historical charts and reports. Expand the portable viewer with separate analyst views, full-graph BFS, daily visible-result metrics, structural review signals and filtered exports. Keep the existing data contracts and local-only runtime. Distinguish organic clicks from visits and page-query impressions from unique search volume. Real Google acquisition validation remains pending.

## Internal operational acquisition

Following operator-reported functional acceptance on 2026-12-03, enable a separately bounded routine HTTPS profile with explicit authorization of every configured host, retaining all network safeguards and partial coverage semantics. Synthetic regressions exercise the actual CLI beyond the pilot page cap; real expanded-run security and resource behavior remain to be measured. This is internal operator-run use, not public distribution or a claim that all release gates are complete. Keep the smaller pilot for unfamiliar sites.


## Optional web platform (PR #36)

The implementation is complete for the initial internal preview: registered
datasets, shared viewer, structured chat, explicit independent providers,
commercial analysis, manual review, budgets, persistent jobs and private
deployment. The original acquisition and standalone HTML are unchanged.
Synthetic validation and the remaining real-environment gates are recorded
in [platform acceptance](aceptacion-plataforma.md). Integrating the code
does not approve a corporate deployment or public distribution.
