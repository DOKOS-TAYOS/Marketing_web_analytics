# Native crawler configuration and network policy

This increment introduces strict TOML configuration and a low-level public-site connection policy. It does not yet send HTTP requests or execute a crawl.

Copy config.example.toml to config.toml. The configuration is loaded using Python's standard-library tomllib (Python 3.11 or later). Unknown keys, wrong types, non-finite or out-of-range limits and disabling robots.txt are rejected. Output paths are relative to the configuration file; loading does not create directories.

The initial supported scope is one exact ASCII DNS hostname. Both HTTP and HTTPS use default ports only, and an HTTPS seed cannot downgrade to HTTP. Subdomains, non-default ports, private sites and literal IP addresses are not supported. This intentionally matches the initial single-host graph contract. Limits are configuration inputs only until the HTTP and crawl stages consume them.

Before a connection, NetworkPolicy validates the URL and checks every DNS answer. DNS queries use absolute names to avoid search suffixes. Non-public, multicast, reserved and IPv6 transition addresses fail closed, including a mixed public/private DNS answer. The socket connects to a vetted numeric address without a second hostname lookup, checks the connected peer, and uses the original hostname for TLS with the system trust store and default certificate verification. No proxy environment variables are consulted, no certificate checks are disabled, and the caller owns the returned socket.

The policy is not yet a complete SSRF or crawler defense. It uses the OS DNS resolver, which does not expose a portable per-call timeout, and currently attempts only the first vetted address. Socket timeouts apply to individual operations, not a whole crawl or request. Public IP classification uses Python's ipaddress tables and additional conservative special-use blocks; it is not an authoritative live registry. URLs are limited to 8192 ASCII characters with valid percent escapes. Future HTTP code must enforce the same policy for each redirect and discovered URL, implement bounded response handling and request budgets, handle DNS and total wall-clock limits, honor robots.txt, and never bypass this connector. Tests in this increment mock DNS and sockets; live TLS, redirection and network deadlines are not validated.

Do not use the low-level connector to crawl a website directly. The eventual crawl pipeline must enforce the remaining controls. No credentials or corporate data should be committed.
