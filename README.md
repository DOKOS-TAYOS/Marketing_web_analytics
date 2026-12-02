# Marketing Web Analytics

Local-first web structure and organic search analytics for authorized websites.

## Architecture

- Native website crawler and Google Search Console collector.
- Shared versioned JSON graph and SQLite analytics contracts.
- Offline standalone HTML viewer.
- Optional CrawlSEO adapter; no mandatory Docker, database server or hosted service.

## Status and development

See the [implementation roadmap](docs/roadmap.md) for completed and remaining work, and the [delivery plan](docs/delivery-plan.md) for ordered milestones and acceptance criteria.

Early development. The network-independent graph foundation and static HTML metadata extraction are available in Python 3.11+ and use only the standard library. From the repository root, run:

    python -m unittest discover -s tests -v

Strict TOML configuration, a low-level DNS/TCP/TLS policy and a bounded internal HTTP transport are available; see [native network configuration](docs/native-network.md). See [HTTP transport](docs/http-transport.md) for its limits. Initial [robots and sitemap discovery primitives](docs/discovery.md) are implemented. An internal [page frontier](docs/crawl.md) is available for synthetic integration testing. [Scope configuration and offline CLI](docs/scope-cli.md) support explicit hosts, route and query exclusions, and local validation via `python -m marketing_web_analytics check-config --config config.toml`. Use `python -m marketing_web_analytics validate-graph path/to/graph.json` to validate a structural snapshot offline. Generate the initial [standalone structural viewer](docs/viewer.md) using `python -m marketing_web_analytics render-graph graph.json --output viewer.html`. Browser validation remains pending. A live-crawl CLI and Search Console collection are not yet available. See [the graph contract](docs/graph-contract.md) for implemented scope and limitations.

Only crawl websites you are authorized to analyze. Never publish collected corporate data, credentials or OAuth tokens.

Distribution licensing and dependency review must be completed before a release.
