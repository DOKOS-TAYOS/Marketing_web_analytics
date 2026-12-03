-- Minimal synthetic projection of the pinned upstream schema. No user data.
CREATE TABLE public."Site" (id text PRIMARY KEY, domain text NOT NULL);
CREATE TABLE public."Crawl" (
    id text PRIMARY KEY, "siteId" text NOT NULL, status text NOT NULL,
    "finishedAt" timestamp(3), "pagesFound" integer NOT NULL, "maxPages" integer NOT NULL
);
CREATE TABLE public."AuditPage" (
    id text PRIMARY KEY, "crawlId" text NOT NULL, url text NOT NULL, "statusCode" integer NOT NULL,
    "redirectUrl" text, title text, description text, canonical text, "robotsMeta" text, h1s jsonb
);
CREATE TABLE public."AuditLink" (
    id text PRIMARY KEY, "crawlId" text NOT NULL, "sourceUrl" text NOT NULL,
    "targetUrl" text NOT NULL, "isInternal" boolean NOT NULL
);
INSERT INTO public."Site" VALUES ('site-a','example.com'), ('site-b','other.example');
INSERT INTO public."Crawl" VALUES
    ('crawl-a','site-a','COMPLETED','2026-11-02 12:00:00',2,20),
    ('crawl-b','site-b','COMPLETED','2026-11-02 12:00:00',1,20),
    ('running','site-a','RUNNING',NULL,0,20),
    ('bad-count','site-a','COMPLETED','2026-11-02 12:00:00',1,20);
INSERT INTO public."AuditPage" VALUES
    ('p1','crawl-a','https://example.com/',200,NULL,'Fixture home',NULL,NULL,NULL,'["Home"]'),
    ('p2','crawl-a','https://example.com/child',404,NULL,NULL,NULL,NULL,NULL,'[]'),
    ('p3','crawl-b','https://other.example/',200,NULL,'Other site',NULL,NULL,NULL,'[]');
INSERT INTO public."AuditLink" VALUES
    ('l1','crawl-a','https://example.com/','https://example.com/child',true),
    ('l2','crawl-a','https://example.com/','https://example.com/child',true),
    ('l3','crawl-a','https://example.com/','https://external.example/',false),
    ('l4','crawl-b','https://other.example/','https://other.example/child',true);
CREATE ROLE mwa_fixture_reader NOLOGIN;
GRANT USAGE ON SCHEMA public TO mwa_fixture_reader;
GRANT SELECT (id, domain) ON public."Site" TO mwa_fixture_reader;
GRANT SELECT (id, "siteId", status, "finishedAt", "pagesFound", "maxPages")
    ON public."Crawl" TO mwa_fixture_reader;
GRANT SELECT (id, "crawlId", url, "statusCode", "redirectUrl", title, description,
              canonical, "robotsMeta", h1s) ON public."AuditPage" TO mwa_fixture_reader;
GRANT SELECT (id, "crawlId", "sourceUrl", "targetUrl", "isInternal")
    ON public."AuditLink" TO mwa_fixture_reader;
