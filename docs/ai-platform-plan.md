# Web and AI platform: implementation checkpoint

Status: development branch only. No production deployment or real inference
has been validated. The existing CLI, formats and offline viewer are unchanged.

## Scope and implementation order

1. Explicit dataset catalog; authenticated read-only server; bounded metric
   queries and viewer payload; provider-neutral structured adapters.
2. Persistent consumption reservations, cache and task-specific privacy boundary;
   mock provider contracts; safe chat planning and deterministic tools.
3. Reuse the portable viewer's JavaScript/CSS with a separate same-origin server
   entry point. Keep the offline CSP and deterministic standalone build intact.
   Restore every current view, filter and export before claiming parity.
4. Add authorized page content retrieval using the existing scoped site session,
   document provenance, taxonomy, lexical clustering and optional embeddings.
5. Versioned semantic classification, coverage-aware trends and explainable
   opportunities; durable bounded jobs, cancellation and recovery.
6. Native and container deployment, operational documentation and full
   regression, security, browser and real-model acceptance.

## First increment: local read-only API

The following commands are intended for the development branch and must still
be tested in clean Windows/Linux installations. Use only a synthetic demo.

    python -m pip install ".[server,ai]"
    python -m marketing_web_analytics demo --output data/demo

Copy config.server.example.toml to a private server.toml outside Git (adjust
data_root relative to its location). Set MWA_OPERATOR_PASSWORD securely in the
process environment to a high-entropy printable ASCII password of at least
24 characters. Never put the secret in a repository or command history.

    python -m marketing_web_analytics.server.app --config server.toml

Open http://127.0.0.1:8000/api/v1/sites and authenticate as operator.
Other read-only routes:

- /health (process liveness only, no dataset details)
- /api/v1/sites/demo/graph
- /api/v1/sites/demo/viewer-data?start=2026-11-01&end=2026-11-02
- /api/v1/sites/demo/metrics?start=2026-11-01&end=2026-11-02&group=query

The catalog is administrator-controlled. The API accepts dataset IDs, not
filesystem paths, property overrides, provider URLs or arbitrary SQL. Only
trusted application-produced input files are supported. The original databases
are opened read-only; coverage and missing days are preserved. The detailed
viewer payload currently inherits the existing 100,000-row/32 MiB/366-day
export limit, not the standalone viewer's larger limits. It is not yet a
replacement for the portable viewer. A later increment must resolve parity
without silently discarding data.

One operator credential initially grants access to all explicitly registered
datasets. Do not share the service with users who should see different data.
Bind only to loopback in this increment. Remote HTTPS/VPN deployment, request
throttling, CSRF for state-changing endpoints, bounded jobs and per-dataset
authorization if needed are subsequent gates. The first increment did not expose AI endpoints. The second increment adds
an authenticated bounded chat endpoint; see the current manual. Health does
not perform paid inference.

## Provider contract

The selected provider is either OpenAI Responses (model gpt-6-luna when enabled
by the account) or llama.cpp chat completions with schema constraints. The
adapter never switches providers or retries automatically. It uses no
environment proxy, disallows redirects and validates the response locally.
Loopback HTTP or an explicitly configured HTTPS inference endpoint is
supported for llama.cpp. Remote host authentication and network restriction
are the administrator's responsibility. The provider adapter alone does not
enforce a monetary budget or anonymize requests: the second increment connects it through the inference engine, with durable
reservations, limited context and a task-specific cloud input guard.

## Data and verification

Clicks and impressions refer only to visible Search Console page/query rows,
not market demand or unique property-level totals. CTR is summed clicks over
summed impressions; position is impression-weighted. No absent day is imputed.
The catalog can register native and CrawlSEO graph JSON, with native Search
Console SQLite independently. The offline viewer, acquisition and report
commands remain the supported baseline. No real API key, search data or
customer information belongs in tests, CI logs or Git.

Run the existing unittest suite and the optional server tests in an environment
with the extras installed. Record actual verification in the next checkpoint;
this document makes no passing-test claim.


## Budget ledger foundation

The independent UsageLedger reserves estimated maximum charges using a
transaction before a call; concurrent callers share the same monthly limit.
Amounts are integer USD nanos (one billionth of a dollar). Rates are
configurable, not embedded current prices. Known usage is settled using
the appropriate rates; missing usage or ambiguous timeouts retain the
reservation until reconciliation. A restart does not free held funds.
If billed usage exceeds a reservation, the actual amount is recorded and
further calls are denied when the budget is exhausted. This is a local
admission control, not a provider-side hard billing cap. The ledger is now connected to the chat inference pipeline. Do not use the analytics source DB as
the ledger. Provision a private writable state directory before activation.


## Second increment: chat and explicit provider selection

The workflow Tests at c501c776bacf0af40788494a54391dd7af415543 completed
successfully (GitHub Actions run 47195369277). This validates the first
increment, not the current revision. See [AI configuration](configuracion-ia.md)
and [chat API usage](manual-chatbot.md) for the next implementation checkpoint.

Only a single structured plan call is used, followed by deterministic data
operations. Cache stores validated plans, not numeric results, so metrics
are freshly computed on each request. Cloud selection requires per-request
permission and a configured cost budget. The browser UI, conversation
history, content retrieval and semantic analysis remain future increments.
