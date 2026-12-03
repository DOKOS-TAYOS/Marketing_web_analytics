# Scope and command-line interface

The native session admits the seed hostname and up to 32 explicitly named additional DNS hosts. There is no wildcard, suffix matching, public-suffix inference, or automatic inclusion of subdomains. The user must authorize every named host. All page and sitemap requests use the seed scheme and default port. Each newly encountered origin must acquire its own robots.txt before any page or sitemap request; the shared budget includes that acquisition. A failed robots bootstrap makes that origin unavailable for the rest of the session. Global pacing only increases to meet the strictest acquired crawl-delay. The sitemap queue uses declarations from the seed and newly acquired robots policies, without resetting shared sitemap budgets. Additional origins are contacted only when an admitted URL requires their policy.

The optional [scope] table in config.toml contains arrays of strings: additional_hosts, include_paths, exclude_paths and exclude_query_parameters. Include/exclude paths are literal case-sensitive segment prefixes, with exclusions taking precedence. Encoded paths, semicolon paths, dot segments and repeated slashes are rejected when path filters are configured. These filters also apply to sitemap URLs; only exact robots.txt bootstrap requests are exempt. Query exclusions match named fields after one URL-decoding pass; they exclude variants instead of stripping parameters or merging URL identity. Dot segments and encoded separators, NUL and double-encoding markers are rejected even without path filters. These are conservative client-side admission rules, not a guarantee of how every server routes requests.

From the repository root:

    python -m marketing_web_analytics check-config --config config.toml

This validates TOML and scope without DNS, HTTP or output directory creation. The crawl subcommand requires HTTPS and --confirm-authorized and uses the bounded operational profile. The internal run_crawl orchestration creates uniquely named atomic crawl-<id>.json snapshots, including partial results if a normal stop reason is returned. It never replaces a prior crawl snapshot. Exit 0 means frontier exhausted without recorded acquisition errors or budget omissions, not complete website coverage; 1 means a budget, recorded acquisition error, omission or other stop, 2 means configuration/operational error, and 130 means cancellation/interruption. Logs contain IDs, counts, stop reasons and error types rather than raw URLs or query values. Output must be kept in a private local directory. KeyboardInterrupt during an operation may prevent a partial snapshot from being written.

The bounded operational CLI is available for authorized internal use following operator-reported pilot acceptance. The restricted pilot remains available for initial testing. Hard processing bounds, slow-peer tests, performance measurements, and controlled end-to-end security validation remain required.

## Restricted pilot

`pilot-crawl --config config.toml --confirm-authorized` is an experimental, single-host HTTPS acquisition profile with fixed ceilings and no weakened network or robots rules. It generates an offline viewer beside the snapshot. See [pilot procedure](pilot.md) for all caps and exit semantics. The separate `crawl` command writes JSON only; see [operational limits](pilot.md#routine-authorized-acquisition).
