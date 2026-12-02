# Scope and command-line interface

The native session admits the seed hostname and up to 32 explicitly named additional DNS hosts. There is no wildcard, suffix matching, public-suffix inference, or automatic inclusion of subdomains. The user must authorize every named host. All page and sitemap requests use the seed scheme and default port. Each newly encountered origin must acquire its own robots.txt before any page or sitemap request; the shared budget includes that acquisition. A failed robots bootstrap makes that origin unavailable for the rest of the session. Global pacing only increases to meet the strictest acquired crawl-delay. The initial sitemap queue uses declarations from the seed robots file; other origins can be discovered by links or those sitemaps, but additional-origin sitemap declarations are not yet queued automatically.

The optional [scope] table in config.toml contains arrays of strings: additional_hosts, include_paths, exclude_paths and exclude_query_parameters. Include/exclude paths are literal case-sensitive segment prefixes, with exclusions taking precedence. Encoded paths, semicolon paths, dot segments and repeated slashes are rejected when path filters are configured. These filters also apply to sitemap URLs; only exact robots.txt bootstrap requests are exempt. Query exclusions match named fields after one URL-decoding pass; they exclude variants instead of stripping parameters or merging URL identity. These are conservative client-side admission rules, not a guarantee of how every server routes requests.

From the repository root:

    python -m marketing_web_analytics check-config --config config.toml

This validates TOML and scope without DNS, HTTP or output directory creation. The crawl subcommand is reserved and exits 2 until the release safety gate is closed. The internal run_crawl orchestration creates uniquely named atomic crawl-<id>.json snapshots, including partial results if a normal stop reason is returned. It never replaces a prior crawl snapshot. Exit 0 means frontier exhausted, not complete website coverage; 1 means a budget or other stop, 2 means configuration/operational error, and 130 means cancellation/interruption. Logs contain IDs, counts, stop reasons and error types rather than raw URLs or query values. Output must be kept in a private local directory. KeyboardInterrupt during an operation may prevent a partial snapshot from being written.

No live-crawl command is enabled. Hard processing bounds, slow-peer tests, performance measurements, and controlled end-to-end security validation remain required.
