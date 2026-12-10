# API HTTP privada del servidor

API interna, versión de ruta v1. No es una API pública multiusuario.
Todas las rutas salvo GET /health exigen autenticación HTTP Basic de
operador. Usa loopback o túnel SSH; no envíes credenciales en URLs.
Para la prueba remota opcional, usa el [gateway separado para Sites](SITES.md);
esta autenticación Basic permanece exclusivamente en loopback.
No hay CORS. Los POST requieren el encabezado X-MWA-Request indicado,
Content-Type: application/json para cuerpos JSON y origen coincidente
si el navegador lo envía. Los identificadores y fechas se validan en
servidor. No se admiten SQL, rutas de fichero, endpoints de modelos ni
claves arbitrarios desde el cliente.

| Método y ruta | Parámetros / resultado |
| --- | --- |
| GET /health | Estado del proceso |
| GET /ready | Presencia de fuentes y recursos; sin comprobar la red |
| GET /api/v1/status | Estado, contadores por ruta y perfiles |
| GET /api/v1/acquisition | Capacidad y último estado de adquisición workspace |
| POST /api/v1/acquisition | X-MWA-Request: acquisition; JSON site_id, kind (collect/crawl/cancel), confirm_authorized=true; job_id exacto al cancelar; HTTP 202; ver [adquisición](acquisition-ui.md) |
| GET /api/v1/diagnostics | Recursos del proceso, métricas HTTP, uso IA y presupuesto histórico |
| GET /api/v1/diagnostics/events?limit=100 | Últimos eventos sanitizados; límite 1–500; identifier opcional para correlación |
| GET /api/v1/sites | Catálogo registrado |
| GET /api/v1/sites/{site_id}/graph | Grafo estructural validado |
| GET /api/v1/sites/{site_id}/dates | Primera y última fecha registrada |
| GET /api/v1/sites/{site_id}/viewer-data | start, end; resumen detallado, hasta 366 días |
| GET /api/v1/sites/{site_id}/viewer-records | start, end; todas las observaciones del intervalo, sin tope fijo de días o filas; sujeto a recursos y tiempo de consulta |
| GET /api/v1/sites/{site_id}/metrics | start, end, group, page, query, sort, limit, offset; sin tope fijo de días, paginación de resultados y plazo SQL |
| GET /api/v1/ai/providers | Perfiles habilitados, lista vacía si no hay IA |
| GET /api/v1/ai/usage | Presupuesto y consumo de OpenAI o null |
| POST /api/v1/chat | X-MWA-Request: chat; cuerpo máximo 16 KiB, history opcional de hasta cuatro turnos; advanced y allow_cloud_results opcionales; ver [manual](manual-chatbot.md) |
| GET /api/v1/chat/progress | Estado temporal opcional del turno; cabecera X-MWA-Chat-Progress |
| GET /api/v1/analysis/config | Estado y revisión de taxonomía, categorías |
| GET /api/v1/jobs | 30 trabajos recientes sin resultados completos |
| GET /api/v1/jobs/{identifier} | Estado, progreso y resultado |
| POST /api/v1/jobs | X-MWA-Request: analysis; crea trabajo, HTTP 202 |
| POST /api/v1/jobs/{identifier}/cancel | X-MWA-Request: analysis; cancelación cooperativa |
| POST /api/v1/analysis/review | X-MWA-Request: analysis; revisión manual |

El progreso del chat es optativo: el cliente puede enviar una cabecera
`X-MWA-Chat-Progress` con 32 caracteres hexadecimales minúsculos aleatorios
(128 bits) en el POST de chat y repetirla en GET /api/v1/chat/progress.
No altera el cuerpo JSON ni el resultado final del POST. La lectura
autenticada devuelve `{"stages":["preparing","planning",...]}` con hasta
32 códigos de etapa predefinidos, o `{"stages":[]}` si no hay turno activo
para esa clave. No contiene preguntas, argumentos, SQL, datos, resultados
ni razonamiento; no se guarda en disco. La clave no es el ID de diagnóstico
del servidor. No debe guardarse en historial, URL ni logs. El gateway
vincula la clave al actor autenticado de Sites; no se debe aceptar un actor
de progreso suministrado por el navegador. Véase [Sites](SITES.md).
Se recomienda un intervalo de aproximadamente un segundo, una lectura
activa como máximo y detener el sondeo cuando termina el POST. Si falla la
lectura auxiliar, no reintentar el POST.

Las rutas de chat y trabajos solo están disponibles si sus módulos están
configurados; las rutas de descubrimiento siguen indicando el estado.
Las fechas se expresan YYYY-MM-DD. En metrics, group admite page, query,
day, total; sort admite impressions, clicks, ctr, position. Los filtros
page y query son literales exactos. limit admite 1 a 500 (100 por defecto)
y offset 0 a 100.000. El resultado incluye cobertura, filas visibles y
has_next. No confundir cobertura agotada de filas visibles con totalidad
de búsquedas. CTR y posición son null si no hay impresiones.

Ejemplo de informe sin IA (cuerpo JSON de POST /api/v1/jobs):

~~~json
{"kind":"report","site_id":"demo","start":"2026-11-02","end":"2026-11-02","provider":null,"clusters":false,"allow_cloud":false}
~~~

Para clasificación: kind=classify, provider=llama_cpp u openai, max_new
entre 1 y 1200, clusters=false. Para OpenAI se exige allow_cloud=true;
max_cost_nanos es el límite estimado adicional por trabajo. La operación
report puede elegir provider para leer etiquetas persistentes sin llamadas
al modelo. La duración máxima es 250 días, comparados con otros tantos
inmediatamente anteriores. El servidor admite un trabajo activo.

Para revisión manual, envía site_id, start, end, term (consulta exacta),
revision (hash de taxonomía del informe) y labels (lista de IDs válidos).
Una lista vacía confirma ausencia de etiquetas; null elimina la revisión.
Regenera el informe para reflejar cambios.

Errores: 400 datos o configuración inválidos, 401 autenticación, 403
origen no permitido, 404 recurso ausente, 409 conflicto de estado/revisión,
413 cuerpo grande, 415 tipo de contenido, 422 parámetros, 429 concurrencia
o presupuesto, 502 proveedor, 503 datos no disponibles. No reintentes
automáticamente operaciones que puedan generar gasto. El texto y las
métricas deben interpretarse con los avisos de cobertura y privacidad.

Las respuestas HTTP gestionadas por la aplicación incluyen X-MWA-Request-ID,
generado por el servidor, para correlacionar el error con sus eventos.
Consulta [observabilidad](observabilidad.md) para interpretar los límites.
