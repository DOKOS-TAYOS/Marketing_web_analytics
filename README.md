# Marketing Web Analytics

Local-first website structure and organic search analytics for authorized websites. Python 3.11+; no Docker, database server or hosted service required.

## Start here

**[Guía de usuario en español: instalación, web propia, Google Search Console e informes](docs/guia-usuario.md).** Step-by-step native workflow for beginners on Windows and Linux, including Google Cloud setup, private credential paths, recurring updates and troubleshooting. No CrawlSEO or server is needed.

## Reusable portable viewer

[Visor portátil: descarga y uso](docs/portable-viewer.md). The new reusable HTML accepts a local graph JSON and an application-produced SQLite database directly in the browser. Open or download the committed [dist/viewer.html](dist/viewer.html) directly from the checkout (on GitHub, use Download raw file). No Python or Google authorization is required for viewing. The site hierarchy offers an expandable outline and a lazy, card-based visual sitemap with parent-child connectors, keyboard/hover details and bounded rendering. The analyst views include fixed-width tables, scoped query rankings, page/query timelines and local Word, Excel and PDF exports. CI rebuilds the viewer and rejects stale or missing committed output; an Actions artifact is also available as a convenience. Use `crawl` for routine JSON-only acquisition or `pilot-crawl --data-only` for a small test. The previous report commands remain supported.

## Try the complete offline workflow

From a repository checkout:

```sh
python -m marketing_web_analytics demo --output data/demo
```

Open `data/demo/viewer.html` in Chromium. The command creates a new directory containing a synthetic graph, SQLite analytics and a self-contained HTML report. It performs no network requests and refuses to replace an existing directory. Explore the graph, page details, dates, query metrics and review opportunities. All demo data is fictional.

To install locally in an isolated virtual environment instead of running from the checkout, use `python -m pip install .`. The development package includes the viewer template and the `marketing-web-analytics` command. It is not a public release; distribution licensing is pending. See [local setup and pilot](docs/pilot.md).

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

## Optional web and AI platform (development)

The development branch contains an optional authenticated web server, analytics
chat and commercial intelligence workspace. Start with the
[Spanish installation and deployment guide](docs/instalacion-servidor.md),
[administration guide](docs/administracion-servidor.md), [AI configuration](docs/configuracion-ia.md),
[chat manual](docs/manual-chatbot.md), [commercial analysis](docs/inteligencia-comercial.md)
[provider evaluation](docs/evaluacion-ia.md), [acceptance checklist](docs/aceptacion-plataforma.md)
and [implementation checkpoint](docs/ai-platform-plan.md).
The standalone viewer and existing acquisition commands remain independent.
No production deployment or real model acceptance is claimed.

## Maintenance

See [local deployment and maintenance](docs/maintenance.md) for the repository map, installation/update procedure, tests and operational limitations.

```sh
python -m unittest discover -s tests -v
```

CI runs on Linux and Windows with Python 3.11/3.13 matrix coverage and real offline Chromium tests. See [graph contract](docs/graph-contract.md), [network policy](docs/native-network.md), [HTTP transport](docs/http-transport.md), [crawler](docs/crawl.md) and [scope and CLI](docs/scope-cli.md). The structural viewer uses native SVG and JavaScript. An experimental [offline CrawlSEO 0.3.6 importer](docs/crawlseo.md) accepts an authorized bounded structural export; it is not required by the native workflow.

See the [delivery plan](docs/delivery-plan.md) and [roadmap](docs/roadmap.md) for verified work, current priorities and release blockers. Distribution licensing must be confirmed before a release.
