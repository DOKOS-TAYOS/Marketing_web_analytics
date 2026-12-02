# Offline structural viewer (initial increment)

Generate the self-contained HTML from a validated v1 graph:

    python -m marketing_web_analytics render-graph graph.json --output viewer.html

Open viewer.html directly in Chromium (file://). No web server, external JavaScript, external fonts, CDN, storage or outbound fetch is required. The file embeds the structural graph; keep it private if it contains corporate data. The generator escapes script delimiters in JSON, uses a restrictive CSP with hashes for the local static script/style, and renders website text using DOM textContent. URLs are displayed as text, not opened or fetched.

The initial UI supports English/Spanish, URL/title search, observed/unobserved/error and depth filters, paginated nodes (100 per page), selected-page metadata and a directed local hyperlink neighborhood. It draws up to 12 neighbors per direction and lists up to 100 per direction, showing the total. Selection never invents hierarchy or treats redirects as hyperlinks. Global coverage refers only to the snapshot. A null depth means unreachable via observed hyperlinks from the seed.

The import limits are documented in graph-contract.md. Optional crawl diagnostics are not fully validated; the viewer displays only a textual stop reason from that section. The first implementation deliberately avoids a third-party graph layout dependency; global graph layout, large-data performance benchmarks, keyboard/accessibility review and full Chromium interaction tests remain pending. Python regression tests verify structural validation, escaping, CSP hashes and atomic export. An opt-in real Chromium smoke test checks local file rendering of rows, details and SVG arrows in Linux CI; it does not exercise all UI interactions.

The overview shows the global depth distribution (0–20, 21+ and unreachable), with filter buttons. It does not invent a tree. Optional query-visible page metrics can be embedded from a local application-produced SQLite database using `--analytics-db data.sqlite --property sc-domain:example.com --start 2026-11-01 --end 2026-11-07`. Exact raw page URL matches only; missing metrics remain unknown, and unmatched URLs are counted with a bounded 100-row sample. Dates are chosen at export, not dynamically in the browser. The report labels the selected property and collected/capped days. See [Search Console data foundation](search-console.md).
