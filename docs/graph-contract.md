# Initial graph contract (draft schema v1)

The first increment is a pure Python transformation of page observations and hyperlink pairs into a JSON snapshot. It performs no network I/O. The separate snapshot module validates imported structural v1 JSON offline.

- URL identity lowercases scheme and host, omits default ports and fragments, and preserves case, trailing slashes and query distinctions. An empty path becomes /. Only absolute ASCII HTTP(S) URLs on default ports are accepted; Unicode hosts must be represented in ASCII and non-ASCII paths encoded before input. IPv6 literals and non-default ports are not supported in this increment.
- Node IDs are SHA-256 hashes of the normalized URL. Node URLs are unique. A node can be observed or merely discovered. Unknown HTTP status, title, error and unreachable depth are null.
- Edges describe observed hyperlinks only. Each source must be an observed page and each endpoint must belong to an explicitly authorized hostname (the seed hostname by default). Parallel links are represented by a count. No hierarchy is inferred.
- Depth is the shortest directed hyperlink distance from the seed URL, including discovered endpoints. It is not the number of path segments.
- The snapshot includes schema_version, site, crawl_id, created_at (UTC), coverage counts, nodes and edges. Discovered counts include observed URLs and the seed; observed counts include errors. These counts do not estimate the fraction of the actual website covered.
- Export builds the snapshot before writing a temporary file in the destination directory and replacing the previous output. The destination directory must already exist and be private.

The schema is not yet a stable public release. The internal [crawl frontier](crawl.md) adds an optional crawl section and explicitly discovered URLs without creating fake hyperlink edges. Observed page redirect provenance, including partial chains on failed acquisitions, is separate from hyperlink edges. Node discovery_sources records seed, sitemap, hyperlink, redirect and collected origins. Collected roots from supplemental URL sources never create synthetic hyperlinks; companion reconciliation records the exact source and raw identity. The allowed_hosts field records exact graph scope; sitemap acquisition provenance is retained in the crawl section. Future work includes additional metadata, hierarchy, final schema stabilization.

## HTML extraction

The native parser consumes already obtained HTML text and extracts title, meta description, H1 headings, language, canonical declaration, robots meta directives and authorized-host anchor targets. It resolves relative references using the document base, preserves link multiplicity, discards non-HTTP(S) URLs, and ignores template, script and style contents. Fragment-only and empty hrefs are excluded. External canonical declarations remain metadata, not graph edges or merge instructions.

This is static HTML extraction, not a browser DOM or complete HTML5 parser. It does not execute JavaScript, download resources, infer indexability, process response headers or fetch canonical targets. Malformed HTML, internationalized URLs and unusual browser URL parsing are not fully supported.

## Network boundary

URL identity and hostname scope are not SSRF protection. Before implementing requests, enforce authorized hosts and schemes, DNS/address and effective destination validation (IPv4/IPv6), redirect revalidation, DNS rebinding protection, TLS verification, robots.txt, time and size limits and a bounded request budget. Test these without public network access. No real website data belongs in this repository.

## Offline import

`python -m marketing_web_analytics validate-graph path/to/graph.json` validates the structural v1 contract without network access. The importer caps file size at 512 MiB, nodes at 1,000,000 and edges at 2,000,000, rejects duplicate JSON members, checks normalized URL hashes, explicit host scope, observation metadata, edge references and multiplicity, BFS depths and coverage counts. Older v1 graphs without allowed_hosts use the seed host. Optional crawl diagnostics are opaque and are not independently validated; no import implies network authorization. Larger exports may exceed the current offline import caps. The contract is still a draft.
