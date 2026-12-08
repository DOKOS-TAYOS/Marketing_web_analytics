# Marketing Web Analytics

Local-first website structure and organic search analytics for authorized websites. Python 3.11+; no Docker, database server or hosted service required.

## Start here

| Goal | Start here |
| --- | --- |
| View existing JSON / SQLite without installation | [Portable HTML viewer](docs/portable-viewer.md) |
| Install and collect authorized website and Google data | [Guía de usuario](docs/guia-usuario.md) |
| Configure recurring multi-site collection | [Workspace](docs/workspace.md) · [Collect/Crawl buttons](docs/acquisition-ui.md) |
| Deploy the authenticated web application (native or Docker) | [Operator quick start](docs/puesta-en-marcha.md) · [Installation](docs/instalacion-servidor.md) |
| Configure local or OpenAI inference | [AI setup](docs/configuracion-ia.md) · [Chatbot manual](docs/manual-chatbot.md) |
| Try a private remote ChatGPT Site (optional, synthetic only) | [Sites integration](docs/SITES.md) · [Work/Sites prompt](docs/SITES_PROMPT.md) |

Python 3.11+ is required for acquisition or server mode. No CrawlSEO or server is needed for the portable viewer.

## Recurring multi-site acquisition

For a single permanent configuration covering the website catalog, historical
Search Console collection, incremental crawls, serving and optional AI, start
with [the workspace guide](docs/workspace.md) and
[config.workspace.example.toml](config.workspace.example.toml). The earlier
single-site and server-only configuration formats remain supported.

## Reusable portable viewer

[Visor portátil: descarga y uso](docs/portable-viewer.md). The new reusable HTML accepts a local graph JSON and an application-produced SQLite database directly in the browser. Open or download the committed [dist/viewer.html](dist/viewer.html) directly from the checkout (on GitHub, use Download raw file). No Python or Google authorization is required for viewing. The site hierarchy offers an expandable outline and a lazy, card-based visual sitemap with parent-child connectors, keyboard/hover details and bounded rendering. The analyst views include fixed-width tables, scoped query rankings, page/query timelines and local Word, Excel and PDF exports. CI rebuilds the viewer and rejects stale or missing committed output; run the Tests workflow manually to retain the built viewer and synthetic previews for three days. Use `crawl` for routine JSON-only acquisition or `pilot-crawl --data-only` for a small test. The previous report commands remain supported.

## Try the complete offline workflow

From a repository checkout:

```sh
python -m marketing_web_analytics demo --output data/demo
```

Open `data/demo/viewer.html` in Chromium. The command creates a new directory containing a synthetic graph, SQLite analytics and a self-contained HTML report. It performs no network requests and refuses to replace an existing directory. Explore the graph, page details, dates, query metrics and review opportunities. All demo data is fictional.

To install locally in an isolated virtual environment instead of running from the checkout, use `python -m pip install .`. The development package includes the viewer template and the `marketing-web-analytics` command. Project-authored software is licensed under [MIT](LICENSE); a release-specific third-party compliance review remains pending. It is not a public release. See [local setup and pilot](docs/pilot.md).

For existing snapshots:

```sh
python -m marketing_web_analytics validate-graph graph.json
python -m marketing_web_analytics render-graph graph.json --output viewer.html
```

See [viewer options](docs/viewer.md) for analytics and detailed-query export, and [portable reports](docs/reports.md) for CSV/JSON page exports and historical snapshot comparisons, and one-command report bundles with integrity manifests. Keep generated reports private. [Experimental Search Console collection](docs/search-console.md) supports explicit desktop OAuth and requires the optional dependencies. Real consent and property access still need validation.

## Native crawler

The internal crawler implements bounded requests, authorized hosts, robots, sitemaps, redirects, metadata and graph export. The operator has reported successful functional validation of the pilot. For routine internal use, `crawl --config config.toml --confirm-authorized` now enables a bounded HTTPS profile with explicit host authorization, mandatory robots, sequential pacing and partial snapshots. Copy [config.production.example.toml](config.production.example.toml) for the expanded profile. The smaller `pilot-crawl` remains available for new sites. See [operational instructions](docs/pilot.md#routine-authorized-acquisition). This is not a public release or an independent security certification. Validate a copy of `config.example.toml` using:

```sh
python -m marketing_web_analytics check-config --config config.example.toml
```

Only crawl websites you are authorized to analyze. Never publish collected corporate data, credentials or OAuth tokens.

## Optional web and AI platform (internal preview)

The optional authenticated web server adds a registered-site catalog, the
shared analyst viewer, structured conversational analytics chat and commercial intelligence. The browser retains at most ten messages per site and date scope, with bounded context sent for follow-ups. The optional advanced chat mode chains validated analytical tools (scoped read-only SQLite, statistics, arithmetic, graph analysis, SVG charts and Markdown/MathML blocks). The standalone viewer uses the same chat layout with deterministic local queries, not a language model.
The standalone HTML and acquisition commands remain independent. Choose
llama.cpp, an authorized OpenAI model, both, or neither. Windows operators
with RTX 40/50 GPUs can run the optional [WSL CUDA installer](docs/instalacion-llama-wsl.md)
and configure lazy local inference. The provider toggle defaults to cloud
when configured; explicit consent and budgets still apply.
Reports, trends and lexical grouping do not require generative inference.

Start with [installation and deployment (Spanish)](docs/instalacion-servidor.md)
and [operator quick start and credentials](docs/puesta-en-marcha.md).
See [administration](docs/administracion-servidor.md), [observability and costs](docs/observabilidad.md),
[AI configuration](docs/configuracion-ia.md), [chat](docs/manual-chatbot.md),
[commercial intelligence](docs/inteligencia-comercial.md),
[authorized page content](docs/contenido-web.md),
[provider evaluation](docs/evaluacion-ia.md), and
[API reference](docs/api-servidor.md).

The synthetic functional validation is recorded in
[acceptance and residual risks](docs/aceptacion-plataforma.md);
[implementation history](docs/ai-platform-plan.md) records the development
increments. Code integration does not authorize production deployment,
real model use, transfer of corporate data or paid inference. Distribution
release-specific third-party license verification and operational acceptance remain pending.

## Maintenance

See [local deployment and maintenance](docs/maintenance.md) for the repository map, installation/update procedure, tests and operational limitations.

```sh
python -m unittest discover -s tests -v
```

CI runs on Linux and Windows with Python 3.11/3.13 matrix coverage and real offline Chromium tests. See [graph contract](docs/graph-contract.md), [network policy](docs/native-network.md), [HTTP transport](docs/http-transport.md), [crawler](docs/crawl.md) and [scope and CLI](docs/scope-cli.md). The structural viewer uses native SVG and JavaScript. An experimental [offline CrawlSEO 0.3.6 importer](docs/crawlseo.md) accepts an authorized bounded structural export; it is not required by the native workflow.

See the [delivery plan](docs/delivery-plan.md) and [roadmap](docs/roadmap.md) for verified work, current priorities and release blockers. Verify third-party and bundled asset licenses before a release.


## License

Project-authored software is licensed under the [MIT License](LICENSE). Third-party dependencies and bundled assets (including sql.js) retain their own license terms and notices. This does not grant rights to collected website content, analytics data, models, or external services. Commercial distribution and deployment still require a review of the exact artifacts and applicable third-party terms.
