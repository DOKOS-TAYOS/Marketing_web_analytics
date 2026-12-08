# Marketing Web Analytics

Local-first website structure and organic-search analytics for authorized
websites. Collect Search Console history and crawl websites incrementally,
explore JSON/SQLite in a portable HTML viewer, or use the authenticated
local web app with optional Qwen or OpenAI inference. No Docker or external
database server is required.

## Start here

**[Quick start: choose your workflow (Spanish)](docs/puesta-en-marcha.md)**

| What you want to do | Guide |
| --- | --- |
| View existing files without installation | [Portable HTML viewer](docs/portable-viewer.md) |
| Collect website structure and historical analytics, no server | [Acquisition + HTML](docs/puesta-en-marcha.md#b-adquisición--html) |
| Start the local web application with AI and Collect/Crawl | [Local server](docs/puesta-en-marcha.md#c-servidor-local) |
| Connect an existing private ChatGPT Site | [Sites pilot](docs/puesta-en-marcha.md#d-sites-prueba-privada) |
| Update already configured sites | [Daily commands](docs/puesta-en-marcha.md#e-uso-diario) |

Python 3.11+ (3.13 tested) is needed for acquisition or server mode. Open
[dist/viewer.html](dist/viewer.html) directly in a Chromium browser to view
existing graph.json and analytics.sqlite without installing Python. Download
the raw HTML if using GitHub.

## One configuration

Use [config.workspace.example.toml](config.workspace.example.toml) for all
native workflows. The setup helper creates a private config.toml for
offline, local or Sites use, reuses existing data scope and property when
available, and never overwrites config.toml or .env.

- [Main configuration](config.workspace.example.toml): bounded operational
  crawler, Search Console, local server, GPT-6 Luna, Qwen 3.5 4B, diagnostics
  and commercial intelligence; monthly application budget of USD 5.
- [.env.example](.env.example): private credentials only.
- [Taxonomy](config.taxonomy.example.toml): default commercial classification.
- [Legacy examples](examples/legacy/README.md) and [Docker deployment](docs/instalacion-servidor.md#3-docker-compose):
  specialized formats, not the normal installation path.

Example (PowerShell, after cloning):

~~~powershell
python -m venv .venv
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $py -m pip install ".[server,ai,intelligence]" -r requirements-gsc.txt
& $py scripts/setup_workspace.py --mode local --site-id example --url https://example.com/ --property sc-domain:example.com
& $py -m marketing_web_analytics check-config
& $py -m marketing_web_analytics init
~~~

Replace the example ID, URL and Search Console property with authorized
values. See the [quick start](docs/puesta-en-marcha.md) for credentials,
existing graphs, first acquisition and startup. If config.toml already
exists, preserve it and use the daily commands.

## Try it without network or credentials

~~~sh
python -m marketing_web_analytics demo --output data/demo
~~~

Open data/demo/viewer.html. The command creates a new synthetic directory
with a graph, historical analytics and a self-contained HTML; it does not
replace existing data. The committed portable viewer can open these files.

## Operation and maintenance

Read the [documentation index](docs/README.md) for AI setup, Google OAuth,
recovery, exports, Docker, the Sites gateway, diagnostics, architecture
and maintenance. The native crawler respects explicit host/scope policy,
robots.txt, sequential pacing and budgets. The local web app adds
authenticated same-origin APIs, read-only analytics tools, optional
inference and commercial reports. Workspace acquisition does not call AI.

~~~sh
python -m unittest discover -s tests -v
~~~

CI exercises Python 3.11/3.13, Windows/Linux, and offline Chromium. See
[maintenance](docs/maintenance.md) for additional tests. Real providers,
corporate data, paid inference, operational and security acceptance require
separate authorization and validation. Quick Tunnels are for private
synthetic trials, not production. Do not commit credentials or data.

## License

Project-authored software is licensed under [MIT](LICENSE). Third-party
dependencies and bundled assets retain their own terms and notices
([THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)). This does not grant rights
to collected content, analytics, models or external services. Commercial
distribution/deployment requires review of exact artifacts and applicable terms.
