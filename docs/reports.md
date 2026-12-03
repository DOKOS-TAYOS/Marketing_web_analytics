# Historical and portable reports

These commands are offline, require no credentials and operate on validated graph v1 snapshots and optionally an application-produced analytics database. Keep outputs private. They do not trigger crawling or Search Console collection.

## Snapshot comparison

```sh
marketing-web-analytics compare-graphs data/crawl-before.json data/crawl-after.json --output data/comparison-week.json
```

Supply the baseline first and comparison second; the operator determines chronology (snapshot creation time may be import/export time, not acquisition time). Distinct crawl IDs, the same seed URL, exact host set, declared source identity and recorded route scope are required. CrawlSEO snapshots must have the same upstream commit and site ID. Missing route provenance on both sides is explicitly marked unknown; different recorded request limits are reported, not equated. There is no cross-crawler identity reconciliation.

The JSON report has version 1 and includes both snapshot contexts, counts of unchanged and changed nodes/edges, changed observation/status/depth states and metadata differences between two observed pages, and real edge multiplicities. An absent node/edge is null in that snapshot, not a deletion from the site. Even two exhausted frontiers need not imply equivalent site coverage. Changes in BFS depth may reflect incomplete discovery. The comparison never reports missing observations as confirmed redirects, removals or ranking losses.

## Page export

```sh
marketing-web-analytics export-pages graph.json --output data/pages-structure.csv
marketing-web-analytics export-pages graph.json --format json --output data/pages-analytics.json --analytics-db analytics.sqlite --property sc-domain:example.com --start 2026-11-01 --end 2026-11-07
```

The optional four analytics arguments must be provided together. Exact page URL identity is used, including unmatched analytics-only rows. All graph nodes and all returned aggregated page rows are exported, not just viewer samples. No individual query strings are included. Structural fields include status, observation flag, hyperlink depth, metadata, distinct incoming/outgoing edge counts and review-signal categories. Analytics fields include clicks, impressions, CTR as a ratio, impression-weighted position and explicit row status. Missing metrics are null in JSON or empty in CSV; returned zeros remain zero. Analytics-only rows have unknown structural counts. The JSON retains daily visible-result coverage; CSV repeats property, interval, aggregation and collection/cap counts for each row. Neither represents total property traffic.

CSV uses UTF-8, quoted fields and an apostrophe prefix on potentially formula-like text. Import untrusted columns as text in spreadsheet software; use JSON for exact raw text identity without the spreadsheet-specific prefix. Both formats are private local outputs. Reports are written atomically with a 64 MiB output ceiling; oversized reports fail without replacing existing output. No automatic external database import is implied.
