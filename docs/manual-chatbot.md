# Manual del chatbot

El chatbot permite conversaciones sobre una web y un intervalo seleccionados. Conserva hasta diez mensajes (cinco preguntas y respuestas) por conversación en el navegador; cada petición incluye hasta cuatro turnos anteriores y la pregunta actual. No hay recuperación web en directo ni análisis de múltiples webs. En el modo básico el modelo interpreta operaciones y el servidor calcula las cifras. El modo avanzado encadena herramientas, incluido SQL aislado de solo lectura.

## Uso desde el navegador

Arranca el servidor instalado y abre
http://127.0.0.1:8000. Introduce las credenciales del operador, selecciona
una web, selecciona las fechas y abre Chatbot. El botón Cloud/Local junto al
modo nocturno elige el proveedor; Cloud es el valor inicial si está
configurado. Con un solo perfil no hay alternancia y con ninguno la IA
queda apagada. El análisis avanzado y la autorización de envío a OpenAI aparecen seleccionados por defecto. Puedes desmarcar cualquiera de las casillas; su elección se mantiene mientras la página siga abierta. Al enviar con Cloud y análisis avanzado se transmiten la pregunta, el historial y resultados acotados de herramientas a OpenAI. En el modo básico no se envían la base de datos, tablas de resultados ni documentos al modelo. El contexto incluye preguntas anteriores y planes de operación validados; los filtros exactos deben figurar en las preguntas conservadas. El límite de 16 KiB del cuerpo puede reducir el número de turnos enviados. Las referencias ambiguas a resultados concretos pueden no resolverse.

Escribe en el cuadro inferior (Enter para enviar, Mayús + Enter para salto de línea), con negrita, cursiva, código y listas Markdown básicas. Las preguntas frecuentes aparecen al iniciar y en un desplegable; plan, avisos y consumo se consultan en chips. El texto se renderiza sin HTML ejecutable.

En el visor conectado al servidor, el selector Chat permite recuperar hasta
ocho conversaciones guardadas en total, incluidas varias de una misma web.
El botón + inicia otra conversación sin borrar las anteriores; cuando se
alcanzan las ocho, elimina explícitamente una para crear otra. En Opciones
puedes borrar la conversación activa, eliminar todos los historiales o
desactivar la persistencia. La identidad depende de la web/propiedad y del
chat, no de las fechas ni del snapshot. Los historiales antiguos por
intervalo se migran a conversaciones separadas. Cada turno conserva las
fechas de su consulta; cambiar de chat no restaura las fechas antiguas.
El límite de almacenamiento sigue siendo 900 kB; para conservar las
conversaciones se compactan primero los detalles de resultados extensos,
manteniendo las preguntas y un resumen. Los datos se guardan en localStorage
sin cifrado: no uses persistencia en navegadores compartidos. Si el navegador
bloquea localStorage, solo se conserva en memoria durante la sesión. No existe
almacenamiento de conversaciones en el servidor; la caché opcional de planes
y el registro de presupuesto se mantienen independientes.

El chat utiliza las fechas de los campos Desde/Hasta al pulsar Enviar, incluso
si todavía no se han aplicado al visor. Una consulta en curso conserva el
intervalo con el que empezó; la siguiente usa el intervalo actualizado.
No hay un límite fijo de días para el chatbot. En la vista Chatbot, el botón
Todo selecciona el histórico completo sin descargar las observaciones al
navegador; Enviar consulta la base de datos directamente. El botón Aplicar
sigue actualizando las demás vistas del visor, lo que puede exigir más
memoria. Si esa actualización falla, el chat conserva las fechas elegidas.
Los turnos anteriores ayudan a resolver referencias, pero sus fechas no
sustituyen a las de la nueva petición y no se reenvían cifras históricas.
Los totales y rankings incluyen todas las filas visibles del intervalo. Las
series que superan su presupuesto de puntos se agrupan en bloques de días
de tamaño uniforme, con las fechas de inicio como etiquetas y el ancho de
bloque indicado; no se descarta la parte final del histórico. Los días
ausentes no se imputan a cero.
En `dist/viewer.html` se conserva el comportamiento autónomo anterior:
consultas locales por reglas, sin modelo ni conexiones de red.

Mientras se ejecuta una pregunta, el indicador del chat muestra la última
etapa real conocida (interpretación, consulta de métricas, herramientas,
cálculos o preparación de respuesta). El navegador consulta el progreso
aproximadamente una vez por segundo, sin solapar consultas; solo cambia el
texto si cambia la etapa. No es un porcentaje, una estimación de tiempo ni
el razonamiento privado del modelo. El progreso es temporal y desaparece al
terminar; no modifica el historial, los prompts, las llamadas de inferencia,
el contexto, el presupuesto ni el resultado. Si la lectura auxiliar falla,
se conserva el indicador «Analizando…» y la petición original continúa sin
reintentos automáticos. Funciona en Local y Cloud y en Sites con el gateway
y proxy actualizados. El visor HTML autónomo no cambia.

## Operaciones disponibles

- Rankings de páginas y consultas por impresiones, clics, CTR o posición.
- Totales y series diarias, con filtros exactos de página o consulta.
- Comparación con el intervalo inmediatamente anterior de igual duración,
  leído en una misma transacción; si no hay cobertura comparable, no se
  calculan diferencias.
- Resumen estructural del grafo registrado, independiente de las fechas.
- Búsqueda literal en documentos previamente recuperados, con URL, fecha y hash. No envía documentos al modelo.
- Respuesta explícita de operación no disponible.

Ejemplos: "¿Cuáles son las 10 consultas con más clics?", "Muestra la evolución
diaria", "Compara con el periodo inmediatamente anterior". Si quieres filtrar
por una página o término, escríbelo exactamente como aparece en los datos.
No se admiten fechas libres fuera del intervalo seleccionado.

## Análisis avanzado

Activa **Análisis avanzado** junto al cuadro de escritura. Usa el proveedor local para datos privados; con OpenAI debes autorizar el envío de preguntas, historial y resultados acotados. El modo básico permanece como opción de bajo coste.

Ejemplos:

- «Dibuja las diez consultas con más clics y explica su distribución».
- «Calcula la correlación entre impresiones y clics por página y muéstrala en una dispersión».
- «Agrupa por semana y representa la evolución de impresiones».
- «Dibuja las conexiones de https://example.com/products».
- «Calcula una media móvil de siete observaciones sobre los clics diarios».

En Local y Cloud, un turno sin historial, cuyo intervalo ha cambiado desde el turno anterior registrado, o una nueva pregunta explícita sobre páginas y métricas sin referencias ambiguas, y con al menos tres pasos disponibles, empieza
con un catálogo fijo y compacto: totales, rankings de páginas/consultas,
evolución diaria, métricas por fragmento de consulta, resumen/ranking/vecindario
del grafo, búsqueda de páginas, rutas y aritmética. No busca herramientas
externas. En Local, una sola inferencia de hasta 512 tokens elige operación, argumentos
y presentación en las consultas habituales. La intención page_analysis distingue
un tema, toda la web, una URL exacta y una coincidencia restringida a URL/título,
y separa el objetivo (informe, comparación o potencial SEO) de la herramienta.
Para análisis especializados en Local, el
primer catálogo solo añade tres familias; una segunda inferencia, también
limitada a 512 tokens, recibe exclusivamente el esquema de la familia elegida.
Cloud reúne las operaciones especializadas en el esquema inicial, sin
una segunda selección de familia. El límite de salida de su planificación
y síntesis es 2048 tokens (incluido razonamiento), o el máximo configurado
si es menor. No hay descubrimiento recursivo de herramientas.
Python valida los filtros literales, ejecuta las herramientas autorizadas y
construye texto, tabla, gráfica o diagrama directamente. Para informes sencillos
no devuelve los valores al modelo. Si se pide interpretar, comparar las filas
obtenidas o recomendar mejoras, el planificador puede solicitar una segunda
inferencia con un esquema que solo admite texto de interpretación. La aplicación
adjunta la evidencia verificada sin depender de que el modelo genere referencias.
La segunda llamada recibe la pregunta, intervalo, operación y resultados acotados,
no el catálogo de herramientas ni resultados históricos. No se repite
automáticamente si falla. Si no existen métricas observadas o los resultados
no caben en el contexto permitido, se omite y se señala el análisis incompleto.
Se conservan los datos de respaldo y los límites de salida. Las preguntas ambiguas, análisis complejos, idiomas no cubiertos y
turnos referenciales con historial usan el agente general (la selección inicial, cuando
se realiza, cuenta dentro de su presupuesto de llamadas). El modelo todavía
puede interpretar mal una pregunta; comprueba el ámbito y los datos.

Las operaciones especializadas de ambos proveedores incluyen:

| Familia | Operaciones deterministas |
| --- | --- |
| SEO | Comparación de totales con el intervalo inmediatamente anterior de igual duración, ganancias/pérdidas de clics por página y oportunidades por página/consulta |
| Estructura | Páginas con errores observados, enlaces a destinos HTTP 4xx/5xx y candidatas sin enlaces entrantes de otras páginas (excluye la raíz) |
| Tendencias | Pendiente lineal diaria, media móvil retrospectiva de 2–100 días y candidatos a anomalías por z-score |

Los comparativos solo calculan diferencias si ambos periodos están recogidos
y sin límites de filas; los rankings de cambio excluyen páginas sin filas
visibles en cualquiera de los periodos. No se convierte la ausencia de
observación en cero. Los porcentajes relativos solo se calculan para
denominadores no nulos; CTR se compara en puntos porcentuales.
Oportunidades SEO usa un criterio inicial fijo (≥100 impresiones y CTR ≤2 %)
sobre todas las filas visibles agrupadas, antes de limitar a 50 resultados
como máximo. No estima tráfico futuro. Los problemas estructurales describen
el último grafo, no una comprobación en directo. Las huérfanas son candidatas,
pues un rastreo incompleto no prueba la inexistencia de enlaces.
Las tendencias requieren días consecutivos con filas visibles y cobertura
sin límites: dos para la pendiente, una ventana completa para media móvil,
14 para anomalías (|z| ≥3 con desviación muestral, sin estacionalidad ni
inferencia causal). Las solicitudes de varios análisis o formatos no
admitidos delegan al agente general, sin repetir la selección de familia.

En el agente general, el orquestador solicita una decisión JSON validada por paso, compatible con los adaptadores de salida estructurada existentes. No depende de tool calling nativo ni ejecuta HTML, JavaScript o Python del modelo. Las herramientas comparten resultados por referencias efímeras r1, r2… dentro del turno:

| Herramienta | Alcance |
| --- | --- |
| schema | Esquema lógico disponible |
| metrics | SQL fijo, agregación directa y cobertura |
| topic_pages | Páginas relacionadas por coincidencia literal en URL, título, contenido almacenado del snapshot actual o consulta observada del intervalo; indica las fuentes y agrega todas las consultas de cada página. Sin observaciones las métricas son desconocidas. |
| traffic_quartiles | Q1/Q2/Q3 inclusivos sobre todas las páginas observadas, por clics o impresiones; listado del cuarto superior, limitado solo en presentación |
| filtered_quartiles | Cuartiles sobre la población observada restringida por fragmento literal de URL, clics positivos o ambos |
| query_contains | Métricas de consultas que contienen un fragmento literal (sin comodines; mayúsculas ASCII indistintas), desglosadas por página, consulta o día, o como total |
| sql | SQLite de solo lectura sobre una copia aislada de la propiedad y fechas |
| calculate | Aritmética, potencias, raíz, logaritmo, exponencial y valor absoluto mediante AST restringido |
| statistics | Descriptiva, Pearson, regresión lineal, media móvil y histograma |
| graph | Resumen, ranking de grados, vecindario dirigido del último snapshot |
| search_pages | Búsqueda literal de URL o título en el grafo |
| route | Camino dirigido mínimo entre dos URL del último grafo, mediante BFS |
| chart | Líneas, barras y dispersión con hasta cuatro series, derivadas de tablas reales |
| finish | Markdown y referencias a resultados visibles o datos de respaldo desplegables |

Una respuesta breve puede mostrar únicamente texto y los datos de respaldo
desplegables. Los resultados visibles (tablas, gráficas, diagramas) son
opcionales y se eligen según la pregunta. «Visitas» se interpreta como clics
de búsqueda, no tráfico web total. El perfil local usa instrucciones más
compactas y un esquema de cierre reducido al reparar una salida inválida
tras obtener evidencia o al alcanzar el último paso. El agente local recibe
los argumentos acotados de las herramientas exitosas en el contexto del turno
(no en las trazas). Ante una acción duplicada, excluye temporalmente esa
herramienta de la siguiente elección; tras dos pasos de herramienta sin
progreso, sintetiza la evidencia disponible o termina si no hay ninguna.
Los límites máximos de llamadas, plazo, permisos y presupuesto no cambian.

Las estadísticas trabajan sobre filas devueltas por la herramienta, no sobre filas omitidas. Una media móvil genérica utiliza el orden de las filas; para series de calendario se exige cobertura diaria consecutiva y sin límites, sin interpolar días ausentes. Correlación no implica causalidad. Las gráficas usan SVG local con leyendas, hover y tabla de datos. En una gráfica directa de métricas, puedes indicar una segunda serie explícita (por ejemplo, «con impresiones como segunda serie»); no cambia el orden del ranking. El Markdown admite enlaces HTTP(S), tablas, listas, código y fórmulas MathML básicas (fracciones, raíces, índices, potencias y símbolos comunes); no es un motor LaTeX completo. Las expresiones no reconocidas se muestran como texto. No se carga contenido remoto.

### Búsqueda temática y distribución de tráfico

En análisis avanzado, pregunta «¿Qué páginas están relacionadas con GMAO?»
o «Calcula los cuartiles de clics de todas las páginas y muestra el cuarto
superior». La búsqueda temática combina cuatro fuentes de evidencia literal
y conserva coincidencias estructurales sin observaciones. El contenido debe
haberse almacenado previamente; nunca se recuperan páginas en directo ni se
envían sus textos al modelo. No es una búsqueda semántica exhaustiva, no
expande automáticamente acrónimos y una coincidencia ausente no demuestra
ausencia del tema. Las consultas y el texto documental usan comparación
literal sin distinción de mayúsculas ASCII; URL y título también se
normalizan por acentos. La herramienta anterior page_contains mantiene
el significado restringido a URL/título.

Los cuartiles usan interpolación lineal inclusiva sobre las sumas por página
de todas las filas visibles de la propiedad y fechas. El cuarto superior
incluye ceil(N/4) páginas ordenadas por la métrica descendente y URL
ascendente; los empates en el corte se indican. Las 50 filas máximas
mostradas no afectan a la población, a los cuantiles ni al tamaño del
cuarto superior. No se imputan ceros a páginas sin observaciones.
Los clics de Search Console no son visitas totales.

Las operaciones se resuelven en Python/SQLite. Local y Cloud comparten
los presets directos; ciertas peticiones inequívocas pueden compilarse
sin inferencia. No se aumentan los límites de llamadas,
tokens, contexto ni presupuesto; el agente general (también Cloud) puede
usarlas como herramientas. En casos parciales se conserva el resultado
verificado que no cabe en el siguiente contexto local, dentro del límite de
presentación. Un motivo de cierre y el último fallo sanitizado aparecen
junto a la respuesta incompleta. Si se dispone del ID, el operador local
puede abrir directamente la traza de esa petición.

### Seguridad y límites

SQL generado nunca se ejecuta en la fuente original. Al primer uso se copian exclusivamente las filas del ámbito autorizado a SQLite en memoria (hasta 100.000 filas y 16 MiB de texto), y se reutiliza esa copia en el mismo turno. Se rechazan ámbitos mayores, no se muestrean silenciosamente. El motor aplica query_only, autorizador de operaciones/columnas/funciones, límites de SQLite, plazo y progreso; no admite escrituras, ATTACH, PRAGMA, extensiones ni acceso a tablas internas. Se permiten SELECT y CTE no recursivas. La salida requiere alias únicos y hasta 500 filas/64 KiB. Para grandes intervalos usa metrics, que agrega en origen sin copiar filas. No existe aislamiento de proceso independiente para esta primera versión; el servicio sigue siendo de operador privado.

Por defecto, hasta doce inferencias por turno y plazo cooperativo de 300 segundos (no cancelación estricta); cada llamada tiene el timeout del perfil o el tiempo restante. `agent_max_calls`, `agent_timeout_seconds` y `agent_budget_nanos` se pueden configurar en `[ai]`; sin presupuesto de agente explícito, se conserva el límite por llamada como máximo acumulado. Las consultas SQL fijas de métricas, comparativas y SEO pueden recorrer todo el histórico (plazo de lectura de 60 segundos); mantienen la validación de cobertura. El SQL arbitrario aislado conserva su presupuesto de filas. Cloud admite hasta 24 kB de resultado y 48 kB de contexto de datos. Local usa hasta 8 kB por resultado y 16 kB de contexto, o menos según el contexto administrado, y hasta 1536 tokens de salida por inferencia general (512 para planificación). Si hace falta, el modelo recibe una vista previa marcada como tal; las herramientas y la interfaz siguen usando los resultados completos dentro del presupuesto de presentación de 96 kB. La cobertura de intervalos largos se resume mediante recuentos exactos de días solicitados, recogidos y limitados. Las series estadísticas especializadas calculan sobre todos los días disponibles y pueden mostrar una muestra de hasta 500 puntos que incluye ambos extremos. Un error de proveedor muestra su categoría sanitizada (conexión, timeout, rechazo o formato) y el ID de diagnóstico; no se reintenta automáticamente una caída de transporte. Los resultados se mantienen en memoria y no se guardan en la caché de inferencia del servidor. Se conserva la contabilidad duradera. Cada conversación del navegador sigue limitada a diez mensajes; los resultados intermedios no se reenvían en turnos posteriores. El modelo puede equivocarse al interpretar datos; consulta las tablas y los avisos. El filtro de identificadores cloud es conservador, no una garantía de anonimización.

## Petición HTTP

Después de configurar y lanzar el servidor local (ver
[configuración de IA](configuracion-ia.md)), consulta GET /api/v1/ai/providers
con autenticación de operador para conocer los perfiles disponibles.
POST /api/v1/chat requiere autenticación, Content-Type: application/json y
X-MWA-Request: chat. Ejemplo de cuerpo con datos sintéticos:

~~~json
{
  "provider": "openai",
  "site_id": "demo",
  "start": "2026-11-01",
  "end": "2026-11-02",
  "question": "Muestra las consultas con más impresiones",
  "allow_cloud": true
}
~~~

Este ejemplo puede generar gasto real. Para llama.cpp, selecciona llama_cpp
y establece allow_cloud en false. El servidor no admite clientes de
navegador de otros orígenes. Para consultar datos sin gastar tokens utiliza
GET /api/v1/sites/{site_id}/metrics directamente.

El campo opcional `history` admite hasta cuatro objetos `{"question":"…","plan":null}` o un plan completo con el mismo esquema devuelto por la API. Cada objeto admite además `start` y `end` opcionales (ambos o ninguno, ISO YYYY-MM-DD, intervalo ordenado); son metadatos de un turno pasado y nunca cambian el ámbito de la petición actual. Se valida cada pregunta y filtro, se aplica el consentimiento de nube a todo el contexto y no se aceptan resultados anteriores arbitrarios. Los clientes existentes pueden omitirlo.

Para el modo avanzado añade `"advanced":true` y, exclusivamente con consentimiento de transferencia de resultados a OpenAI, `"allow_cloud_results":true`. La respuesta avanzada incluye `blocks` (Markdown, resultados tipados visibles
`result` y referencias de respaldo `evidence` con los mismos datos verificados), `tools` (traza sin argumentos, con estado, duración, código de error e ID del agente), `agent_id`, `prompt_revision`, `termination` y consumo acumulado; `execution_mode` distingue la vía directa (`direct`), la planificación con
interpretación (`plan_interpret`) y el agente general (`agent`), e `inference_attempts`
cuenta los intentos de inferencia (no las herramientas
deterministas). No contiene un plan básico. Los clientes con un visor anterior pueden ignorar
los bloques `evidence`; actualiza los recursos del visor de servidor para
mostrar los datos de respaldo. El visor HTML autónomo no cambia.

La respuesta básica incluye el plan validado, datos, advertencias, proveedor,
modelo, estado de caché, tokens reportados y coste estimado. El campo data
es la fuente de las cifras; la respuesta textual es una plantilla, no una
segunda generación del modelo. Revisa el plan antes de interpretar una
respuesta: el modelo puede entender mal la pregunta aunque el esquema sea
válido. Una consulta no disponible no implica ausencia de datos.

Las métricas agregan filas visibles página-consulta. Los días ausentes no
son ceros; los periodos con días faltantes o limitados no generan diferencias
comparativas. La posición menor representa mejor posición media. Una consulta
con cero filas visibles no demuestra que nadie la haya buscado.

GET /api/v1/ai/usage devuelve el presupuesto y consumo contabilizado de
OpenAI. Un 429 puede indicar presupuesto agotado o una inferencia en curso;
un 502 indica fallo del proveedor o respuesta inválida. No se repiten llamadas de transporte ni de rechazo
automáticamente. Un 400 indica una petición o plan no admitido. Los errores
del proveedor no se exponen al cliente.

## Validación y límites de interpretación

La API se ha comprobado con respuestas simuladas y ambos proveedores con
baterías sintéticas de inferencia real. Véase [evaluación de IA](evaluacion-ia.md#cierre-de-la-evaluación-de-agent-v21).
No equivale a una garantía de exactitud universal ni de seguridad.
La aceptación interactiva con proveedores reales sigue pendiente.

Comprueba las cifras en los resultados estructurados. La interpretación
en texto libre puede confundir filas con páginas, calcular mal una métrica
derivada o seleccionar una operación distinta de la pedida. Un CTR global
es clics totales / impresiones totales, no la media simple de los CTR de
las páginas. Un clic histórico no demuestra disponibilidad HTTP actual,
indexación ni conversiones. Los días recogidos sin filas visibles, los
días sin recogida y los días limitados son estados diferentes; ninguno
demuestra por sí solo demanda cero. Si la pregunta contiene una referencia
ambigua, especifica la URL o el conjunto de páginas y la métrica. Los
términos literales no deben autocorregirse. No se garantiza que una
respuesta libre detecte siempre contradicciones o pida aclaraciones.

### Diagnóstico y resultados parciales

El modo avanzado rechaza llamadas idénticas repetidas y exige referencias a resultados existentes. Las respuestas sin ninguna evidencia se sustituyen por una explicación determinista del estado y sugerencias de recuperación. Se permiten hasta dos reparaciones de JSON, truncación o cierre inválido dentro del máximo total de llamadas configurado. No se repiten llamadas de transporte ni de rechazo ni se cambia de proveedor. Si se agotan límites, se deniega el presupuesto o falla cualquiera de los proveedores tras obtener datos, se muestran los resultados verificados parciales y el motivo. `termination` distingue `completed`, `no_evidence`, `step_limit`, `context_limit`, `deadline`, `repair_limit`, `provider_error` y `budget_denied` cuando se devuelve una respuesta. `completed` acredita el formato y referencias, no la exactitud de todas las afirmaciones del Markdown. Consulta la traza de herramientas y filtra el ID del agente en [Diagnóstico](observabilidad.md). La evaluación del modelo real se describe en [evaluación de IA](evaluacion-ia.md).

### Recuperación de consultas y cambio de tema

Cuando un análisis no consigue resultados verificados, el chat explica si el
modelo terminó sin obtener evidencia, clasificó la petición como no compatible
o encontró una incidencia durante la ejecución. Sugiere una reformulación o una
operación disponible. Los resultados parciales verificados se conservan; una
búsqueda sin coincidencias no demuestra que falten datos. Estas explicaciones
proceden de estados, cobertura y códigos de error ya disponibles: no se
solicita otra inferencia, no se cambian los prompts ni se amplían los límites.

El historial visible y el contexto activo son independientes. Tras una
respuesta incompleta, no compatible o sin datos reutilizables, se descarta
del contexto el intento fallido y los turnos anteriores a él. También se
corta el contexto tras un fallo HTTP o de transporte. La conversación visible
no se borra. Las preguntas sucesivas que sí obtienen resultados reutilizables
pueden mantener el contexto, dentro del límite habitual. Marca **Consulta
independiente** para omitir el historial en la siguiente pregunta sin abrir
otro chat; expresiones iniciales como «otra cosa» o «cambiando de tema»
también indican un cambio de tema. No se usa un clasificador semántico
adicional ni se pretende detectar automáticamente todos los cambios de tema.

El panel de diagnóstico local presenta primero un resumen de incidencias
registradas; los datos técnicos completos siguen disponibles bajo un
desplegable y en la exportación JSON.

### Rankings temáticos explícitos y diagnóstico de la última pregunta

En el modo avanzado Local, una pregunta autónoma y de sintaxis inequívoca
como «¿Cuál es la página de GMAO más visitada?» o «¿Qué páginas están
relacionadas con GMAO?» puede resolverse mediante topic_pages sin invocar
el modelo, incluso si todavía no está cargado. Se reconocen términos de
una palabra y términos entre comillas, no peticiones compuestas ni filtros
exactos. Si el plan del modelo propone un filtro exacto de varias palabras,
se corrige a búsqueda temática solo cuando toda la pregunta confirma
explícitamente esa intención. No se repite la inferencia ni se amplían los
filtros solicitados expresamente; las preguntas ambiguas mantienen el
agente general. Un filtro exacto vacío se identifica como tal.

El ranking ordena todas las coincidencias observadas antes de aplicar
el límite de presentación. Por tanto, su primera fila identifica el
máximo observado para la métrica ordenada, aunque queden más filas;
puede haber empates. No equivale al máximo de todas las visitas reales
ni garantiza exhaustividad temática. El planificador y el agente general
cloud disponen también de esta aclaración en las instrucciones y el resumen
determinista de la herramienta.

«¿Por qué has fallado?» y otras formulaciones explícitas de diagnóstico
de la última consulta se responden en el navegador usando exclusivamente
los metadatos de la conversación visible. No envían una petición de chat
ni se incorporan al contexto analítico. Un fallo sin información suficiente
se reconoce como tal; no se inventa una causa. Las consultas resueltas
sin inferencia se identifican en la interfaz. Estas operaciones no añaden
llamadas de IA ni modifican los presupuestos.

### Planificación seguida de interpretación

Por ejemplo, «Compara las tres páginas de un tema con más clics y explica
cuál tiene mayor potencial SEO» se expresa como una intención de páginas
temáticas, una métrica, un límite y un objetivo de interpretación. El
compilador selecciona topic_pages. Una protección conservadora para una
cohorte explícita corrige filtros exactos incompatibles y el límite
indicado, sin otra inferencia de planificación. Las preguntas con varias
cohortes, periodos u operaciones independientes no están cubiertas por
esa protección; el agente general sigue disponible.

La vía local directa reconocida conserva cero llamadas, los informes
habituales una y las consultas de interpretación admitidas dos. Las dos
llamadas consumen el mismo presupuesto de respuesta y plazo que el agente
general; no aumentan el límite máximo configurado ni cambian de proveedor.
Cloud comparte la vía de planificación e interpretación, con un catálogo
inicial que incluye las operaciones especializadas y sus propios límites
de generación. Los dos proveedores conservan el agente general.
Las recomendaciones SEO son interpretaciones condicionadas por las
métricas observadas, no estimaciones de tráfico futuro ni causas comprobadas.
El código verifica la evidencia, no la veracidad de cada frase del modelo.
La calidad del razonamiento y la latencia requieren validación con el GGUF
real; los casos sintéticos verifican ejecución, evidencia y número de llamadas.

### Ámbito de los rankings e interpretación SEO

En la vía local, los rankings autónomos reconocidos con una petición de
interpretación distinguen un tema explícito de un ranking de toda la web.
«Muestra las cinco páginas con más impresiones y recomienda mejoras» no
reutiliza un tema anterior; se valida el ámbito, la métrica y el límite
antes de ejecutar. Las peticiones referenciales o con varios ámbitos no se
amplían automáticamente. Esta protección es conservadora y no interpreta
todas las formulaciones posibles.

La segunda inferencia recibe, para las tablas de páginas con esas métricas,
el CTR calculado como porcentaje y una comparación de la posición media
con 10. Una posición media no determina la página de resultados en la que
aparece una URL; el CTR por sí solo no demuestra relevancia ni causalidad.
Se mantienen las cifras originales y el presupuesto de inferencias.
La interpretación en lenguaje natural todavía puede contener errores.

Las preguntas inequívocas sobre la edad personal se rechazan localmente
sin inferencia ni consultas de datos. No se aplica esta regla a la edad
de una página ni a otras métricas del sitio.

El visor servido muestra el CTR como porcentaje y la posición media con
dos decimales (solo presentación). La metodología repetida de búsqueda
temática queda en un desplegable, manteniendo las limitaciones básicas y
los datos de respaldo. El visor portátil no cambia.

### Cuartiles con filtro de clics positivos

En ambos proveedores, «Calcula los cuartiles de clics de las páginas con
clics positivos» se puede resolver sin inferencia. También se admite «Vale,
hazlo solo de las que sí tienen clics» si la última pregunta del contexto
activo pide inequívocamente cuartiles de todas las páginas del sitio por
clics o impresiones. Se conserva esa métrica, se recalcula con el intervalo
actual y se filtra por clics totales por página mayores que cero antes de
calcular Q1/Q2/Q3 y el cuarto superior. No se filtran las filas individuales
ni únicamente las páginas mostradas. No se extrapola esta regla a cohortes
temáticas o seguimientos ambiguos: mantienen la vía general. Las páginas
sin observaciones no se convierten en ceros.

### Filtros de población, composición y continuidad temporal

La operación `filtered_quartiles` admite una subcadena literal de la URL
(sin buscar en títulos) y la condición de clics totales positivos, por
separado o conjuntamente. La comparación de URL ignora mayúsculas ASCII;
`%` y `_` son caracteres literales, no comodines. Se calculan los
cuantiles de la población completa después de sumar por página y aplicar
los filtros. El límite de presentación no interviene en ese cálculo.
Los filtros deben corresponder a la petición actual; no se presupone que
una nueva restricción conserve todos los filtros de consultas anteriores.

El plan `metric_batch` permite dos o tres tablas independientes de
métricas del sitio, páginas, consultas o días, con filtros exactos
explícitos. Se ejecuta dentro del mismo ámbito y presupuesto de respuesta,
sin una inferencia adicional para presentar cada tabla. No sustituye a
un lenguaje de composición arbitraria: las combinaciones no admitidas
mantienen la vía general. Una solicitud expresa de dos o tres tablas
no se debe cerrar con menos referencias a tablas verificadas.

Las operaciones especializadas de tendencia y estructura están disponibles
en ambos planificadores y en la vía general. Las medias móviles temporales
requieren días consecutivos y no limitados; no se consideran dos días
observados separados por un día ausente como una ventana consecutiva.
Los resultados diarios agrupados por intervalos de varios días tampoco
se presentan como una serie diaria completa.

Un seguimiento que menciona expresamente la misma página puede recuperar
una URL literal única de una cadena contigua de preguntas sobre esa página.
Se usan las fechas seleccionadas en el nuevo turno, no las anteriores.
Si la referencia no es inequívoca, no se acepta un plan directo que
amplíe silenciosamente el ámbito al sitio entero.

La mención de una propiedad `sc-domain:` distinta de la seleccionada
se rechaza sin inferencia; la protección de ámbito del servidor sigue
siendo obligatoria. Las explicaciones conceptuales de CTR, posición,
cobertura y diferencia entre clics y visitas disponen de una vía acotada
sin métricas inventadas del sitio.

### Revisión SEO estructurada

En las peticiones admitidas de recomendaciones SEO para una cohorte de
páginas, Python selecciona una fila prioritaria por impresiones observadas
(descendente) y CTR (ascendente) en caso de empate, con el orden de la tabla
como desempate final. No es una estimación de crecimiento. La segunda
inferencia selecciona entre una y cinco comprobaciones (intención de búsqueda, título y fragmento,
contenido, enlaces internos, indexación o seguimiento). Las referencias
deben corresponder a filas con impresiones positivas observadas; no se
admiten números inventados, texto libre ni referencias externas.

Python calcula las comparaciones de impresiones, CTR y posición media
entre las filas elegibles, conserva los empates y redacta las observaciones.
La prioridad responde a esa heurística de exposición, no a una predicción de mejora.
Las comprobaciones son propuestas de investigación, no causas demostradas.
La tabla muestra los números de fila a los que se refiere la respuesta,
sin modificar las mediciones originales.

Si la salida no cumple el esquema, está incompleta o las referencias no son
válidas, se conserva el diagnóstico original y, si hay tiempo y evidencia
suficiente, se genera una revisión automática de respaldo, sin reintento
ni tercera llamada. Conserva la primera comprobación válida de cada fila,
descarta las referencias inválidas y añade comprobaciones de intención de
búsqueda para completar el respaldo hasta cinco filas. No estima el
potencial real ni inventa causas. Se identifica expresamente como respaldo, mantiene el
estado de interpretación incompleta y no contamina el contexto posterior.
Los errores de transporte, presupuesto o plazo conservan sus avisos. Se mantiene la interpretación en texto
libre para otras operaciones admitidas y el agente general para análisis
que no cubre esta vía. El límite de salida de la revisión SEO es de 768
tokens en Local y 2048 en Cloud (incluido razonamiento), o el máximo
configurado si es menor, dentro del presupuesto y plazo ya establecidos.
Cloud conserva la autorización explícita y los controles de privacidad.
No se modifica el visor portátil.
