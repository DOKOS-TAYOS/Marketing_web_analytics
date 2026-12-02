# Local setup and controlled pilot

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

A real pilot needs an explicitly authorized website and Search Console property. Use a small public HTTPS host with documented authorization and a private output directory; never use localhost/private addresses or bypass the existing public-address policy. Keep the existing safety controls. Limit the first run to one host, a small page/request/byte/time budget and conservative pacing. Record elapsed time, acquired pages, status/errors, robots/sitemap behavior, coverage, output validity and user-visible usefulness. Measure per-request process overhead on the target platform. Inspect and resolve concrete failures before enabling a supported live CLI; do not silently bypass its release gate.

For Search Console, install the optional library, follow search-console.md, explicitly authorize the property and collect a short historical date range. Verify the per-day checkpoints and visible-result coverage, then render the graph with analytics. Verify actual consent and data retrieval, never put credentials or outputs in the repository. This still requires the operator's Google consent and site authorization.

## Scope of the first pilot

Keep the native path small: static HTML, public authorized exact hosts, bounded sequential HTTP, conservative robots and sitemap behavior, local files and a standalone report. Full protocol compatibility, dynamic JavaScript crawling, force-directed large-graph layout, CrawlSEO adapter and unattended OAuth are not prerequisites for a first controlled evaluation. Unimplemented functionality is documented rather than treated as silently supported.
