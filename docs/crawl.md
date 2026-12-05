# Internal crawl frontier

The internal crawl_pages function accepts an already established SiteSession and discovers advertised sitemaps before processing a deterministic breadth-first frontier. The original seed and retained sitemap discoveries start at exploration depth zero; this is not hyperlink depth. The graph computes shortest directed hyperlink distance from the original seed only.

The page budget counts logical page acquisition attempts, including failed acquisitions; redirect hops consume the shared HTTP request budget and may produce extra observed nodes. The discovery and link budgets cap retained frontier URLs and hyperlink occurrences; redirects can add observed nodes outside the frontier cap. Robots-denied and depth-limited linked URLs can remain unobserved. The pending_urls counter counts retained unobserved discoveries, not only queued URLs. A frontier-exhausted result is not proof of full website coverage. Omission counters count events, not estimated unique pages. Sitemap entries are not fabricated edges. Successful redirect chains and observed redirect hops on failed acquisitions are retained separately from hyperlinks. An unsupported target reference is null; valid out-of-scope targets may appear in provenance only, never as fetched nodes. Malformed or missing Location headers rejected inside the HTTP worker are still reported as acquisition errors without an observed hop. Failure after a redirect does not fabricate a final HTTP status. Repeated final pages do not add duplicate extracted links.

HTML uses a small allowlist of text encodings with strict decoding; missing charset defaults to UTF-8. Browser encoding detection, response-header SEO metadata and JavaScript rendering are not implemented. The graph draft v1 has an additive crawl section describing acquisition records, sitemap coverage and stop reason. Nodes carry discovery_sources (seed, sitemap, hyperlink, redirect); coverage distinguishes blocked and depth-limited retained URLs, actual HTTP observations and failed acquisitions. CrawlResult.export writes the complete graph atomically using the existing snapshot writer. It remains a draft contract, not a released schema.

Synthetic integration tests exercise the real site policy, transport dispatch, frontier and atomic export with fixture responses. The offline configuration check performs no network access; the separate bounded operational `crawl` command requires explicit authorization and HTTPS. SiteSession accepts a shared threading.Event for cancellation, including active HTTP worker termination. HTML chunks, link processing and XML entries check cancellation and the elapsed-time budget. Cancellation after bootstrap preserves partial observations and stop_reason. XML tree construction, individual parser operations and snapshot export are not hard time-bounded. Hard crawl-level CPU/time limits, full robots protocol compatibility review, scope edge cases and controlled live integration tests remain required.

Sitemap discovery is cumulative across newly acquired origin policies. Late sitemap roots can promote an unobserved depth-limited URL into the frontier; they do not replay already observed pages. The exploration order is deterministic for the observed responses, but is not a global shortest-path traversal over future sitemap roots. Graph hyperlink depth remains independently computed from the seed.

The operational CLI preserves validated TOML acquisition budgets rather than clamping them to a second, smaller profile. The restricted pilot remains unchanged. Terminal SIGINT first sets the existing cancellation event, allowing the acquisition to return a partial snapshot after robots bootstrap; a second SIGINT forces interruption. The current published graph is not replaced on cancellation. See the [workspace recovery procedure](workspace.md#recuperar-un-rastreo-incompleto).

## Reusing collected URLs automatically

A workspace crawl reads the existing SQLite history for its own configured Search
Console property, in read-only mode. There is no additional OAuth or Google API
request and no new configuration option. A missing database or an empty property
leaves the normal crawl unchanged; an unreadable or oversized source is logged
as unavailable rather than interrupting the ordinary crawl. `acquire-all` retains
its crawl-before-collection order: it uses the history already stored at the start
of the crawl, not data collected afterwards in that same command. Standalone
crawler configurations without a workspace database remain unchanged.

The ordinary seed, sitemap and hyperlink frontier has priority. Once exhausted,
normalized candidate URLs without a page observation are admitted as extra roots,
including previously depth-limited discoveries. All acquisition, scope, robots,
pacing, redirect, cancellation, depth and resource budgets remain shared. A
primary crawl stopped by a budget or error does not start another session. Links
discovered from supplemental roots are real extracted hyperlinks; no edge is
created by URL membership in Search Console. Node hyperlink depth is still
computed from the original seed. Collected roots carry the additive
`collected` discovery source in the expanded snapshot.

For each run with stored candidates, the output directory contains:

- `navigation-<timestamp>-<id>.json`: the ordinary graph before extra roots.
- `crawl-<timestamp>-<id>.json`: the expanded native graph, including observed
  failures and redirects and retained unobserved discoveries as in the usual
  graph contract. It references the two companion files in crawl.supplemental.
- `reconciliation-<timestamp>-<id>.json`: per-source, raw and normalized URL
  identities, historical visible click/impression totals and last activity dates,
  current observation state, HTTP status, media type, HTML extraction result,
  redirect and canonical information, reachability, observed
  incoming link-source count and original/expanded graph membership.

The existing current graph publication policy and recovery filename convention
are unchanged. A partial expanded run never replaces an existing compatible
complete graph; its dated snapshots and reconciliation remain available.
A 200 response does not prove indexability or rule out a soft 404; an unattempted
or policy-blocked URL is not evidence that the page no longer exists. No observed
incoming links is not proof of an orphan when coverage is incomplete. Retained
recovery observations are explicitly distinguished from new HTTP observations.
The historical data is query-visible Search Console data, not property totals.
Raw analytics identities are not silently merged; normalization only controls
frontier admission.

Additional local providers can supply the same typed UrlCandidate records with a
source identifier. Only the Search Console SQLite adapter is currently enabled.
