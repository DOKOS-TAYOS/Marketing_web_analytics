# Compositional analytics development plan

Status: incremental development. The new internal foundation is not enabled
in the existing chatbot or exposed through a new HTTP endpoint.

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

## Current increment: 4.2 (typed intent and compiler)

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
| rank | page, query | clicks or impressions | explicit limit and optional offset |
| series | day | clicks or impressions | explicit limit and optional offset |
| total | page | clicks or impressions | none |

A population is a union of one to eight conjunctions (`any_of`); an empty
clause `{}` explicitly selects the observed universe. Each clause may specify
`url_all`, `url_none`, `exact_keys`, `exclude_keys`, `min_clicks`,
`max_clicks` and `min_impressions`. Literal URL filters are not semantic
topic classifiers. Exact keys are not normalized by the plan and match the
server-selected raw/logical representation. An empty exact-key array selects
nothing. All predicates are applied before counting, aggregation or ranking.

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
work. No model is yet connected. Graph operations, date resolution,
conversational handles and semantic topics are explicitly deferred to the
following increments. The next foundational increment is graph and redirect
operations (4.3).

## Verification

From the repository root with Python 3.11 or later:

```sh
python -m unittest discover -s tests -p test_populations.py -v
python -m unittest discover -s tests -p test_cohorts.py -v
python -m unittest discover -s tests -p test_analytical_plan.py -v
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

Do not enable the replacement automatically on merge of foundational modules.
Require a separately reviewed integration, compatible request/result contracts,
passing native CI, paired held-out benchmark evidence and an explicit rollback
path. Keep the existing provider budget and privacy gates unchanged.
