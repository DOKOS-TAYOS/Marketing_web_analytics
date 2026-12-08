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

Copy examples/legacy/config.server.example.toml to a private server.toml outside Git (adjust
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


## Third increment: served viewer and content foundation

The second increment passed Tests run 47197722053 on commit
1e23a3ae9449972340e1ac41c1a241fc6fb766e1. The current increment has its own
pending verification.

The served frontend is assembled from the unchanged portable template, CSS
and JS plus a small server-specific adapter. It loads authorized JSON via
same-origin APIs instead of opening a browser SQLite file. The portable
artifact and its build remain unchanged. The separate viewer-records API
supports up to 500 days, 500,000 rows and 64 MiB of UTF-8 dimension text.
The conservative byte bound can reject some datasets accepted by the
offline UTF-16 character bound; no truncation is hidden. The older
viewer-data endpoint retains its contract. The served mode is currently
supported from a checkout; packaging and deployment are later gates.

The chat panel chooses an enabled provider explicitly, requests cloud
consent for each question, shows tables, provenance, budget and plan,
and clears stale responses when the dataset/date scope changes. Its
history is browser-only and not model conversation context.

Content acquisition is operator-only, uses the existing authorized
crawler config and exact graph membership, and refuses all redirects.
It stores approximate HTML text and provenance in a private SQLite cache.
No content is sent to models yet. See [content acquisition](contenido-web.md).


## Fourth increment: commercial analysis foundation

Third increment CI run 47199587816 passed Windows, Linux 3.11 and
non-browser checks but failed the served Chromium startup. Diagnostic
run 47200272399 recorded HTTP 503 at the root URL. The browser test now
runs explicitly against checkout sources (PYTHONPATH=.) and verifies the
authenticated HTTP page before launching Chromium. Shared JS is served as
one script, matching the original build's declaration semantics.
Verification remains pending on the updated head.

The deterministic commercial report now supports a versioned lexical
taxonomy, overlapping category totals, equal-period visible-query trends,
transparent growth/decline/newly-visible/CTR signals and optional TF-IDF
character n-gram clustering with fixed seed. No inference provider is
needed. See [commercial analysis manual](inteligencia-comercial.md).
Semantic classification, durable jobs and integration with the browser
are not yet complete.


## Fifth increment: integrated commercial workspace

Run 47201122699 failed because a literal newline escape entered the Python
chat function declaration. Corrected at 4ae0298aab17562b824107120b26b2bace6a9942;
CI run 47204512423 passed. The category integration at
8081defa77ce14344e77e2eae974e99cc12511f2 passed run 47204641457.
All Python modules are now compiled in CI before tests.

The web intelligence workspace integrates stored semantic labels, category
trends, lexical grouping, opportunity tables and explicit bounded jobs.
The job store retains state and results, supports cooperative cancellation,
and marks interrupted work without automatic paid replay. A shared
in-process inference gate prevents chat/classification contention.
The supported deployment remains one server process per private state
directory. Durable storage is not a distributed queue. Browser and API
tests exercise the no-model report path; latest revision verification
remains pending. See the commercial manual for limits and operation.


## Sixth increment: installation and operational deployment

Run 47205255787 exposed an interaction between the shared help conversion
and the dynamic commercial scope paragraph. Corrected in
58ae2494330c9eef4c556aa1b3a7b09538ee70f5; all tests, including Chromium,
passed run 47207051064. The shared portable sources remain unchanged.

The optional server now packages the shared resources into wheels, provides
an offline config check and native launchers, and includes a non-root
read-only container with separate data, config and state volumes.
Loopback and SSH tunnel are the supported private topology; separate
llama.cpp inference uses validated HTTPS, optionally with a trusted private
CA. Added installed-package and synthetic container smoke checks, sanitized
HTTP telemetry, authenticated readiness/status, installation and operations
manuals. The latest revision and real deployment remain unverified.
The container tag and resolved dependencies still require release pinning
and a security review before a production acceptance claim.


## Seventh increment: operator review, opportunity evidence and job budgets

The sixth increment passed Tests 47207958993 and Container smoke
47207959004. Manual review now persists separately by dataset and taxonomy
revision, with explicit precedence over semantic and lexical labels.
The review checkpoint passed Tests 47210886453 and Container smoke
47210886752. Commercial reports now include overlap and position-change
signals, technology-sector pairs, a bounded review score with components,
and a separate job budget for OpenAI classification. Reaching a budget
limit returns partial progress rather than repeating paid operations.

Embeddings remain a deliberately deferred optional extension pending
a real multilingual quality/cost evaluation. Existing deterministic
grouping and model labels do not require a separate embedding model.
Real-model acceptance, dependency pinning, independent security review
and full regression on the final revision remain open.


## Eighth increment: cross-cutting hardening and acceptance preparation

The seventh increment passed Tests 47211399333 and Container smoke
47211399450. Aggregate queries now check coverage and actual observation
counts within the same read transaction, HTTP validation errors are
sanitized, and CLI reports/classification respect manual reviews.
The Linux Python 3.13 container runtime is constrained to the resolved
versions in successful CI, with its base digest pinned. The pinned
container smoke passed run 47213462825.

The synthetic provider evaluation suite is opt-in and defaults to dry-run.
It shares the cloud ledger and an explicit run budget, exercises both
chat and multilabel classification, and records timing and quality
metrics without real corporate data. Provider outputs with refusal
mixed into text are rejected. The acceptance checklist and residual
risks are documented in [platform acceptance](aceptacion-plataforma.md).
No actual inference or live Search Console acceptance has been performed.
The final revision still requires its own CI verification.


## Ninth increment and integration preparation

The final implementation head 42316eeb5c23b867e22e5fe615feff3aaf81a74a
passed Tests 47214392924 and Container smoke 47214392921.
Codex's validation on Windows and WSL produced a bounded corrective commit
47127ce6f00f80b2ebd336b8fe6dd44680f1e3cf (LF scripts, browser detection,
patched Debian 13 runtime). All four CI jobs passed again. The reported
local measurements and unresolved security findings are retained in
[acceptance](aceptacion-plataforma.md), without private paths or raw data.
The closing documentation consolidates operator setup, credential
boundaries, API routes, maintenance and the roadmap. The native example
defaults to zero paid budget, and the disabled AI usage endpoint explicitly
returns null. Integration is for an internal preview only, not a production
certification. Real provider, Search Console, security and license gates
remain open.
