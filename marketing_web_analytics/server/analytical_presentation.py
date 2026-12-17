"""Deterministic plain-text, table and chart presentation of trusted results.

An optional untrusted hint can select a compatible chart or highlight. It
cannot provide prose, values, labels, dates, rows, or alter the evidence.
This internal view model is not yet a browser or provider response contract.
"""

import json
import math
from datetime import date, timedelta
from typing import Literal

from .populations import MAX_WINDOW

Language = Literal["es", "en"]
MAX_VIEW_BYTES = 2 * 1024**2
_TRAFFIC = {
    ("count", "page"),
    ("count", "query"),
    ("rank", "page"),
    ("rank", "query"),
    ("series", "day"),
    ("total", "page"),
    ("compare", "page"),
    ("anomaly", "page"),
}
_GRAPH = {"graph_url", "neighbor", "hyperlink", "redirect_source", "redirect_hop"}
_LABELS = {
    "page": ("páginas observadas", "observed pages"),
    "query": ("consultas distintas", "distinct queries"),
    "day": ("días con observaciones", "days with observations"),
    "graph_url": ("URL del grafo", "graph URLs"),
    "neighbor": ("vecinos directos", "direct neighbors"),
    "hyperlink": ("pares de enlaces dirigidos", "directed hyperlink pairs"),
    "redirect_source": ("fuentes de redirección", "redirect sources"),
    "redirect_hop": ("saltos directos de redirección", "direct redirect hops"),
    "clicks": ("clics", "clicks"),
    "impressions": ("impresiones", "impressions"),
    "ctr": ("CTR (fracción)", "CTR (fraction)"),
    "position": ("posición ponderada", "weighted position"),
    "key": ("Clave", "Key"),
    "previous": ("Anterior", "Previous"),
    "current": ("Actual", "Current"),
    "delta": ("Diferencia", "Change"),
    "percent_change": ("Variación (%)", "Change (%)"),
    "previous_clicks": ("Clics anteriores", "Previous clicks"),
    "previous_impressions": ("Impresiones anteriores", "Previous impressions"),
    "current_clicks": ("Clics actuales", "Current clicks"),
    "current_impressions": ("Impresiones actuales", "Current impressions"),
    "previous_ctr": ("CTR anterior", "Previous CTR"),
    "current_ctr": ("CTR actual", "Current CTR"),
    "ctr_change": ("Diferencia de CTR", "CTR change"),
    "score": ("Puntuación descriptiva", "Descriptive score"),
    "status": ("Estado HTTP", "HTTP status"),
    "observed": ("Observada", "Observed"),
    "source": ("Origen", "Source"),
    "target": ("Destino", "Target"),
    "occurrences": ("Apariciones", "Occurrences"),
    "target_status": ("Estado del destino", "Target status"),
    "target_count": ("Destinos distintos", "Distinct targets"),
    "destination_state": ("Evidencia del destino", "Destination evidence"),
    "direct_target": ("Destino directo", "Direct target"),
    "target_in_graph": ("Destino en el grafo", "Target in graph"),
}
_GRAPH_FIELDS = {
    "graph_url": ("key", "status", "observed"),
    "neighbor": ("key", "status", "observed"),
    "hyperlink": ("source", "target", "occurrences", "target_status"),
    "redirect_source": (
        "key",
        "status",
        "target_count",
        "destination_state",
        "direct_target",
    ),
    "redirect_hop": ("source", "target", "status", "target_in_graph"),
}
_METRIC_FIELDS = ("key", "clicks", "impressions", "ctr", "position")
_COMPARISON_FIELDS = ("key", "previous", "current", "delta", "percent_change")


def _number(
    value: object, *, nullable: bool = False, signed: bool = False
) -> int | float | None:
    if value is None and nullable:
        return None
    if type(value) not in (int, float) or (
        type(value) is int and not -(2**53) + 1 <= value <= 2**53 - 1
    ):
        raise ValueError("Invalid presentation number")
    if not math.isfinite(value) or (not signed and value < 0):
        raise ValueError("Invalid presentation number")
    return value


def _count(value: object, *, nullable: bool = False) -> int | None:
    if value is None and nullable:
        return None
    if type(value) is not int or not 0 <= value <= 2**53 - 1:
        raise ValueError("Invalid presentation count")
    return value


def _day(value: object) -> date:
    if type(value) is not str:
        raise ValueError("Invalid presentation date")
    day = date.fromisoformat(value)
    if day.isoformat() != value:
        raise ValueError("Expected an ISO calendar date")
    return day


def _text(value: object) -> str:
    if type(value) is not str or len(value) > 8192:
        raise ValueError("Invalid presentation string")
    return value


def _interval(meta: dict) -> tuple[date, date, int, int, bool]:
    start, end = _day(meta["start"]), _day(meta["end"])
    days = _count(meta["requested_days"])
    coverage = meta["coverage"]
    if days != (end - start).days + 1 or days < 1 or type(coverage) is not list:
        raise ValueError("Inconsistent interval evidence")
    covered = set()
    exhausted = 0
    for row in coverage:
        day = _day(row["day"])
        if (
            day in covered
            or not start <= day <= end
            or row["status"] not in ("visible_exhausted", "row_cap")
        ):
            raise ValueError("Inconsistent coverage evidence")
        _count(row["row_count"])
        covered.add(day)
        exhausted += row["status"] == "visible_exhausted"
    complete = exhausted == days
    if meta["visible_coverage_complete"] is not complete:
        raise ValueError("Inconsistent coverage flag")
    return start, end, len(covered), days, complete


def _metrics(row: dict) -> None:
    clicks, impressions = _count(row["clicks"]), _count(row["impressions"])
    ctr = _number(row["ctr"], nullable=True)
    position = _number(row["position"], nullable=True)
    if (
        clicks > impressions
        or (impressions == 0 and (ctr is not None or position is not None))
        or (
            impressions > 0
            and (
                ctr is None
                or position is None
                or not math.isclose(ctr, clicks / impressions)
            )
        )
    ):
        raise ValueError("Inconsistent traffic metrics")


def _comparison_row(row: dict) -> None:
    old, new = _count(row["previous"]), _count(row["current"])
    delta = _number(row["delta"], signed=True)
    percent = _number(row["percent_change"], signed=True, nullable=True)
    if (
        delta != new - old
        or (old == 0 and percent is not None)
        or (
            old > 0
            and (
                percent is None or not math.isclose(percent, 100.0 * (new - old) / old)
            )
        )
    ):
        raise ValueError("Inconsistent comparison metrics")


def _hint(
    value: object, compatible: set[str], can_highlight: bool
) -> tuple[str, bool, str]:
    """Fail closed to the default view; never copy arbitrary hint fields."""
    if value is None:
        return "auto", False, "absent"
    if type(value) is dict and value.keys() <= {"chart", "highlight"}:
        chart, highlight = value.get("chart", "auto"), value.get("highlight", "none")
        if (
            type(chart) is str
            and chart in {"auto", "none"} | compatible
            and type(highlight) is str
            and highlight in ("none", "first_row")
            and (highlight == "none" or can_highlight)
        ):
            return chart, highlight == "first_row", "accepted"
    return "auto", False, "rejected"


def render_result(
    result: dict,
    *,
    language: Language = "es",
    hint: object = None,
) -> dict:
    """Render a trusted executor result without inference.

    Tables preserve evidence cells verbatim as plain data. Chart values and
    labels derive from the same cells; UI consumers must escape text, treat
    strings as text (never HTML/Markdown), and not connect missing points.
    A hint is untrusted; invalid hints are discarded without echoing them.
    This is not a validator of arbitrary model-provided evidence.
    """
    if (
        language not in ("es", "en")
        or type(result) is not dict
        or type(result.get("plan_version")) is not int
        or result["plan_version"] != 1
    ):
        raise ValueError("Unsupported analytical presentation contract")
    es = language == "es"

    def tr(spanish: str, english: str) -> str:
        return spanish if es else english

    def label(key: str) -> str:
        return _LABELS[key][0 if es else 1]

    def show(value: float | None) -> str:
        return tr("no disponible", "unavailable") if value is None else str(value)

    operation, entity = result["operation"], result["entity"]
    if type(operation) is not str or type(entity) is not str:
        raise ValueError("Invalid result operation")
    graph = entity in _GRAPH and operation in ("count", "list")
    comparison = operation == "compare" and entity == "page"
    anomaly = operation == "anomaly" and entity == "page"
    if not graph and (operation, entity) not in _TRAFFIC:
        raise ValueError("Unsupported result operation")
    mode = result["identity_mode"]
    if mode not in ("raw", "logical"):
        raise ValueError("Invalid result identity")
    metric = result.get("metric")
    if graph or operation == "count":
        if metric is not None:
            raise ValueError("Unexpected result metric")
    elif metric not in {
        "anomaly": ("ctr",),
        "rank": ("clicks", "impressions", "ctr", "position"),
    }.get(operation, ("clicks", "impressions")):
        raise ValueError("Invalid result metric")
    dataset = _text(result["dataset_id"])
    text = [
        tr("Dataset", "Dataset") + ": " + dataset,
        tr("Identidad", "Identity") + ": " + mode,
    ]
    scope = {"dataset_id": dataset, "identity_mode": mode}
    if metric is not None:
        text.append(tr("Métrica", "Metric") + ": " + label(metric))
    if graph:
        if result.get("scope_kind") != "crawl_snapshot":
            raise ValueError("Missing crawl scope")
        crawl = _text(result["crawl_id"])
        created = _text(result["created_at"])
        scope.update(scope_kind="crawl_snapshot", crawl_id=crawl, created_at=created)
        text.append(
            tr("Snapshot de rastreo", "Crawl snapshot")
            + ": "
            + crawl
            + " ("
            + created
            + ")"
        )
        if result["crawl_reported_complete"] is not True:
            text.append(
                tr(
                    "Cobertura del rastreo incompleta o desconocida.",
                    "Crawl coverage incomplete or unknown.",
                )
            )
        if result["root"] is not None:
            text.append(
                tr("URL de referencia", "Root URL") + ": " + _text(result["root"])
            )
        if result["direction"] is not None:
            text.append(
                tr("Dirección", "Direction") + ": " + _text(result["direction"])
            )
        if result["statuses"]:
            text.append(
                "HTTP: "
                + ", ".join(str(_count(status)) for status in result["statuses"])
            )
        observed = result["observed_filter"]
        if observed is not None:
            if type(observed) is not bool:
                raise ValueError("Invalid observation filter")
            text.append(
                tr("Solo URL observadas.", "Observed URLs only.")
                if observed
                else tr("Solo URL no observadas.", "Unobserved URLs only.")
            )
        scope.update(
            root=result["root"],
            direction=result["direction"],
            statuses=list(result["statuses"]),
            observed_filter=observed,
        )
        if result.get("redirect_diagnostics_available") is False:
            text.append(
                tr(
                    "Diagnósticos de redirección no disponibles.",
                    "Redirect diagnostics unavailable.",
                )
            )
        if result.get("invalid_redirect_records", 0):
            text.append(
                tr("Registros de redirección inválidos", "Invalid redirect records")
                + ": "
                + str(_count(result["invalid_redirect_records"]))
            )
        text.append(
            tr(
                "Recuento del snapshot almacenado, no de toda la web.",
                "Count of the stored snapshot, not the entire web.",
            )
        )
    else:
        periods = (
            [result["previous"], result["current"]]
            if comparison or anomaly
            else [result]
        )
        for index, meta in enumerate(periods):
            start, end, covered, days, complete = _interval(meta)
            name = (
                (tr("Anterior", "Previous") if index == 0 else tr("Actual", "Current"))
                if comparison or anomaly
                else tr("Periodo", "Period")
            )
            text.append(
                f"{name}: {start.isoformat()} / {end.isoformat()} ({covered}/{days} "
                + tr("días recogidos", "days collected")
                + ")."
            )
            if not complete:
                text.append(
                    tr(
                        "Cobertura visible incompleta: faltan días o hay límites de recogida.",
                        "Incomplete visible coverage: missing days or collection caps.",
                    )
                )
            if not (comparison or anomaly):
                scope.update(start=start.isoformat(), end=end.isoformat())
            else:
                scope["previous" if index == 0 else "current"] = {
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                }
        text.append(
            tr(
                "Métricas de observaciones visibles almacenadas, no de todo el tráfico de Google.",
                "Metrics of stored visible observations, not all Google traffic.",
            )
        )
        population = _count(result["population_count"])
        text.append(
            tr("Población de páginas", "Page population") + ": " + str(population)
        )
        if "prior_population_count" in result:
            prior_count = _count(result["prior_population_count"])
            missing = _count(result["prior_missing_count"])
            if missing > prior_count:
                raise ValueError("Inconsistent prior population")
            text.append(
                tr("Cohorte anterior", "Prior cohort")
                + f": {prior_count}; "
                + tr(
                    "sin observaciones en el intervalo",
                    "without observations in interval",
                )
                + f": {missing}."
            )

    total_count = _count(result["total_count"], nullable=graph or comparison or anomaly)
    rows = result.get("items", [])
    if (
        type(rows) is not list
        or len(rows) > MAX_WINDOW
        or any(type(row) is not dict for row in rows)
    ):
        raise ValueError("Invalid result window")
    columns: tuple[str, ...] = ()
    compatible: set[str] = set()
    summary = {"total_count": total_count}
    if not graph:
        summary["population_count"] = population
    window = None
    if operation == "count":
        value = _count(result["value"], nullable=graph)
        if value != total_count or rows:
            raise ValueError("Inconsistent count evidence")
        summary["value"] = value
        text.append(label(entity) + ": " + show(value))
    elif operation == "total":
        value = _count(result["value"], nullable=True)
        metrics = result["metrics"]
        if metrics is None:
            if value is not None or population != 0:
                raise ValueError("Inconsistent empty total")
        else:
            _metrics(metrics)
            if value != metrics[metric] or population == 0:
                raise ValueError("Inconsistent total evidence")
            rows = [metrics]
            columns = _METRIC_FIELDS
        summary["value"] = value
        text.append(tr("Total de ", "Total ") + label(metric) + ": " + show(value))
    elif anomaly:
        complete = all(_interval(meta)[4] for meta in periods)
        paired = _count(result["paired_count"])
        old_only = _count(result["previous_only_count"])
        new_only = _count(result["current_only_count"])
        eligible = _count(result["eligible_count"], nullable=True)
        if (
            paired + old_only + new_only != population
            or result["visible_coverage_complete"] is not complete
        ):
            raise ValueError("Inconsistent anomaly population")
        if (not complete and eligible is not None) or (
            complete and (eligible is None or eligible > paired)
        ):
            raise ValueError("Inconsistent anomaly eligibility")
        if (total_count is None) != (not eligible) or (
            total_count is not None and total_count > eligible
        ):
            raise ValueError("Inconsistent anomaly cardinality")
        parameters = result["parameters"]
        minimum = _count(parameters["min_impressions"])
        change_threshold = _number(parameters["min_abs_change"])
        score_threshold = _number(parameters["z_threshold"])
        if (
            minimum < 1
            or not 0 < change_threshold <= 1
            or not 0 < score_threshold <= 100
        ):
            raise ValueError("Invalid anomaly thresholds")
        columns = (
            "key",
            "previous_clicks",
            "previous_impressions",
            "current_clicks",
            "current_impressions",
            "previous_ctr",
            "current_ctr",
            "ctr_change",
            "score",
        )
        for row in rows:
            a, b, c, d = (_count(row[field]) for field in columns[1:5])
            if min(b, d) < minimum or a > b or c > d:
                raise ValueError("Invalid anomaly counts")
            old_ctr, new_ctr = a / b, c / d
            delta = new_ctr - old_ctr
            pooled = (a + c) / (b + d)
            variance = pooled * (1 - pooled) * (1 / b + 1 / d)
            if variance <= 0 or any(
                not math.isclose(_number(row[field], signed=True), value)
                for field, value in (
                    ("previous_ctr", old_ctr),
                    ("current_ctr", new_ctr),
                    ("ctr_change", delta),
                    ("score", delta / math.sqrt(variance)),
                )
            ):
                raise ValueError("Inconsistent anomaly score")
            if abs(delta) < change_threshold or abs(row["score"]) < score_threshold:
                raise ValueError("Anomaly below threshold")
        text.append(
            tr(
                "Señales descriptivas de cambio de CTR, no pruebas de significación ni causalidad.",
                "Descriptive CTR change signals, not significance tests or causal evidence.",
            )
        )
        text.append(
            tr("Páginas emparejadas", "Paired pages")
            + f": {paired}; "
            + tr("solo anterior", "previous only")
            + f": {old_only}; "
            + tr("solo actual", "current only")
            + f": {new_only}; "
            + tr("elegibles", "eligible")
            + f": {show(eligible)}."
        )
        text.append(
            tr("Impresiones mínimas por intervalo", "Minimum impressions per interval")
            + f": {minimum}; "
            + tr("cambio absoluto mínimo", "minimum absolute change")
            + f": {change_threshold}; "
            + tr("puntuación absoluta mínima", "minimum absolute score")
            + f": {score_threshold}."
        )
        summary.update(
            eligible_count=eligible,
            paired_count=paired,
            previous_only_count=old_only,
            current_only_count=new_only,
            parameters=dict(parameters),
        )
        if total_count is None:
            text.append(
                tr("Detección no disponible.", "Anomaly screening unavailable.")
            )
        compatible = {"bar"}
    elif comparison:
        direction = result["direction"]
        if direction not in ("all", "gains", "losses"):
            raise ValueError("Invalid comparison direction")
        scope["direction"] = direction
        text.append(tr("Dirección de cambios", "Change direction") + ": " + direction)
        paired = _count(result["paired_count"])
        previous_only = _count(result["previous_only_count"])
        current_only = _count(result["current_only_count"])
        if paired + previous_only + current_only != population:
            raise ValueError("Inconsistent comparison population")
        complete = all(_interval(meta)[4] for meta in periods)
        if result["visible_coverage_complete"] is not complete or result[
            "comparison_available"
        ] is not (complete and paired > 0):
            raise ValueError("Inconsistent comparison availability")
        old, new = (
            _count(result[field], nullable=True)
            for field in ("previous_visible_total", "current_visible_total")
        )
        delta = _number(result["visible_total_delta"], nullable=True, signed=True)
        expected = (
            new - old if complete and old is not None and new is not None else None
        )
        if delta != expected or (not complete and (rows or total_count is not None)):
            raise ValueError("Inconsistent visible change")
        text.append(
            tr("Páginas emparejadas", "Paired pages")
            + f": {paired}; "
            + tr("solo anterior", "previous only")
            + f": {previous_only}; "
            + tr("solo actual", "current only")
            + f": {current_only}."
        )
        text.append(
            tr(
                "Totales visibles (no solo páginas emparejadas)",
                "Visible totals (not paired pages only)",
            )
            + f" [{label(metric)}]: {show(old)} / {show(new)}; "
            + tr("diferencia", "change")
            + f": {show(delta)}."
        )
        if not result["comparison_available"]:
            text.append(
                tr(
                    "Comparación por página no disponible.",
                    "Per-page comparison unavailable.",
                )
            )
        columns = _COMPARISON_FIELDS
        for row in rows:
            _comparison_row(row)
            if (direction == "gains" and row["delta"] <= 0) or (
                direction == "losses" and row["delta"] >= 0
            ):
                raise ValueError("Comparison row contradicts direction")
        if rows and (
            old is None
            or new is None
            or sum(row["previous"] for row in rows) > old
            or sum(row["current"] for row in rows) > new
        ):
            raise ValueError("Comparison window exceeds visible totals")
        summary.update(
            paired_count=paired,
            previous_only_count=previous_only,
            current_only_count=current_only,
            comparison_available=result["comparison_available"],
            previous_visible_total=old,
            current_visible_total=new,
            visible_total_delta=delta,
        )
        compatible = {"bar"}
    elif graph:
        columns = _GRAPH_FIELDS[entity]
    else:
        columns = _METRIC_FIELDS
        for row in rows:
            _metrics(row)
        if operation == "rank" and result["sort"] != metric:
            raise ValueError("Ranking metric differs from the evidence order")
        if operation == "series":
            last_day = None
            for row in rows:
                day = _day(row["key"])
                if not start <= day <= end or (
                    last_day is not None and day <= last_day
                ):
                    raise ValueError("Invalid daily series order or date")
                last_day = day
            text.append(
                tr(
                    "Los días sin observaciones no se representan como cero.",
                    "Days without observations are not represented as zero.",
                )
            )
        compatible = {"line", "bar"} if operation == "series" else {"bar"}

    if operation in ("list", "rank", "series", "compare", "anomaly"):
        offset = _count(result["offset"])
        if total_count is None:
            if rows or result["has_next"] is not False:
                raise ValueError("Unavailable window contains rows")
        else:
            if len(rows) > max(0, total_count - offset) or result["has_next"] is not (
                offset + len(rows) < total_count
            ):
                raise ValueError("Inconsistent result pagination")
        window = {
            "total_count": total_count,
            "offset": offset,
            "shown": len(rows),
            "has_next": result["has_next"],
        }
        text.append(
            tr("Filas mostradas", "Rows shown")
            + f": {len(rows)}; "
            + tr("desplazamiento", "offset")
            + f": {offset}; "
            + tr("cardinalidad del resultado", "result cardinality")
            + f": {show(total_count)}."
        )
        if result["has_next"]:
            text.append(
                tr(
                    "Hay más filas; la tabla y la gráfica muestran solo esta ventana.",
                    "More rows exist; the table and chart show only this window.",
                )
            )
        if offset:
            text.append(
                tr(
                    "La ventana no empieza en la primera fila del resultado.",
                    "The window does not start at the first result row.",
                )
            )
    for row in rows:
        for field in columns:
            cell = row[field]
            if type(cell) is str:
                _text(cell)
            elif cell is not None and type(cell) is not bool:
                _number(cell, signed=True)
    table = (
        None
        if not columns
        else {
            "columns": [{"key": key, "label": label(key)} for key in columns],
            "rows": [[row[key] for key in columns] for row in rows],
        }
    )
    chart_choice, highlight, hint_status = _hint(
        hint,
        compatible if rows else set(),
        bool(rows) and operation in ("rank", "compare", "anomaly"),
    )
    if highlight:
        field = "score" if anomaly else "delta" if comparison else metric
        text.append(
            tr("Primera fila mostrada", "First displayed row")
            + f": {_text(rows[0]['key'])}; {label(field)}: {show(rows[0][field])}."
        )
    chart = None
    if rows and compatible and chart_choice != "none":
        kind = (
            ("line" if operation == "series" else "bar")
            if chart_choice == "auto"
            else chart_choice
        )
        fields = (
            ("previous_ctr", "current_ctr")
            if anomaly
            else ("previous", "current")
            if comparison
            else (metric,)
        )
        points = []
        last_day = None
        for row in rows:
            key = _text(row["key"])
            if operation == "series":
                day = _day(key)
                if not start <= day <= end or (
                    last_day is not None and day <= last_day
                ):
                    raise ValueError("Invalid daily series order or date")
                if (
                    kind == "line"
                    and last_day is not None
                    and (day - last_day).days > 1
                ):
                    # Explicit missing point breaks the line without inventing zero.
                    points.append(
                        {
                            "key": (last_day + timedelta(days=1)).isoformat(),
                            **{field: None for field in fields},
                        }
                    )
                last_day = day
            points.append({"key": key, **{field: row[field] for field in fields}})
        chart = {
            "kind": kind,
            "x": "key",
            "x_type": "date" if operation == "series" else "category",
            "metric": metric,
            "title": label(metric) + " / " + label(entity),
            "series": [{"key": field, "label": label(field)} for field in fields],
            "points": points,
            "connect_nulls": False,
        }
    if "classification" in result:
        classification = result["classification"]
        page_categories = classification["page_categories"]
        query_categories = classification["query_categories"]
        text.append(
            tr(
                "Clasificación basada en evidencia positiva; una etiqueta ausente no demuestra ausencia temática.",
                "Classification uses positive evidence; a missing label does not prove topic absence.",
            )
        )
        text.append(
            tr("Revisión de taxonomía", "Taxonomy revision")
            + ": "
            + _text(classification["taxonomy_revision"])
        )
        for categories, name, counts in (
            (
                page_categories,
                tr("Categorías de página", "Page categories"),
                classification["page_evidence"],
            ),
            (
                query_categories,
                tr("Categorías de consulta", "Query categories"),
                classification["query_evidence"],
            ),
        ):
            if categories:
                text.append(
                    name + ": " + ", ".join(_text(category) for category in categories)
                )
                text.append(
                    tr("Candidatas", "Candidates")
                    + f": {_count(counts['candidates'])}; "
                    + tr("sin etiqueta", "unclassified")
                    + f": {_count(counts['unclassified'])}."
                )
        # Only the trusted executor's bounded evidence records, never documents
        # or session handles. These cells are plain text, like table cells.
        summary["classification"] = classification
    view = {
        "presentation_version": 1,
        "scope": scope,
        "operation": operation,
        "entity": entity,
        "metric": metric,
        "summary": summary,
        "window": window,
        "text": text,
        "table": table,
        "chart": chart,
        "hint_status": hint_status,
    }
    if (
        len(json.dumps(view, ensure_ascii=True, allow_nan=False).encode("utf-8"))
        > MAX_VIEW_BYTES
    ):
        raise ValueError("Presentation exceeds byte limit; request a smaller window")
    return view
