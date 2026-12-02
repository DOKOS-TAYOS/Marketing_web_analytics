# Initial graph contract (draft schema v1)

The first increment is a pure Python transformation of page observations and hyperlink pairs into a JSON snapshot. It performs no network I/O. It is not a complete crawler or a validator for imported JSON.

- URL identity lowercases scheme and host, omits default ports and fragments, and preserves case, trailing slashes and query distinctions. An empty path becomes /. Only absolute ASCII HTTP(S) URLs on default ports are accepted; Unicode hosts must be represented in ASCII and non-ASCII paths encoded before input. IPv6 literals and non-default ports are not supported in this increment.
- Node IDs are SHA-256 hashes of the normalized URL. Node URLs are unique. A node can be observed or merely discovered. Unknown HTTP status, title, error and unreachable depth are null.
- Edges describe observed hyperlinks only. Each source must be an observed page and each endpoint must belong to the same hostname as the seed. Parallel links are represented by a count. No hierarchy is inferred.
- Depth is the shortest directed hyperlink distance from the seed URL, including discovered endpoints. It is not the number of path segments.
- The snapshot includes schema_version, site, crawl_id, created_at (UTC), coverage counts, nodes and edges. Discovered counts include observed URLs and the seed; observed counts include errors. These counts do not estimate the fraction of the actual website covered.
- Export builds the snapshot before writing a temporary file in the destination directory and replacing the previous output. The destination directory must already exist and be private.

The schema is not yet a stable public release. Future work includes explicit crawl run state and scope, redirects, canonical URLs, discovery sources, additional metadata, hierarchy, limits and standalone import validation.

## Network boundary

URL identity and hostname scope are not SSRF protection. Before implementing requests, enforce authorized hosts and schemes, DNS/address and effective destination validation (IPv4/IPv6), redirect revalidation, DNS rebinding protection, TLS verification, robots.txt, time and size limits and a bounded request budget. Test these without public network access. No real website data belongs in this repository.
