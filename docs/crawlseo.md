# Optional CrawlSEO structural import (experimental)

Verified upstream reference: [CrawlSEO v0.3.6, commit 25e3c312e122a4b42acf23b58c4de795b2cdf6a8](https://github.com/crawlseo/crawlseo/tree/25e3c312e122a4b42acf23b58c4de795b2cdf6a8). The upstream [license](https://github.com/crawlseo/crawlseo/blob/25e3c312e122a4b42acf23b58c4de795b2cdf6a8/LICENSE) is MIT. This integration is original adapter code, not a fork or bundled upstream implementation. No version other than this pinned reference is asserted compatible.

## Why an offline database export

The [read-only API router](https://github.com/crawlseo/crawlseo/blob/25e3c312e122a4b42acf23b58c4de795b2cdf6a8/lib/api-v1/router.ts) exposes crawl summaries and issues, not all stored AuditPage and AuditLink rows. Its pages endpoint is Search Console data, not a crawl graph. The [Prisma schema](https://github.com/crawlseo/crawlseo/blob/25e3c312e122a4b42acf23b58c4de795b2cdf6a8/prisma/schema.prisma) provides the required columns. The [crawler engine](https://github.com/crawlseo/crawlseo/blob/25e3c312e122a4b42acf23b58c4de795b2cdf6a8/lib/crawler/engine.ts) caps persisted link records at 10,000, removes nonroot trailing slashes, and treats www and non-www as the same host. We preserve stored identities instead of claiming native URL-equivalence or full-site coverage.

The optional SQL export selects one completed crawl and matching site, inside a repeatable-read read-only transaction with statement/lock limits. It selects only structural columns; no accounts, sessions, tokens, access keys or analytics. Use a database operator-approved role with SELECT on only the required columns of Site, Crawl, AuditPage and AuditLink, further restricted to the authorized site's rows (e.g. isolated database or DBA-managed row access). The site and crawl IDs filter a query, not an authorization mechanism. Never use administrator credentials for routine export. Use the existing authorized instance connection configuration; do not expose the database port to the network. The script's version marker is an operator assertion, not remote version detection.

From a checkout, with PostgreSQL's psql and an existing approved connection:

```sh
psql -X -qAt -v ON_ERROR_STOP=1 -v site_id=AUTHORIZED_SITE_ID -v crawl_id=COMPLETED_CRAWL_ID -f integrations/crawlseo/export-v0.3.6.sql > crawlseo-export.json
python -m marketing_web_analytics import-crawlseo crawlseo-export.json --output graph.json
python -m marketing_web_analytics render-graph graph.json --output viewer.html
```

Choose private output paths outside Git. Check psql's exit status and require a nonempty export; an absent or incomplete crawl yields no valid bundle. The query refuses more than 10,000 pages or links, mismatched completed-page counts, or more than 15,000,000 bytes of selected row JSON. The importer independently enforces 16 MiB, strict version/shape, crawl ID consistency, normalized URL identities and scope. Explicitly add --allow-www-alias only if that exact alias belongs in the analysis. Out-of-scope observations reject the import; external, out-of-scope and unmatched-source links are counted and omitted. Relative or malformed canonicals are omitted with a count. Raw redirect targets are provenance only, never fake hyperlink edges or inferred chains. The shared graph distinguishes observations and discovered link targets, retains multiplicity, and recomputes shortest hyperlink depth. It records upstream finish time, source, caps and omissions in crawl metadata. No import authorizes a live request.

## Analytics and remaining validation

The verified upstream Google client aggregates page/query/date/device/country data by query/date; its Keyword uniqueness is site/query/date, while Page is site/url/date. Neither can recover our daily page/query observations. Use native read-only Search Console acquisition independently for both structural modes. Do not mix the incompatible aggregates.

No CrawlSEO runtime, Docker, PostgreSQL driver or service is required by the Python package. This is a deliberately bounded offline bridge. Actual deployment, row permissions, export from a real instance, input variants and observed coverage still require an authorized pilot. A completed upstream crawl is not proof of a complete site. The 10,000-link marker indicates possible upstream truncation, not a precise number of missing links.
