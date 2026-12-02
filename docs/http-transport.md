# Bounded HTTP transport

The native transport uses standard-library http.client exclusively over the vetted socket returned by NetworkPolicy. It is an internal sequential acquisition component, not a crawler or user-facing command. It does not automatically retry, consult proxy variables, send cookies, use authentication or negotiate compressed bodies.

A mandatory authorization callback is called for the initial URL and every redirect target. The crawler must supply a robots-aware callback; a permissive callback is only appropriate for controlled tests or authorized acquisition of the robots resource itself. HTTP scope and HTTPS downgrade checks are independent of this callback.

Each attempted connection consumes the session request budget, including failed attempts. Starts are spaced by the configured download delay. Redirect responses are not downloaded, and every redirect is checked for URL scope, downgrade, cycles and the redirect limit. Response status, final URL and redirect chain are retained. The transport reads successful full responses only for explicitly accepted media types (HTML, XHTML, plain text and XML by default). Missing or unsupported content types, error responses and partial responses have no body. Content-Length and chunked framing are checked, compressed bodies are rejected, and body bytes are capped; ambiguous framing and truncated declared bodies fail closed.

The configured timeout is still a socket operation timeout, supplemented by monotonic checks after connect and headers and around body reads. It is not a guaranteed wall-clock deadline: DNS, headers and buffered reads can overrun it, and chunk framing overhead is not included in the body limit. Do not expose this as a production crawler until end-to-end time bounds, robots.txt enforcement and crawl-level limits are implemented. The transport is sequential and not thread-safe.

Tests use synthetic HTTP response bytes and mocked sockets rather than external websites. The stdlib HTTP parser handles message framing; this increment does not implement a custom HTTP protocol parser.
