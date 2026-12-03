# Search Console data foundation

For the step-by-step Google Cloud consent/client setup and local file locations, see the [Spanish beginner guide](guia-usuario.md#3-conectar-google-search-console-configuración-inicial-una-sola-vez). The native collector needs a Desktop OAuth JSON, not an API key, service account or GA4 property.

The current initial contract is final daily web Search Analytics, page/query dimensions, response aggregation byPage, exact property identifier and Pacific-time date. It does not represent property totals. Google limits exposed rows and omits some queries; even a short final page does not prove complete coverage. See the [query reference](https://developers.google.com/webmaster-tools/v1/searchanalytics/query), [data limits](https://developers.google.com/webmaster-tools/v1/how-tos/all-your-data) and [usage limits](https://developers.google.com/webmaster-tools/limits), reviewed 2026-12-02.

gsc.collect_day accepts an injected query callback, up to 25,000 rows per request and 50,000 per day; pagination ends on short responses or explicit row cap. Duplicate keys, wrong aggregation and invalid metrics reject the day. A failed request raises rather than silently persisting a partial day. google_query adapts an externally authenticated official client with retries disabled; use only https://www.googleapis.com/auth/webmasters.readonly. The optional experimental desktop command below uses a separate bounded transport and daily checkpoint runner. Do not copy tokens or OAuth secrets into Git. No credentials or real property are used in tests.

analytics.store_day creates local SQLite schema v1 and replaces one property/day transactionally, preserving previous exhausted-visible results against a capped replacement. Raw page/query keys are preserved. Collection rows distinguish returned-empty from missing days; coverage values visible_exhausted and row_cap describe the API result, not total traffic. Only final web page/query observations belong in this schema; different aggregations require a separate contract.

analytics.summarize_pages reads the database in read-only mode for one property/date range (at most 366 days), sums returned clicks/impressions and calculates CTR and impression-weighted position. Both ratios are null when impressions are zero. Missing pages or dates are never filled with zero. Query-visible metrics are not interchangeable with property totals or independently aggregated page-only metrics.

SQLite files are private local outputs. Treat imported databases as untrusted; this initial reader is intended for databases produced by this package. Exact graph association, daily trends and date filtering are implemented. Broader input hardening and live API validation are pending.

## Experimental desktop collection

Install the optional dependency in an isolated Python environment:

```sh
python -m pip install -r requirements-gsc.txt
python -m marketing_web_analytics collect-gsc --client-secrets /private/client_secret.json --database /private/analytics.sqlite --property sc-domain:example.com --start 2026-11-01 --end 2026-11-07 --confirm-authorized
```

Create a Desktop OAuth client in a Google Cloud project with Search Console API enabled, and download its client configuration into a private directory outside the repository. Use your own authorized property and a historical final date range. The system browser requests only the read-only Search Console scope using PKCE and an ephemeral loopback port. The command keeps tokens in memory, does not print the authorization URL or write token files, and does not discover credentials implicitly. See [Google desktop OAuth](https://developers.google.com/identity/protocols/oauth2/native-app) and [the flow library](https://googleapis.dev/python/google-auth-oauthlib/latest/reference/google_auth_oauthlib.flow.html).

Each invocation covers at most 31 consecutive days, defaults to 200 API attempts and a 0.5-second interval, and stops on quota/permission or transport errors without automatic retry. Each completed day is committed independently; an interrupted day does not replace existing data. Capped days and incomplete runs return nonzero. API requests use fixed HTTPS endpoints, verified TLS, no redirects, response byte limits and cooperative elapsed-time checks. OAuth callback wait is limited to 180 seconds; token exchange and network timeouts are not hard process-wide deadlines. Installation and constructor/signature compatibility of the optional libraries have passed Windows/Linux CI; actual Google consent/property access has not been validated end-to-end; the command is experimental and unattended token persistence is deliberately absent. Synthetic tests use mocked authentication and HTTP. Never send secrets or search query data to Git or chat.

## Incremental refresh and local checkpoints

Use `plan-gsc --database ... --property ... --start ... --end ...` to inspect up to 31 daily checkpoints without authentication or database creation. Add `--resume` to the corresponding `collect-gsc` command to fetch only missing or capped days. A stored visible-exhausted day, including an empty result, is reused; this does not assert complete traffic coverage. Capped days are retried, and each successful day still commits atomically. If every requested date is reusable, no browser or API request is needed. The command reports stored and reused days separately. Omit `--resume` to intentionally refresh historical observations. Use one process per database; concurrent refreshes are not a supported workflow.

For a weekly operator-run refresh, select the desired historical final dates (Pacific-time Search Console dates), inspect the plan, run collection with `--resume` and explicit consent, and regenerate the existing standalone HTML from the latest crawl snapshot with `render-graph`. Retain the SQLite database across runs. Unattended OAuth and a system scheduler integration remain separate tasks; this workflow does not persist tokens or bypass authorization.

## Collection diagnostics and cancellation

`collect-gsc --verbose --log-file path/to/new.log` writes safe application-level diagnostics: phases, dates, pagination offsets, request durations, row counts, checkpoint coverage and sanitized errors. The log path must be new and distinct from the database and credential file. The default console output includes authorization and per-day progress. No third-party debug traces, OAuth URLs, tokens, query terms or response bodies are logged. The command requests Google account selection; use your own authorized account. The parent polls an isolated child process and terminates/reaps it on Ctrl+C even during a blocking OAuth or network call, returning 130. SQLite commits are atomic per day; resume skips already completed visible days. The parent cancellation/heartbeat notices appear on the terminal; the worker log may end abruptly on interruption. The OAuth callback limit is 180 seconds; it does not bound every external browser/network operation. Real authorization still requires operator validation.
