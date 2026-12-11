"""Deterministic recovery advice; never invoke inference or copy raw model output."""

_CAPABILITIES = (
    "Puedo consultar clics, impresiones, CTR y posición de Search Console, buscar "
    "páginas por tema, preparar rankings y cuartiles, comparar periodos y analizar "
    "enlaces del último rastreo, si existen los datos correspondientes. "
    "Por ejemplo: «¿Cuáles son las 10 páginas con más clics?»."
)
_BASIC_CAPABILITIES = (
    "En este modo puedo consultar métricas de Search Console, rankings, comparar "
    "con el periodo anterior y buscar coincidencias en URL, títulos o documentos "
    "almacenados. Activa el análisis avanzado para cuartiles, búsqueda temática "
    "combinada, gráficas y análisis de enlaces."
)
_ERRORS = {
    "invalid_plan": "No pude construir un plan válido con los filtros solicitados.",
    "invalid_finish": "No pude cerrar la respuesta con referencias válidas.",
    "duplicate": "Repetí una operación sin avanzar en el análisis.",
    "tool_rejected": "La herramienta no aceptó la operación o sus datos.",
    "sql_denied": "La consulta intentó una operación SQL que no está permitida.",
    "sql_invalid": "No pude construir una consulta SQL válida.",
    "sql_length": "La consulta SQL era demasiado larga.",
    "sql_scope_limit": "La consulta SQL personalizada superó el volumen de datos permitido.",
    "sql_execution_limit": "La consulta SQL superó su límite de ejecución.",
    "sql_result_limit": "La consulta SQL devolvió demasiadas filas.",
    "context_limit": "Los resultados excedieron el espacio disponible para el modelo.",
    "result_limit": "El resultado excedió el tamaño permitido.",
    "privacy": "El resultado no podía transferirse al modelo cloud dentro de las reglas de privacidad.",
    "invalid_response": "El modelo no devolvió una respuesta con el formato requerido.",
    "incomplete": "El modelo dejó incompleta su salida.",
    "timeout": "El modelo agotó el tiempo de inferencia.",
    "transport": "No se pudo conectar con el proveedor de IA.",
    "http_status": "El proveedor rechazó la petición.",
    "response_limit": "La respuesta del proveedor era demasiado grande.",
    "incomplete_or_refused": "El proveedor no completó o rechazó la respuesta.",
    "refusal_or_format": "El proveedor rechazó el formato de respuesta.",
    "provider": "El proveedor no pudo completar la inferencia.",
    "budget": "Se alcanzó el presupuesto de IA.",
    "deadline": "Se agotó el plazo de análisis.",
    "last_step": "No quedaban pasos para otra operación.",
}
_SUBTYPES = {
    "token_limit": "La generación alcanzó el límite de tokens.",
    "reasoning_only": "El modelo produjo razonamiento, pero no la respuesta final requerida.",
    "empty_content": "El proveedor no devolvió contenido.",
    "invalid_json": "La salida del modelo no era JSON válido.",
    "schema_mismatch": "La salida no respetaba los campos o tipos requeridos.",
    "unexpected_envelope": "La respuesta del proveedor tenía una estructura inesperada.",
}
_TERMINATIONS = {
    "budget_denied": "Se alcanzó el presupuesto de IA.",
    "step_limit": "Se alcanzó el máximo de pasos.",
    "deadline": "Se agotó el plazo de análisis.",
    "context_limit": "Se alcanzó el límite de contexto.",
    "repair_limit": "No pude recuperar una respuesta válida dentro de los intentos disponibles.",
    "provider_error": "El proveedor de IA no pudo continuar.",
}
_TOOL_ADVICE = {
    "chart": "Pide primero una tabla de los datos y después una gráfica.",
    "statistics": "Pide primero la métrica que quieres analizar; para cuartiles de tráfico, solicita los cuartiles de todas las páginas.",
    "sql": "Prueba una métrica, ranking o comparación concreta; evita pedir toda la base de datos.",
    "topic_pages": "Indica un término concreto, por ejemplo GMAO, y la métrica para ordenar.",
    "page_contains": "Prueba una búsqueda de páginas relacionadas con un término, sin exigir una URL exacta.",
    "query_contains": "Indica una palabra o expresión que deba aparecer en las consultas de búsqueda.",
    "route": "Indica las dos URL exactas del último rastreo.",
    "search_pages": "Prueba un fragmento de URL o título más corto.",
    "graph": "Pide una página concreta o un resumen de enlaces del último rastreo.",
    "traffic_quartiles": "Pide los cuartiles de clics o impresiones de todas las páginas del periodo.",
}


def unsupported_basic() -> str:
    return ("No pude seleccionar una operación para esa pregunta en el modo básico. "
            "Esto no demuestra que la pregunta sea imposible de responder.\n\n"
            + _BASIC_CAPABILITIES)


def explain_failure(termination: str, trace: list[dict], *, has_results: bool = False,
                    declined: bool = False, spanish: bool = True) -> str:
    """Distinguish model decisions, execution failures and available partial data."""
    if declined and not spanish:
        return ("The model classified the request as unsupported and did not query data. "
                "This does not prove that the question is impossible.\n\n"
                "**What you can do:** ask a specific independent question. I can analyze "
                "Search Console metrics, find pages by topic, rank pages and compute quartiles, "
                "compare periods and analyze links in the latest crawl when data is available.")
    failure = next((item for item in reversed(trace) if item.get("error")), {})
    code = failure.get("error")
    if termination == "no_evidence":
        if declined:
            reason = "El modelo clasificó la petición como no compatible y no consultó los datos."
        elif failure:
            reason = "No pude obtener resultados verificados antes de terminar el análisis."
        else:
            reason = ("El modelo terminó sin ejecutar una herramienta que aportara evidencia. "
                      "No he comprobado si existen los datos que pides.")
    else:
        reason = _TERMINATIONS.get(termination, "El análisis quedó incompleto.")
    parts = [reason]
    error = _ERRORS.get(code)
    subtype = _SUBTYPES.get(failure.get("provider_reason"))
    if error and error != reason:
        parts.append("Última incidencia registrada: " + error)
    if subtype:
        parts.append(subtype)
    if has_results:
        parts.append("Los resultados parciales verificados no resuelven necesariamente toda la pregunta.")
    else:
        parts.append("Esto no demuestra que falten datos ni que la pregunta sea imposible.")
    if termination == "budget_denied" or code == "budget":
        advice = "Revisa el presupuesto configurado o selecciona el modelo local."
    elif code in {"transport", "http_status", "provider", "timeout"}:
        advice = "Comprueba el estado del proveedor antes de repetir; si responde, prueba una pregunta más corta."
    elif code == "privacy":
        advice = "Usa el modelo local o solicita datos agregados que puedan transferirse."
    elif code in {"context_limit", "result_limit"} or termination == "context_limit":
        advice = "Divide la consulta en partes o solicita un resumen agregado."
    elif failure.get("tool") in _TOOL_ADVICE:
        advice = _TOOL_ADVICE[failure["tool"]]
    else:
        advice = "Prueba una pregunta concreta e independiente, indicando la métrica, el tema y el periodo."
    return " ".join(parts) + "\n\n" + "**Qué puedes hacer:** " + advice + (
        "\n\n" + _CAPABILITIES if termination == "no_evidence" else "")


def empty_metrics(coverage: dict) -> str:
    """Use coverage already returned by the query; never infer missing observations."""
    collected = coverage.get("collected_days")
    requested = coverage.get("requested_days")
    if collected == 0:
        return ("No hay días recogidos de Search Console en el periodo seleccionado. "
                "Selecciona un intervalo con datos o actualiza el histórico mediante Collect.")
    if type(collected) is int and type(requested) is int and collected < requested:
        return ("No encontré filas visibles para los filtros seleccionados y el periodo tiene "
                "cobertura incompleta. Prueba otro término o fechas con datos recogidos.")
    return ("No encontré filas visibles para los filtros seleccionados. "
            "Esto no significa que la página o el término no existan. "
            "Prueba sin filtros exactos, con otro término o un intervalo más amplio.")
