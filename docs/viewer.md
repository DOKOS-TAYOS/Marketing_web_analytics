# Offline structural and analytics viewer

Generate the self-contained HTML from a validated v1 graph:

    python -m marketing_web_analytics render-graph graph.json --output viewer.html

Open viewer.html directly in Chromium (file://). No web server, external JavaScript, external fonts, CDN, storage or outbound fetch is required. The file embeds the structural graph; keep it private if it contains corporate data. The generator escapes script delimiters in JSON, uses a restrictive CSP with hashes for the local static script/style, and renders website text using DOM textContent. URLs are displayed as text, not opened or fetched.

The initial UI supports English/Spanish, URL/title search, observed/unobserved/error and depth filters, paginated nodes (100 per page), selected-page metadata and a directed local hyperlink neighborhood. It draws up to 12 neighbors per direction and lists up to 100 per direction, showing the total. Selection never invents hierarchy or treats redirects as hyperlinks. Global coverage refers only to the snapshot. A null depth means unreachable via observed hyperlinks from the seed.

The import limits are documented in graph-contract.md. Optional crawl diagnostics are not fully validated; the viewer displays only a textual stop reason from that section. The first implementation deliberately avoids a third-party graph layout dependency; paginated global graph exploration, keyboard activation and a representative scale benchmark are now implemented. Simultaneous large-graph layout, broader accessibility review and larger-data benchmarks remain pending. Python regression tests verify structural validation, escaping, CSP hashes and atomic export. An opt-in real Chromium smoke test checks local file rendering of rows, details and SVG arrows in Linux CI; a second real Chromium test exercises pagination, search, selected-button focus, filters, language, date changes, weighted metrics and malicious-title inertness. It does not substitute for manual assistive-technology testing.

The overview shows the global depth distribution (0–20, 21+ and unreachable), with filter buttons. It does not invent a tree. Optional query-visible page metrics can be embedded from a local application-produced SQLite database using `--analytics-db data.sqlite --property sc-domain:example.com --start 2026-11-01 --end 2026-11-07`. Exact raw page URL matches only; missing metrics remain unknown, and unmatched URLs are counted with a bounded 100-row sample. Dates are chosen at export, not dynamically in the browser. The report labels the selected property and collected/capped days. See [Search Console data foundation](search-console.md).

Add `--interactive-analytics` to include query-level observations for the selected export interval. The local date controls recompute weighted metrics and coverage, and the selected node shows returned daily observations and the first 100 queries ranked by clicks/impressions. Missing days/pages remain absent rather than zero. This explicit opt-in embeds potentially sensitive queries; keep the resulting HTML private. The export refuses more than 100,000 detail rows or 32 MiB of escaped serialized detail rather than silently truncating data. Summary-only export remains the default. The exported range is the hard boundary for date selection.

## Global overview and review opportunities

The overview uses a deterministic circular sample of up to 60 nodes ordered by shortest observed hyperlink depth and URL, with at most 120 real directed edges. It reports displayed and total counts; all nodes remain accessible via the page list. This is not a full large-graph layout. The selected node is highlighted; circles with no fill are unobserved.

Review signals are linked HTTP errors (at least one other observed source links to a 4xx/5xx URL), successful pages not reachable by observed seed hyperlinks, successful pages at hyperlink depth ≥4, and a CTR review candidate (at least 100 visible impressions, CTR ≤2%, mean position 4–20). The last rule requires all requested days to have exhausted visible API results, not full search coverage. These thresholds are illustrative triage rules, not benchmarks or causal explanations; missing rows and capped days cannot trigger CTR review. The analytics signals are fixed to the exported interval, explicitly separate from interactive date filters. Up to 1,000 signals are embedded, 100 displayed per filter, with counts. No external graph dependency is required.

## Filtered graph exploration and comparative analytics

The global diagram now traverses every filtered node in pages of 60, in snapshot order. Search, state and depth filters also apply to the graph. Each page shows up to 120 actual directed edges whose endpoints are both displayed, with explicit counts. Cross-page edges remain available through selected-node neighborhoods. Node sizes can represent incoming distinct-source links, clicks or impressions; absent analytics are hollow/dashed rather than silently zero. Sizes are scaled within the displayed page. This is not a full simultaneous force layout.

With opt-in detailed analytics, the selected page compares the active interval to the immediately preceding equal-length interval, provided both lie within the export and all days have exhausted visible API results. Both periods must contain rows for that page; absent rows are unknown. CTR changes are percentage points and position changes are absolute; negative position change means improvement in mean position, not a causal ranking conclusion.

Shared-query inspection ranks exact query strings by summed visible page impressions, includes unmatched URLs and lists per-page metrics. Only positive-impression observations contribute; it shows up to 100 query groups and 50 URLs per group, with explicit counts and search over all groups. Multiple pages for a query are evidence for inspection, not proof of harmful cannibalization. Partial date coverage is labeled. No new sensitive query data is embedded beyond the existing explicit detailed-export opt-in.

## Representative scale regression

Linux Chromium CI includes a deterministic synthetic fixture of 2,000 observed nodes, 10,000 directed edges and 14,000 page/query/day observations over seven dates. It records graph construction, SQLite storage/read, HTML generation, HTML bytes and headless browser elapsed time, checks bounded DOM pagination and searches the final URL. Timings are runner-specific observations, not a production SLO. Larger datasets, constrained machines and assistive technologies still need evaluation.
