-- Run with psql -X -qAt -v ON_ERROR_STOP=1 -v site_id=... -v crawl_id=...
-- Use an explicitly authorized read-only role with only the required column grants.
-- No data from accounts, sessions, tokens, metrics, or other crawls is exported.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '15s';
SET LOCAL lock_timeout = '3s';
SET LOCAL timezone = 'UTC';
SET LOCAL search_path = pg_catalog, public;

WITH chosen AS MATERIALIZED (
    SELECT s.id AS site_id, s.domain, c.id, c.status, c."finishedAt",
           c."pagesFound", c."maxPages"
    FROM public."Crawl" c JOIN public."Site" s ON c."siteId" = s.id
    WHERE s.id = :'site_id' AND c.id = :'crawl_id'
      AND c.status = 'COMPLETED' AND c."finishedAt" IS NOT NULL
),
page_rows AS MATERIALIZED (
    SELECT p."crawlId", p.url, p."statusCode", p."redirectUrl", p.title,
           p.description, p.canonical, p."robotsMeta", p.h1s
    FROM public."AuditPage" p JOIN chosen c ON p."crawlId" = c.id
    ORDER BY p.id LIMIT 10001
),
link_rows AS MATERIALIZED (
    SELECT l."crawlId", l."sourceUrl", l."targetUrl", l."isInternal"
    FROM public."AuditLink" l JOIN chosen c ON l."crawlId" = c.id
    ORDER BY l.id LIMIT 10001
),
page_stats AS (
    SELECT count(*) AS n, coalesce(sum(octet_length(to_jsonb(p)::text)), 0) AS bytes
    FROM page_rows p
),
link_stats AS (
    SELECT count(*) AS n, coalesce(sum(octet_length(to_jsonb(l)::text)), 0) AS bytes
    FROM link_rows l
)
SELECT CASE WHEN ps.n = c."pagesFound" AND ps.n <= 10000
                 AND ls.n <= 10000 AND ps.bytes + ls.bytes <= 15000000
            THEN jsonb_build_object(
                'contract_version', 1,
                'upstream_version', '0.3.6',
                'upstream_commit', '25e3c312e122a4b42acf23b58c4de795b2cdf6a8',
                'site_id', c.site_id, 'domain', c.domain,
                'crawl', jsonb_build_object('id', c.id, 'status', c.status,
                    'finished_at', to_char(c."finishedAt", 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
                    'pages_found', c."pagesFound", 'max_pages', c."maxPages"),
                'pages', coalesce((SELECT jsonb_agg(to_jsonb(p) ORDER BY p.url)
                                   FROM page_rows p), '[]'::jsonb),
                'links', coalesce((SELECT jsonb_agg(to_jsonb(l) ORDER BY l."sourceUrl", l."targetUrl")
                                   FROM link_rows l), '[]'::jsonb))
            ELSE jsonb_build_object('error', 'export_limit_or_page_count_mismatch')
       END
FROM chosen c CROSS JOIN page_stats ps CROSS JOIN link_stats ls;

COMMIT;
