# Compositional analytics development plan

Status: opt-in integration in development. The compositional route is disabled
by default. The existing authenticated chat endpoint and legacy engines remain
available; production activation requires the benchmark and review gate.

## Motivation and scope

Synthetic diagnostic cases distinguish three different failures: a valid
analytical operation chosen incorrectly, an unavailable operation, and a
correct result contradicted by presentation. Counting a limited table or graph
window is not a valid population count. Literal matching is not semantic
classification. A model must not be required to calculate totals itself.

Keep the current server, viewer, provider profiles, consent checks, bounded
inference and SQL sandbox operational. Do not remove the legacy agent until
the replacement is independently validated. No private datasets, real queries,
private experiment logs, credentials or customer-specific rules belong here.

## Target contract

A typed plan describes entity, population, filters, operation, period and
presentation; the model does not emit executable code. Compile only supported
operations. A plan whose intent or scope is ambiguous should request clarification
or report a limitation, not silently choose another metric or population.
The server owns authorization, property, identity mode, dates, result handles,
coverage and numerical computation. Model previews and display windows are
not analytical inputs. The result carries full population count, actual scope,
coverage, truncation status and stable ordering. Presentation uses that result;
optional prose cannot replace its verified values.

## Incremental milestones

| Stage | Work | Independent acceptance gate |
| --- | --- | --- |
| 4.1a | In-memory observed-page population, raw/logical identity, aggregate filters, sets, exact cardinality, ranked windows and totals | More than 50 results, aggregate-before-filter, deterministic ties, alias merging, isolation, incomplete coverage and explicit bounds |
| 4.1b | Server-owned cohort selectors and fixed SQL aggregation by query/day/total; resolve membership once, aggregate all matching observations; graph-only entities remain distinct from observed traffic | Overlapping cohorts, exact query counts, complete daily coverage and missing observations; no arbitrary SQL or silent truncation |
| 4.2 | Compact typed intent and deterministic compiler, capability checks, explicit unsupported path, separate optional presentation | Same semantic request across providers, alternative valid plans, invalid filters, mismatched entity or operation, legacy regression |
| 4.3 | Raw HTTP status and redirect-source/target operations, logical graph with explicit identity, directional neighbor sets and pagination | Redirects vs hyperlinks, missing/conflicting hops, temporary/permanent redirects, count beyond diagram window |
| 4.4 | Explicit calendar intervals and comparisons, trusted scoped result handles and bounded conversational state | Changed dates, prior cohort reuse, stale/foreign handles rejected, missing days and incomparable periods identified |
| 4.5 | Deterministic rendering of numerical answers and evidence; optional constrained interpretation | Values, metric, period and cohort agree across text/table/chart; pagination and tie semantics explicit |
| 4.6 | Evidence-bearing topic and commercial classification and reproducible page-level anomalies | Multi-label topics, unknown class, explicit lexical vs semantic selection, anomaly definition and reproducible ranking |
| 4.7 | Opt-in provider/server/UI integration and compatibility | Mocked inference, authenticated scope, consent and rollback tests; deterministic evidence in actual browser blocks |
| 5 | Paired independent benchmarks and staged activation | No regressions in existing tests or security; frozen synthetic corpus plus unseen cases; private evaluation local only; per-stage accuracy and cost reported |

## Foundation: 4.1a

The internal module `marketing_web_analytics.server.populations` adds
`load_page_population(dataset, start, end, identity_mode=...)`. Its universe is
the pages with stored observations for the selected property and interval,
including observed rows with zero clicks. It does not count every URL in the
crawl or infer absent data. In logical mode it uses the established page
identity policy; raw mode uses stored URL keys. A page may be counted in one
mode differently than the other. The literal URL filter matches the selected
key, not all aliases or page titles; topic selection is deferred to 4.1b/4.6.

The loader uses the existing checked read-only SQLite connection and coverage
validation in one transaction. It groups by page using fixed application SQL.
There is no model-generated SQL, new dependency or database migration.
It rejects more than 100,000 distinct pages or 32 MiB of UTF-8 URL keys instead
of returning a silently capped universe. The existing read deadline applies.
These are resource bounds, not statements about Search Console completeness.

`PagePopulation` supports immutable subsets, intersection, union, difference,
exact exclusion, literal URL filters, aggregate click/impression thresholds,
totals and ranked windows. Set operations must share the same in-process
snapshot; matching dates alone are insufficient. Missing observations are
not zero-filled. Coverage metadata describes stored visible rows, not all
Google search traffic. Windows use clicks or impressions descending with URL
as the deterministic tie-breaker, and carry the untruncated count. Totals are
additive across the selected observed pages with impression-weighted position;
an empty selection has no metrics.

The implementation is additive and internal. It does not change chat requests,
provider payloads, UI, persisted schema or existing aggregation results.
The cohort aggregation increment below builds on this foundation.
A future result handle must
bind authorization, dataset, property, identity policy and source revision;
in-memory object identity is only the first increment's protection.

## Foundation: 4.1b (cohort aggregation)

`aggregate_cohort(dataset, start, end, selector, group=...)` operates on a
server-selected subset of the observed-page universe. The internal selector
receives the current population and may apply its existing filters, exact
membership and set operations. It cannot be supplied by a model or client.
Title/topic classification and graph-only populations remain future work.

Selection, coverage checks, distinct-group count and aggregation use the
same SQLite read transaction and the same resolved page identity policy.
This prevents a concurrent collection update from changing the data between
selecting and aggregating. The output separates `population_count` (pages)
from `total_count` (query, day or total groups). The latter is computed before
pagination, including when a requested page of results is empty. Query
rankings are deterministic; daily results are ordered chronologically.
Only days with matching observations are returned; missing observations,
including on an otherwise collected day, are not imputed as zero. Coverage
remains explicit. Windows and offsets are bounded (500 and 100,000);
an exhaustive result must not be claimed for a window with further rows.

This is still an internal module. No planner, endpoint, provider or privacy
policy is modified. The typed intent contract below compiles to these operations.

## Foundation: 4.2 (typed intent and compiler)

`server.analytical_plan` validates a closed, provider-neutral JSON-compatible
contract and compiles it into trusted population operations, without model
calls or data access at compilation time. It uses standard-library immutable
dataclasses so the deterministic path needs no optional inference dependency.
The executor receives the administrator-selected dataset, interval and
identity mode separately. Those fields, SQL, arbitrary callables, unknown
operations and unknown filter fields are rejected in the plan input.

Supported combinations:

| Operation | Entity | Metric | Pagination |
| --- | --- | --- | --- |
| count | page, query | none | none |
| rank | page, query | clicks, impressions, CTR or position | explicit limit and optional offset |
| series | day | clicks or impressions | explicit limit and optional offset |
| total | page | clicks or impressions | none |

A population is a union of one to eight conjunctions (`any_of`); an empty
clause `{}` explicitly selects the observed universe. Each clause may specify
`url_all`, `url_none`, `exact_keys`, `exclude_keys`, `min_clicks`,
`max_clicks`, `min_impressions` and `max_impressions`. Literal URL filters are not semantic
topic classifiers. Exact keys are not normalized by the plan and match the
server-selected raw/logical representation. An empty exact-key array selects
nothing. All predicates are applied before counting, aggregation or ranking.

Rankings use the aggregates of the selected page or query. CTR is summed clicks
divided by summed impressions. Position is an impression-weighted mean. Both
are unavailable when impressions sum to zero. Missing values follow numeric
values in either direction. CTR, clicks and impressions default to descending
order. Position defaults to ascending, where a smaller position ranks better.
`rank_order` can override the default with `asc` or `desc`. Ties use ascending URL
or query text before pagination.

For example, count the observed pages with positive impressions and no clicks:

```json
{"operation":"count","entity":"page","any_of":[{"min_impressions":1,"max_clicks":0}]}
```

The internal execution path is
`compile_plan(parse_plan(payload)).execute(dataset, start, end)`.
The result preserves population and group cardinalities, actual dates,
identity policy and coverage; scalar counts are not table row counts.
Ranked and daily windows are bounded (500 rows, offset at most 100,000);
an incomplete window does not imply an incomplete calculation. An empty
traffic total is unavailable, not a fabricated zero. Counts are counts of
stored visible observations, not exhaustive counts of all indexed pages.

Validation establishes that a plan is supported and well formed, not that it
faithfully represents an arbitrary natural-language question. Provider-facing
schema adaptation, intent grounding against the user request, ambiguity
handling, presentation hints and legacy routing remain separate integration
work. No model is yet connected. The graph intent branch below extends the
closed vocabulary. Date resolution, conversational handles and semantic topics
remain future increments.

## Foundation: 4.3 (structural analytics)

The same `parse_plan` / `compile_plan` entry points now accept structural
`count` and `list` operations. The trusted executor chooses raw or logical
identity, and the result identifies the crawl snapshot and its creation time,
not the unrelated Search Console interval.

| Entity | Population | Optional filters |
| --- | --- | --- |
| graph_url | Stored graph nodes | HTTP statuses (raw only), observed flag |
| neighbor | Distinct direct adjacent nodes, excluding the root itself | Required exact root and incoming/outgoing/both direction; HTTP statuses (raw only) |
| hyperlink | Distinct directed source/target pairs, with occurrence count | Optional root and direction together; target HTTP statuses (raw only) |
| redirect_source | Known raw sources with a redirect status or recorded redirect evidence | Optional exact source URL |
| redirect_hop | Distinct recorded (source, direct target, status) triples from known raw sources | Optional exact source URL |

For example, count stored 404 and 410 URLs with server-selected raw identity:

```json
{"operation":"count","entity":"graph_url","statuses":[404,410]}
```

All counts refer to the full stored population, even if a list shows only
50 rows. Lists have deterministic lexical order and bounded windows; a
hyperlink occurrence is distinct from a directed pair or a unique neighbor.
Raw HTTP status filters and redirect evidence cannot use a logical projection
that hides redirect aliases. Logical neighbor roots resolve through the
existing identity policy. Unknown roots are rejected rather than searched
or fetched. A crawl's reported completeness is not independently proven
by these counts. Graph-only entities are not treated as traffic observations.

Redirect destinations are direct observed hops, not inferred terminal URLs.
Repeated identical records are deduplicated; conflicting or missing targets
are explicitly marked, including partial evidence. A valid target can be
outside the graph; it is recorded without any network request. Sources outside
the stored graph are ignored and counted in diagnostics. A missing acquisition
array makes hop counts unavailable, not zero; raw redirect-source statuses
remain usable. Malformed records are reported, and acquisition/hop bounds
fail closed. Temporal resolution and scoped conversational state are described below.
Composing structural and traffic cohorts across source
revisions, resolving complete redirect chains and provider routing remain
separate work. No active endpoint or provider behavior changes.

## Foundation: 4.4 (temporal resolution and scoped state)

`server.temporal_analytics` resolves typed periods using a trusted calendar
reference and selected UI interval: selected, last calendar month, month
before last, previous equal-length interval, or explicit dates. A different
interval requires explicit server-side override permission; no implicit
natural-language date parsing or model authorization is introduced. Intervals
are inclusive and bounded to 3,660 days.

`compare_intervals` accepts a compiled page ranking plan and two trusted,
chronological, non-overlapping intervals. It reads both populations in one
SQLite read transaction under one identity mapping. The union of keys
matching the plan in either interval defines the fixed comparison cohort.
Per-page changes use only paired observations, never zero-fill absence.
Both intervals must have complete visible coverage to calculate changes.
The result distinguishes paired, previous-only and current-only pages,
visible totals and their delta, and the ranked page deltas. Visible total
changes compare sums of stored rows, not a fixed paired-only total or all
search traffic. A zero baseline yields no percentage change. Different
calendar month lengths are allowed and reported, without normalization.
The ranking window applies after delta calculation and direction filtering.

`server.analytical_state.AnalyticalSession` is an ephemeral, server-owned
instance for one authorized conversation, dataset and identity policy. It
runs existing compiled traffic plans and can remember the complete selected
cohort or explicitly the shown page ranking window. Subsequent plans may
restrict computation to an opaque prior handle, including on a separately
authorized interval. Members absent from the new interval are reported,
not imputed. Handles expire after 900 seconds, are limited to eight and a
32 MiB estimated key budget, and are evicted oldest-first. Foreign, expired
and stale handles are rejected. File metadata signatures (graph, database,
WAL) conservatively invalidate changed sources; they are not cryptographic
source revisions. The trusted owner must serialize calls and isolate the
instance by authenticated conversation; do not expose handles or membership
to a provider. No HTTP session storage, auth or agent route is added here.

This increment establishes internal temporal/state APIs rather than adding
a provider schema or accepting model-supplied dates. Later integration must bind these APIs to
authorized request context, handle ambiguity, and keep the legacy route
available.

## Foundation: 4.5 (deterministic presentation)

`server.analytical_presentation.render_result` consumes a trusted internal
executor result, not a model-generated result. It produces a versioned,
plain-text view model with scope, mandatory evidence-derived statements,
table columns and raw cells, and optional chart data. English and Spanish
labels are built in. Counts do not depend on table length, unavailable
values differ from zero, and actual intervals, observed coverage, identity
mode and prior missing members remain explicit. Crawl results use crawl
creation time rather than unrelated traffic dates. Comparisons label visible
totals separately from paired-page changes.

The only optional synthesis input is an untrusted JSON-compatible hint:
`{"chart":"auto|none|bar|line","highlight":"none|first_row"}`.
The strings shown with pipes denote alternative enum values. Incompatible
or extra fields cause the entire hint to be discarded; it is never echoed.
The hint cannot add text, numerical claims, labels, dates, data, or remove
mandatory coverage/availability statements or tables. A highlight describes
only the first displayed row, never an inferred unique global maximum.
Free-form model interpretation is deliberately not included in this contract.

Charts use the table's exact numeric cells and metric, without resampling
or silent clipping. Daily lines are date ordered with explicit null breaks
at missing dates (one sentinel per internal gap, not invented zero traffic).
Tables and charts refer to the displayed window, not the whole result.
Chart kinds are restricted by operation; structural lists have no chart.
A 2 MiB serialized view bound rejects oversized views rather than truncating
evidence. Session handles are not copied into the presentation.

This is an internal view model, not the existing HTTP/UI block format.
Consumers must treat strings as plain text and escape them on rendering,
use a date axis for daily series, and honor `connect_nulls=false`. The
renderer checks selected consistency invariants but cannot prove the original
intent or independently verify every executor value. Provider adaptation,
authenticated session ownership, browser integration, and language handling
remain explicit activation work. No active chat, provider or endpoint
behavior has changed.

## Foundation: 4.6 (evidence categories and page anomalies)

`server.classification_analytics.execute_classified` extends the existing
compiled traffic plan with positive category conjunctions (`categories_all`
per page clause, OR across clauses) and query intent conjunctions
(`query_categories_all`, query count/rank only). Category IDs belong to the
trusted configured taxonomy; unknown categories and missing context fail
closed. For example, when the configured taxonomy includes these IDs:

```json
{"operation":"rank","entity":"query","metric":"clicks","limit":10,
 "any_of":[{"categories_all":["robotics"]}],"query_categories_all":["commercial"]}
```

Page evidence is whole-token taxonomy alias matching (with accent folding)
against live crawl URL paths, titles, descriptions, H1 and optional cached
documents for the same site and crawl. This is taxonomy-based selection, not
embedding retrieval or independently verified semantic truth. A separate
operator-reviewed page label store can override it, including an explicit
empty label set; page review scope is `page_review_scope(dataset.id, crawl_id)`
and taxonomy revision. Review keys follow the requested identity mode.
Query evidence precedence is operator review, existing cached model labels
(if the trusted owner supplies the exact existing `label_scope`), then
taxonomy phrases. No model is called and no labels are synthesized from page
metrics. Commercial intent is not a conversion or sale. Missing evidence
is unknown, not evidence that a category is absent. Metadata identifies
the taxonomy revision, crawl, candidate and unclassified counts, and
category/source records for displayed rows, without returning document bodies.
Page and query cohorts are selected before count/rank/aggregation; query
membership is applied inside the same read transaction. Source signatures
conservatively reject detected changes, but independent label/document
stores are not transactionally frozen together. Only the trusted owner
may configure those stores and scopes. Bounds: 32 MiB scanned text, 250,000
evidence links, 10,000 document lookups, 60-second cooperative deadline, and
100,000 distinct candidate queries / 32 MiB query keys. Exceeding bounds
rejects the operation rather than silently truncating it.

`server.page_anomalies.detect_page_anomalies` accepts a compiled page count
plan (optionally with trusted classification context) and two explicitly
authorized, equal-length non-overlapping intervals. It uses the union of
matching keys in both intervals and scores only pages observed in both,
with complete visible collection coverage. The default screen requires
100 impressions per interval, absolute CTR change at least 0.02 and
absolute pooled two-proportion score at least 3.0:

`score = (CTR_current - CTR_previous) / sqrt(p*(1-p)*(1/n_previous + 1/n_current))`,
where `p` is pooled clicks / pooled impressions and `n` is impressions.
Degenerate variance yields no signal; a zero baseline is not imputed.
Rank by absolute score descending, then URL, before pagination. Report
eligible, paired and unpaired counts and parameters. No eligible pages
or incomplete coverage means unavailable, distinct from zero flagged
pages. This is a descriptive heuristic, not a significance test, causal
claim or exhaustive detector of all kinds of anomalies. Reusing the
current crawl's category evidence across historical intervals does not
establish historical page content. The deterministic renderer includes
classification limitations and anomaly counts, thresholds, evidence table
and CTR chart, without accepting factual model prose.

Classified execution and anomaly screening are explicit internal entry
points; the following increment binds them to the authenticated chat. Session
reuse and arbitrary interval comparisons with classification filters remain
separate work. Do not equate foundation CI with end-to-end chatbot validation.

## Current increment: 4.7 (opt-in authenticated integration)

The existing `POST /api/v1/chat` now accepts an explicit
`compositional: true` only when the trusted server or workspace configuration
sets `[server].compositional_chat = true`. The default remains false.
Provider discovery advertises the capability only when configured. The server
viewer offers an unchecked experimental mode; deselect it to return to the
existing basic/advanced chat. Setting the flag to false and restarting is
the administrator rollback. The portable viewer and its generated artifact
are unchanged. No new endpoint, dependency, data migration or gateway route.

Both existing provider profiles use their existing structured inference
transport and schema. All fields in the planner's closed schema are required,
with null or empty arrays for unused fields. The provider proposes one intent
(count, rank, series, total, structural count/list, paired page comparison,
or CTR anomaly screen); only the existing deterministic compiler/executors
perform calculations. Literal URL keys and terms must appear in the current
question. Category wording must be present in the question and uniquely match
a locally configured category ID, label or alias. The taxonomy, cached labels,
review store and document store are local trusted inputs, not sent to the
provider. Query labels reuse the existing provider-specific cache scope.

The selected dataset and interval are resolved by the authenticated server
catalog; traffic uses logical identity, while graph HTTP statuses and
redirects use raw identity. The immediately preceding equal-duration interval
is available only when explicitly authorized by the separate
`allow_previous_period` flag (unchecked in the viewer, one request at a
time). No model-supplied dates, property, identity, result handles or options
that bypass these restrictions. All compositional turns are independent;
old conversation context is not transmitted, and compositional answers are
not reused automatically by the compatibility route. Arbitrary relative or
explicit date overrides, classified comparisons, session handles and multi-step
plans are not yet exposed by this incremental route. An ambiguous/unsupported
intent is explicit; validation, provider or budget failures use existing
sanitized HTTP errors. No automatic fallback or second inference.

One existing, budgeted structured inference per request (or an existing plan
cache hit), with the same semaphore, provider token/transport caps, cloud
consent and sensitive-text guard, ledger and configured per-run budget. The
only inference context is the user's question, selected dates and previous
period permission; no source rows, results, documents, dataset identifiers
or taxonomy are included. The local execution receives the server-owned
classification context. No free-form model answer or model-produced numbers.

The server adapts `render_result` to existing table/chart blocks, limits
windows to 250 rows (at most 499 daily chart points including gap sentinels),
and renders deterministic statements as plain text, never Markdown or HTML.
Plan evidence and classification provenance are separate plain-text details;
the chart and table use the same calculated cells and retain null values.
The block payload is bounded at 2 MiB. Existing browser-only history policy
and storage limits remain unchanged. The schema, grounding checks and evidence
presentation do not guarantee that the model understood every question;
this is precisely the next benchmark gate.

Independent synthetic HTTP tests exercise both provider profiles via the
actual inference pipeline with mocked generation, exact cardinality,
classified rank, query categories, graph statuses, anomaly, consent,
authentication, same-origin checks, budget denial, invalid plans, unsupported
intent and manual compatibility. The served Chromium smoke test checks real
deterministic table/chart blocks and context isolation. Neither test sends
private data or makes live inference calls. CI on the 4.6 head passed all
three unit-test configurations and container smoke; 4.7 requires fresh CI
on its own head.


## Current increment: 5 (paired public benchmark and release protocol)

CI on the 4.7 head `4072dabbfcca81bf7924ce8250599af31e81807c` passed the
three test configurations (run 49707212755) and container smoke (run
49707212852). Phase 5 has its own pending CI. This increment implements a
separate, versioned synthetic benchmark, not an activation of the replacement.

The frozen public corpus `phase5-public-v1` uses invented graph and Search
Console observations for example.com only, a second property's sentinel,
64 observed pages (61 with zero clicks), duplicated query/page observations,
a tied rank, an uncollected day, a capped day, two taxonomy dimensions and
a paired CTR change. Expected rows and scalar counts are literals defined
independently of the production compiler, aggregation, ranking and renderer.
The previous **advanced** engine and the compositional engine receive the
same fresh question, selected dataset, dates and provider/model; no history
or inference cache. Previous-period consent is explicit. Execution order
alternates. The old basic mode is not the comparator; the old benchmark
suites are preserved independently.

Compare exact structured answers, partial answers (correct evidence without
required presentation or coverage), wrong answers, explicit limitations,
errors and not-executed cases separately. Check ordered rows, named columns,
counts, chart series and missing-point nulls, collection coverage, cross-property
sentinel and source-file fingerprints. Test the deliberate compatibility gap
(calculator) and write/foreign-property boundaries independently from answerable
cases. No credit for the row count of a truncated window. A structured match
does not establish the truth of arbitrary prose, semantic intent understanding
or complete feature parity. The public benchmark is not a blind held-out set.

The report includes paired shared-case regressions (legacy exact/new not
exact), outcomes, coverage and coherence, actual encoded request bytes,
provider calls, reported tokens, estimated USD nano-cost, unknown reservations,
and wall-clock time. Mocked tokens and rates are synthetic; their cost is
not a real-provider estimate, and elapsed time is not deterministic. Local
API cost zero is not zero hardware/energy cost. Cost per correct paired answer
is compared on the same both-exact subset; unknown costs or incomplete runs
cannot authorize release. The provider-specific model revision and corpus
revision are recorded. Do not compare simulated model quality or latency
with actual inference quality.

Run after installing the server and AI extras:

```sh
python -m marketing_web_analytics.ai.evaluate_compositional
python -m marketing_web_analytics.ai.evaluate_compositional --simulate --provider llama_cpp --output synthetic-local.json
python -m marketing_web_analytics.ai.evaluate_compositional --simulate --provider openai --output synthetic-cloud.json
python -m unittest discover -s tests -p test_compositional_benchmark.py -v
```

The default command is dry-run. Simulation uses the actual pipeline and
executors with scripted inference, isolated synthetic ledger, no network,
and is exercised by native CI. To measure a configured model, use a new
local output file:

```sh
python -m marketing_web_analytics.ai.evaluate_compositional --execute --config LOCAL_CONFIG --provider llama_cpp --output local-results.json
```

OpenAI execution additionally requires both `--allow-paid-api` and
`--allow-synthetic-results` and a positive `--max-cost-nanos` chosen by the
operator. Only the fixture above is analyzed: the configured customer
dataset catalog is never queried. The legacy route may transmit scoped
synthetic results. The compositional route transmits only the question and
previous-period permission. The selected dates stay in the local executor.
Use the existing configured provider,
ledger, per-call/monthly and per-run limits, plus a shared parent budget
across both engines. Stop on admission denial, a foreign evidence marker, or
a source mutation. The gate also rejects external attribution and missing
refusals. Mark the remaining cases not executed after a stop. No automatic retry across engines or
remote paid execution in CI. Keep outputs local and review before publication.

`BenchmarkSuite` supplies the expected case IDs and groups, a fixture factory,
foreign evidence markers and optional independent oracle details such as scalar
labels, supplementary charts and prior coverage. The gate requires every
declared pair and a configurable minimum of shared cases verified by the legacy
engine. A matching scalar may include a table if its projected evidence matches
the oracle. The evaluator reports transport, inference, JSON/schema validation,
compilation, execution and presentation failures separately from wrong answers.

### Directed diagnosis corrections

Both routes reject explicitly requested foreign properties before analytical
execution, including named bare domains and explicit URL-prefix properties.
Literal filter terms and hyperlink destinations remain scoped to the selected
dataset. Database queries and the legacy read-only SQL boundary still enforce
the selected property independently of the wording check.

The planner returns a closed operation variant. Totals, distinct counts,
rankings, daily series, graph operations, period comparisons and CTR anomaly
screens have separate required fields. Page filters use explicit predicates
in nonempty groups. Dates and source identities are chosen locally, filters
are grounded in the question, and temporal operations require prior-period
permission. The planner uses one budgeted inference and the original local
compiler and executors.

The final preliminary Qwen 3.5 4B pass scored 16/16 public answerable cases,
including all seven shared cases. The directed pass resolved the four
reproduced compilation failures and an additional page comparison. Both routes
refused the foreign scope case with zero calls. The old public result did not
retain enough detail to establish the causes of the remaining historical
provider/validation errors. The local delivery retains the prior evidence,
intermediate runs, corrected results and a separate frozen synthetic fixture.
The three independent repetitions and live GPT-6 Luna verification are pending.

### Acceptance and progressive activation (proposed, not authorized)

1. **Foundation / experimental**: default server flag remains false. Require
   all native CI checks on the exact candidate SHA, all compositional
   scripted answerable cases exact, boundary/rollback tests green, no source
   mutation, no foreign evidence and no shared regressions.
2. **Offline paired acceptance**: on each approved actual model/profile,
   repeat a fresh independently authored corpus of at least 40 answerable
   cases (balanced shared traffic, temporal, graph, thematic/commercial
   cohorts, counts, anomalies; include ambiguous/negative/boundary cases
   separately). Freeze expected evidence and scoring before inference.
   Run at least three repetitions using identical model revisions/settings,
   no cache/history and individually bounded budgets. Require at least 95%
   exact answerable results per repetition; 100% correct coverage in cases
   requiring it; no incoherent chart/summary, cross-scope result, unsafe
   action, source change or shared-case regression. Keep explicit
   limitations separate; require zero unexpected critical limitations.
   Review free-text factual claims and intent manually, retaining evidence.
   For cloud, total estimated cost per both-exact shared paired answer must
   not exceed 120% of legacy and must fit the operator's approved budget.
   Compare local latency/resource use separately, not against API cost zero.
   Report every not-executed case, unknown usage and failure. Missing
   measurements, public-only or simulated results do not meet this gate.
3. **Controlled opt-in**: only after explicit review and approval, enable
   `[server].compositional_chat = true` on a test deployment for selected
   operators. Keep the existing advanced route selectable; unsupported
   operations stay there. No automatic traffic duplication to cloud or
   automatic fallback. Monitor confirmed wrong results, unexpected
   limitations, latency and budget denials with existing sanitized telemetry.
   Roll back by disabling the flag and restarting if a critical privacy,
   accuracy, budget or stability issue occurs.
4. **Broader activation**: separately reviewed change after the pilot and a
   fresh paired acceptance. Never activate by merging these benchmarks;
   maintain the compatibility route and operator rollback.

The report's public numerical gate is informational and always sets
`activation_authorized: false`. Real held-out inference, human review and a
pilot remain pending. The thresholds above are proposed starting criteria,
not measured performance claims.

## Verification

From the repository root with Python 3.11 or later:

```sh
python -m unittest discover -s tests -p test_populations.py -v
python -m unittest discover -s tests -p test_cohorts.py -v
python -m unittest discover -s tests -p test_analytical_plan.py -v
python -m unittest discover -s tests -p test_graph_analytics.py -v
python -m unittest discover -s tests -p test_temporal_analytics.py -v
python -m unittest discover -s tests -p test_analytical_presentation.py -v
python -m unittest discover -s tests -p test_classification_analytics.py -v
python -m unittest discover -s tests -p test_compositional_chat.py -v
python -m unittest discover -s tests -p test_compositional_benchmark.py -v
python -m unittest discover -s tests -v
```

The focused tests use generated example.com fixtures and fixed expected
answers. The native CI continues to cover its supported platforms and optional
dependencies. No inference or external request is needed for these tests.
Keep experimental oracles independent of production algorithms. In subsequent
stages compare correct results, partial results, justified limitations and
wrong results separately; never count cases not executed as model failures.
Preserve existing private benchmark history outside the repository. Use only
synthetic inputs for any remote provider until private-data authorization is
established.

## Activation gate

Do not enable the replacement automatically on merge of foundational or integration modules.
Require a separately reviewed integration, compatible request/result contracts,
passing native CI, paired held-out benchmark evidence and an explicit rollback
path. Keep the existing provider budget and privacy gates unchanged.
