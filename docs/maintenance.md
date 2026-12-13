# Local deployment and maintenance

The supported development deployment is a local Python 3.11+ environment with a local Chromium browser. See the [Spanish beginner guide](guia-usuario.md) for Windows and Linux installation, authorized native crawl, Google Cloud configuration, private file locations, report generation, updates and troubleshooting. The offline mode has no Docker requirement. An optional private web server
can be installed natively or in Docker Compose; see
[installation](instalacion-servidor.md) and [administration](administracion-servidor.md).
There is no public hosted service, public release, GUI installer or built-in scheduler. Unattended collection is opt-in via a dedicated Google service account. Installation may access package indexes; offline report use does not. CI verifies Python 3.11 and 3.13 on Linux, and 3.13 on Windows. ARM64 and real deployments have not been independently validated.

## Repository map

| Location | Responsibility |
| --- | --- |
| pyproject.toml, requirements-gsc.txt | Local installation, CLI entry point, bundled HTML template and optional Google libraries |
| config.workspace.example.toml, .env.example, scripts/setup_workspace.py | Main configuration, private secrets reference and non-overwriting setup presets |
| marketing_web_analytics/cli.py | CLI, validation, safety gate and orchestration |
| config.py, scope.py, network.py, transport.py, site.py | Configuration, explicit scope, pinned public connections, HTTP worker boundaries and robots-aware session |
| robots.py, sitemap.py, discovery.py, crawl.py, html.py | Conservative crawling, frontier and resource discovery, static HTML extraction |
| graph.py, snapshot.py | Shared structural identity, BFS and graph validation |
| gsc.py, gsc_oauth.py, gsc_runner.py, analytics.py | Read-only daily API acquisition, desktop/service-account authorization, resume and SQLite |
| opportunities.py, viewer.py, viewer.html | Explainable signals, inert embedded data and local interactive display |
| reports.py, bundle.py | Historical comparisons, portable reports and manifest |
| crawlseo.py, integrations/crawlseo/ | Optional offline interoperability (not required by native path) |
| server/ | Authenticated API, catalog, read-only analytics, web resources, process metrics and diagnostics |
| server/sites_gateway.py, docs/SITES.md, docs/SITES_PROMPT.md | Optional synthetic remote Site gateway, connection contract and reusable Site update prompt |
| server/acquisition_api.py, acquisition_lock.py, _acquisition_worker.py | Opt-in workspace acquisition supervisor, shared lock and worker; see [acquisition UI](acquisition-ui.md) |
| telemetry.py | Bounded local structured events, correlation, retained-window usage summaries |
| ai/ | Explicit provider adapters, structured plans, privacy, cache, budget ledger and evaluation |
| intelligence/ | Taxonomy, trends, TF-IDF, semantic labels, manual review, content and durable jobs |
| web/, scripts/build_portable.py, setup.py | Shared viewer, deterministic offline build and wheel web resources |
| Dockerfile, compose.yaml, deployment/, constraints-linux-py313.txt | Optional private container deployment and runtime constraints |
| tests/, .github/workflows/ | Regression suite, installation, browser, synthetic SQL and container verification |

Module paths without a directory prefix are within marketing_web_analytics/. For implementation contracts and algorithms, see [graph](graph-contract.md), [network](native-network.md), [HTTP transport](http-transport.md), [discovery](discovery.md), [crawler](crawl.md), [scope](scope-cli.md), [Search Console](search-console.md), [viewer](viewer.md) and [reports](reports.md). The [roadmap](roadmap.md) and [delivery plan](delivery-plan.md) distinguish code present from release acceptance. Use the bounded operational HTTPS profile after operator acceptance; never weaken mandatory network and authorization controls to fix an operator error.

The acquired graph uses exact normalized URL keys, directed link multiplicity, and breadth-first shortest paths in O(V+E) after graph construction. Missing paths are not inferred. The shared viewer and server page analytics derive logical page identities from that raw snapshot; see the [portable viewer contract](portable-viewer.md#datos-y-limitaciones). The Python and JavaScript implementations use the same conservative rules. Search Console observations retain their original daily page/query grain and property. Logical summaries sum the visible rows across aliases, derive CTR and impression-weighted position, and do not impute absent rows. Raw graph, reconciliation and viewer-records endpoints preserve source identities and coverage. Internal server rankings, topic discovery, traffic comparisons, logical graph tools and the isolated chat SQL view resolve aliases at read time. Legacy exact-URL CLI exports and historical acquisition evidence retain raw identities. The viewer paginates large inputs rather than drawing an unbounded global layout. Review rules use explicit thresholds and coverage guards, not an opaque score. Historical comparison works on snapshots, not confirmed site changes. See the contracts linked above for bounds and exceptions.

## Update and verify

Keep private inputs/outputs outside Git; config.toml and data/ are ignored but still require private local access. Keep the downloaded OAuth JSON outside the checkout. Back up the application-produced SQLite file and complete report bundles when no collector is writing. Restore only trusted local backups and run verify-bundle for artifact integrity. No migration from arbitrary external databases or automatic deletion/retention is supported. Preserve previous reports; the output directory of a bundle must not already exist. Do not edit exported HTML to change credentials or CSP.

After updating a clean checkout, reinstall into the virtual environment with python -m pip install . and optionally python -m pip install -r requirements-gsc.txt. Run:

~~~sh
python -m unittest discover -s tests -v
python tests/verify_install.py
~~~

Run the installed OAuth contract smoke after installing the optional libraries:

~~~sh
python tests/verify_oauth_install.py
~~~

Real Chromium and synthetic PostgreSQL tests are exercised by CI under the conditions in .github/workflows/tests.yml. The optional PostgreSQL fixture is meant only for an isolated CI database, never an operator's database. Browser test execution requires the Chromium executable and the MWA_REQUIRE_BROWSER=1 environment variable. Use the synthetic demo to isolate local installation and rendering issues. Use check-config before a live pilot; do not make real requests solely to debug an installation. Keep real consent/authorization and crawl acceptance evidence separate from CI. Sanitize operational logs, URLs, paths and property names before sharing.

For the server install the optional extras with `python -m pip install ".[server,ai,intelligence]"`.
Follow the full [acceptance checklist](aceptacion-plataforma.md) for the exact
CI commands, provider evaluation and security gates. The synthetic local
validation used Edge on Windows and Docker in WSL; the runtime image uses
pinned Debian 13, with an explicit libzstd1 security package version.

Distribution licensing remains unresolved. Do not publish a release or claim production readiness, full website coverage, guaranteed Search Console totals or unattended operation.

The reusable analyst viewer source is in `web/`, with its deterministic packager in `scripts/build_portable.py`. The compiled `dist/viewer.html` is tracked in Git and ships with each checkout; rebuild and commit it together with any source/engine changes. Linux CI independently rebuilds and compares bytes, then tests the tracked artifact in Chromium. See [portable viewer maintenance](portable-viewer.md#construcción-solo-mantenimiento). No automatic push to main is used.

El modo visual de jerarquía se implementa en `web/hierarchy.js` y `web/portable.css`: agrupación exacta por host y segmentos de ruta, expansión bajo demanda (10 hijos por lote, 180 tarjetas visibles como máximo), conectores CSS padre-hijo y métricas de las URL coincidentes del grafo. Cada expansión utiliza la agrupación existente O(V+E); no ejecuta un rastreo ni dibuja aristas cruzadas. Las ayudas contextuales se inicializan en el mismo módulo. Las pruebas de Chromium verifican expansión, contracción, cambio de modo, foco, tamaño y ausencia de desbordamiento de la página. El usuario dispone de [guía de adquisición por propiedades](guia-usuario.md#10-obtener-el-máximo-disponible-de-varias-webs-autorizadas).

For routine internal acquisition, `config.workspace.example.toml` defines the expanded profile. The legacy direct-crawler examples are in examples/legacy/. `cli.py` validates operational limits and enforces the pacing floor, then uses the existing acquisition pipeline; see [limits and exit semantics](pilot.md#routine-authorized-acquisition). For large sites retain separate private snapshots and SQLite files. Distribution licensing and independent security acceptance remain separate from internal functional acceptance.


## Targeted performance checks

Run `python -m scripts.benchmark_hotpaths` from the checkout root to
compare lexical phrase matching and retained-event correlation lookup
against their previous implementations using synthetic data. The harness
checks exact result equality, records median latency and traced Python
allocation peaks for the lookup, and makes no live requests. CI reports
the measurements without machine-specific timing thresholds. Traced Python
allocations do not include SQLite-native allocations or process RSS.
The lexical index is lazy and local to the immutable taxonomy; its
revision and category order are unchanged. Correlation queries filter the
same retained window in SQLite and fall back to the original Python
filter on builds without JSON support. Other performance changes require
a comparable benchmark; do not weaken crawl pacing, input validation,
privacy checks, budget transactions or source-data safeguards to improve
timings.

## Workspace acquisition

`workspace.py` validates the permanent site catalog, path boundaries and rolling
Search Console window; `workspace_runner.py` delegates to the existing isolated
collector and bounded crawler. `page_cache.py` retains bounded extraction results
for strong-ETag revalidation tied to the published graph ID and scope. See the
[workspace guide](workspace.md) for commands, data lifecycle and limitations.

The focus overlay and URL-group layout are in `web/portable.js`; the background renderer keeps its limits, while the independent focus overlay uses adjacency indexes and a bounded set of off-map neighbors. Chromium tests exercise dense, over-budget and large synthetic graphs. The advanced chat implementation is in `marketing_web_analytics/ai/agent.py` (bounded structured tool loop) and `ai/read_sql.py` (isolated SQL). `web/chat.js` renders typed results in both viewers. Run `python -m unittest discover -s tests -p test_agent.py -v` after installing the server and AI extras; synthetic API, SQL-denial and numerical contracts are covered, and `tests/verify_server.py` exercises the browser with mocked providers. See [chat manual](manual-chatbot.md#análisis-avanzado) for limits and privacy. No schema migration is required.

Temporary compatibility constraint: FastAPI 0.165.1 failed the HTTP tests with opentelemetry-api 1.46.0 (logger signature mismatch); the previous green main used 1.45.3. The server extra constrains OpenTelemetry until the upstream compatibility issue is resolved. Re-evaluate the bound with the complete HTTP/browser matrix when upgrading dependencies.

## Agent observability and local acceptance

The advanced agent uses the existing telemetry store with request, agent and
step correlation; the diagnostic panel renders model/prompt and tool
aggregates. SQL errors are classified without exposing raw SQLite messages.
The local JSON repair loop, duplicate guard and evidence checks are in
`ai/agent.py`; the provider deadline is cooperative, not hard cancellation.
Run `python -m unittest discover -s tests -p test_agent.py -v` and
`python -m unittest discover -s tests -p test_telemetry.py -v` with the server
and AI extras. See [advanced model evaluation](evaluacion-ia.md) for the
explicit local-model acceptance suite and [diagnostics](observabilidad.md)
for the correlation procedure. No new dependency or source-data migration.
