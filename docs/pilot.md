# Local setup and controlled pilot

Start with the [Spanish beginner guide](guia-usuario.md) for copyable Windows/Linux setup, Google Cloud steps and report output. This page documents technical pilot acceptance and limits.

## Offline acceptance

Use Python 3.11 or later. No mandatory runtime dependencies, Docker or server.

From the checkout, run:

    python -m marketing_web_analytics demo --output data/demo

Or create a virtual environment using `python -m venv .venv`, activate it (PowerShell: `.venv\Scripts\Activate.ps1`; Linux: `source .venv/bin/activate`), then run:

    python -m pip install .
    marketing-web-analytics demo --output data/demo

Open the generated viewer.html in Chromium. Confirm graph navigation, the linked 404, the sitemap-only page, CTR review, date filtering and unmatched analytics. All data is fictional. Output directories must be new. No credential or network access is required at runtime; package installation may download build dependencies. The development package is not released or licensed for distribution by this change.

CI verifies the installed module outside the checkout and executes the demo in Chromium; OAuth library installation and constructor/signature checks use dummy objects without authorization or network calls to Google.

## Acquisition acceptance (not yet executed)

A real pilot needs an explicitly authorized website and Search Console property. Copy config.pilot.example.toml to a private config file, replace the reserved example hostname with the authorized site and review the admitted and excluded routes. The confirmation flag attests to actual operator authorization, not merely public accessibility.

    marketing-web-analytics pilot-crawl --config config.toml --confirm-authorized

The pilot uses the existing acquisition pipeline, not an alternative transport. It rejects HTTP seeds and additional hosts and requires explicit confirmation before acquisition. It clamps page count to 25, attempts to 80, depth to 3, response body to 1,000,000 bytes, accepted bodies to 8 MiB, redirects to 3, sitemap count to 5 and index depth to 2, discovered URLs to 500, links to 5,000, per-hop timeout to 10 seconds, cooperative session duration to 120 seconds and minimum request delay to 1 second. Stricter configured values are preserved. Robots may further increase delay. DNS validation, pinned public TCP/TLS, scope and robots checks remain unchanged. The separate bounded operational `crawl` command is described below; the pilot retains these stricter ceilings.

The output directory receives a unique crawl JSON and matching offline HTML (except on cancellation). The log includes elapsed time, request count, acquisition count and stop reason. Exit 0 means frontier exhausted without recorded omissions/acquisition errors, not complete site coverage; 1 means incomplete; 2 means invalid configuration or failed operation; 130 means interrupted. Bootstrap failures may produce no snapshot. Inspect robots/sitemap behavior, coverage, output validity and usefulness. Measure overhead on the target platform. The duration limit is cooperative for local processing, not a hard CPU guarantee. The operator reported successful functional pilot validation on 2026-12-03. No raw live logs or independent security assessment were supplied. The expanded profile is for authorized internal operator-run use.

For Search Console, install the optional library, follow search-console.md, explicitly authorize the property and collect a short historical date range. Verify the per-day checkpoints and visible-result coverage, then render the graph with analytics. Verify actual consent and data retrieval, never put credentials or outputs in the repository. This still requires the operator's Google consent and site authorization.

## Scope of the first pilot

Keep the native path small: static HTML, public authorized exact hosts, bounded sequential HTTP, conservative robots and sitemap behavior, local files and a standalone report. Full protocol compatibility, dynamic JavaScript crawling, force-directed large-graph layout, CrawlSEO adapter and unattended OAuth are not prerequisites for a first controlled evaluation. Unimplemented functionality is documented rather than treated as silently supported.

The crawl terminal reports progress every 1.5 seconds: phase, elapsed time, acquired page attempts and HTTP request attempts against their limits, average/recent acquisition rate, and acquisition errors (transport/processing errors, not all HTTP error statuses). The denominators are maximum budgets, not a prediction of the final site size. The final log distinguishes acquisition time from total time including export. Reporting does not change request pacing, concurrency, limits or network policy.

The final Timing line partitions elapsed acquisition time into actual pacing waits, HTTP attempt wall time (including worker startup/cleanup, DNS, TCP, TLS and response handling; failed attempts included), and other acquisition work (robots/sitemap/HTML parsing, frontier management and orchestration). It also reports mean and maximum HTTP attempt time and export/finalization time. All values are aggregate seconds; no URLs, credentials or response bodies are printed in the timing line. These measurements do not identify individual network or process-startup costs. They are intended to guide the next performance investigation, not imply a speedup or weaken mandatory pacing.

Interactive terminals refresh the progress on one line; redirected logs retain separate periodic messages. Final totals and timings remain ordinary log lines. The operator reported a subsequent acquisition of approximately 25 seconds; comparable workload and timing components were not provided, so this is not a measured speedup attributable to code changes.

## Routine authorized acquisition

Copy `config.production.example.toml`, set the exact HTTPS seed, review the scope and output, then run `marketing-web-analytics check-config --config config.production.toml` and `marketing-web-analytics crawl --config config.production.toml --confirm-authorized`. Explicitly authorize every named additional host; no wildcard or automatic subdomain discovery. The command writes only graph JSON for the portable viewer. It reuses the same SiteSession, transport, robots, sitemap and frontier logic. The operational profile clamps configured ceilings to 5,000 page acquisitions, 15,000 HTTP attempts, depth 100, 4 MiB per body, 256 MiB cumulative accepted bodies, 5 redirects, 6 hours cooperative duration, 200 sitemaps, sitemap depth 5, 20,000 retained discoveries, 100,000 link occurrences and 20 seconds per hop; minimum delay 1 second. Stricter settings remain effective. This is intentionally not an unlimited crawler. The output may exceed the 64 MiB offline reader limit on unusually large or verbose sites; partition authorized scope if necessary. Exit semantics are the same as the pilot. Review coverage and stop reason. There is no frontier resume. Do not retry throttling automatically. No unattended scheduling, public deployment or independent security certification is implied. Synthetic CI exercises the expanded command, including more than 25 acquisitions and rejection of missing authorization and HTTP seeds.
