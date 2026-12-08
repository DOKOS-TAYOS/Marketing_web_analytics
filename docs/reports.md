# Historical and portable reports

These commands are offline, require no credentials and operate on validated graph v1 snapshots and optionally an application-produced analytics database. Keep outputs private. They do not trigger crawling or Search Console collection.

## Snapshot comparison

```sh
marketing-web-analytics compare-graphs data/crawl-before.json data/crawl-after.json --output data/comparison-week.json
```

Supply the baseline first and comparison second; the operator determines chronology (snapshot creation time may be import/export time, not acquisition time). Distinct crawl IDs, the same seed URL, exact host set, declared source identity and recorded route scope are required. CrawlSEO snapshots must have the same upstream commit and site ID. Missing route provenance on both sides is explicitly marked unknown; different recorded request limits are reported, not equated. There is no cross-crawler identity reconciliation.

The JSON report has version 1 and includes both snapshot contexts, counts of unchanged and changed nodes/edges, changed observation/status/depth states and metadata differences between two observed pages, and real edge multiplicities. An absent node/edge is null in that snapshot, not a deletion from the site. Even two exhausted frontiers need not imply equivalent site coverage. Changes in BFS depth may reflect incomplete discovery. The comparison never reports missing observations as confirmed redirects, removals or ranking losses.

## Page export

```sh
marketing-web-analytics export-pages graph.json --output data/pages-structure.csv
marketing-web-analytics export-pages graph.json --format json --output data/pages-analytics.json --analytics-db analytics.sqlite --property sc-domain:example.com --start 2026-11-01 --end 2026-11-07
```

The optional four analytics arguments must be provided together. Exact page URL identity is used, including unmatched analytics-only rows. All graph nodes and all returned aggregated page rows are exported, not just viewer samples. No individual query strings are included. Structural fields include status, observation flag, hyperlink depth, metadata, distinct incoming/outgoing edge counts and review-signal categories. Analytics fields include clicks, impressions, CTR as a ratio, impression-weighted position and explicit row status. Missing metrics are null in JSON or empty in CSV; returned zeros remain zero. Analytics-only rows have unknown structural counts. The JSON retains daily visible-result coverage; CSV repeats property, interval, aggregation and collection/cap counts for each row. Neither represents total property traffic.

CSV uses UTF-8, quoted fields and an apostrophe prefix on potentially formula-like text. Import untrusted columns as text in spreadsheet software; use JSON for exact raw text identity without the spreadsheet-specific prefix. Both formats are private local outputs. Reports are written atomically with a 64 MiB output ceiling; oversized reports fail without replacing existing output. No automatic external database import is implied.

## Reproducible report directory

Use `report-bundle graph.json --output data/report-2026-11-07` with the same four optional analytics arguments and optional `--baseline previous.json`. One local database read supplies the page JSON, CSV and HTML; the directory contains graph.json, viewer.html, pages.csv, pages.json and optionally comparison.json. The original SQLite database and credentials are not copied. Query-level HTML data remains opt-in via --interactive-analytics. The completion manifest is written last and records SHA-256 hashes, artifact sizes, coverage, snapshot identity and whether query details were embedded. `verify-bundle data/report-2026-11-07` verifies the declared artifact bytes, not authenticity or site completeness. The destination must be a new directory; prior bundles are never overwritten. A failed operation cleans its own outputs where possible, and a hard interruption can leave an incomplete directory without a manifest. Keep bundles private; each artifact is limited to 128 MiB (report exports retain their 64 MiB cap).

For an operator-run weekly update: select an authorized historical final Search Console interval, inspect `plan-gsc`, collect missing/capped days with `collect-gsc --resume`, perform the restricted authorized pilot or import a completed CrawlSEO export, then run `report-bundle` with that snapshot and the previous compatible snapshot. Verify the manifest and archive the complete directory. Use explicit dates and paths; the CLI does not choose a site or property implicitly, delete old reports, start a scheduler or persist OAuth tokens. Offline bundle generation can be called from an approved OS scheduler once its input graph and database are available; unattended acquisition and retention still require a separately validated policy.

## Auditoría y actividad en los visores

La vista de auditoría incorpora el indicio «Aislada (incluidas redirecciones)».
Se agrupan todas las URL relacionadas por saltos HTTP observados, en ambas
direcciones, y se suman los pares de hipervínculos dirigidos de páginas distintas
que entran o salen de las URL del componente, sin contar las propias redirecciones
como hipervínculos. Los componentes incompletos no se clasifican como aislados.
En Páginas, las columnas de entrantes y salientes con redirecciones muestran
estos recuentos (asterisco si son parciales). No se deduplican páginas de origen
que enlazan a dos alias diferentes: se cuentan pares dirigidos distintos.

Las fechas de último clic, impresión y registro de consulta se calculan con las
filas visibles del intervalo aplicado, respetando el filtro de URL de consultas.
Clic e impresión requieren valores positivos; registro significa existencia de
una fila. Selecciona Todo para consultar el histórico recogido completo. Las
fechas ausentes no prueban tráfico cero; conserva la información de cobertura.
Los CSV/XLSX de Páginas y Consultas incluyen esas fechas y, en Páginas, el tamaño,
completitud y aislamiento del componente. Los informes JSON, PDF y Word del
visor incluyen recuentos estructurales, actividad observada y ejemplos acotados;
las tablas exportables conservan todas las filas seleccionadas. El HTML reutilizable incluye el mismo mapa jerárquico, auditoría y exportaciones que
el servidor. El HTML compacto generado por render-graph/report-bundle muestra
las aristas de redirección, los cuadrados de aislamiento, recuentos y fechas
en su mapa paginado, lista de páginas e inspector.

## Exportación CLI ampliada

`export-pages` (CSV/JSON) y los archivos pages.csv/pages.json de report-bundle
incluyen los recuentos con redirecciones, tamaño y completitud del componente,
indicador de aislamiento, destinos observados y fechas de último clic e impresión
positivos. El resumen JSON incorpora los recuentos del análisis de redirecciones
y URL sin actividad observada. Los campos estructurales de URL solo analíticas
son nulos; no se incluye texto de consultas.

Para exportar consultas agregadas explícitamente (datos sensibles):

```sh
marketing-web-analytics export-queries --analytics-db analytics.sqlite --property sc-domain:example.com --start 2026-11-01 --end 2026-11-07 --output queries.csv
```

Usa `--format json` para JSON. Incluye fecha del último registro, longitud de
consulta, URL con impresiones, clics, impresiones, CTR y posición ponderada,
además de propiedad, intervalo y cobertura. No incorpora filas individuales
página-consulta. El límite es 100.000 consultas y 64 MiB de salida. Las consultas
no se añaden automáticamente a report-bundle: se conserva el contrato de
privacidad, con HTML interactivo solo mediante --interactive-analytics.
