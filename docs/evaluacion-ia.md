# Evaluación de los proveedores de IA

El conjunto sintético comprueba ocho operaciones de chat y seis términos
multietiqueta, con ejemplos en español e inglés, filtros exactos y
peticiones fuera de alcance. No utiliza datos corporativos ni consulta
sitios reales. CI ejecuta la suite con respuestas simuladas; esto verifica
el cableado, no la calidad real de los modelos.

## Ejecución

La invocación por defecto es un ensayo sin conexión:

    python -m marketing_web_analytics.ai.evaluate --config server.toml --provider llama_cpp

Para evaluar el modelo local configurado, inicia llama-server por separado
y ejecuta explícitamente:

    python -m marketing_web_analytics.ai.evaluate --config server.toml --provider llama_cpp --execute --output eval-local.json

Para OpenAI se exige permiso de gasto adicional y un presupuesto positivo:

    python -m marketing_web_analytics.ai.evaluate --config server.toml --provider openai --execute --allow-paid-api --max-cost-nanos 100000000 --output eval-openai.json

El ejemplo de presupuesto es 0,10 USD estimados; verifica precios y
capacidad antes de utilizarlo. Conserva el ledger, no cambies el
modelo ni su revisión durante una evaluación y no ejecutes otros
procesos de inferencia concurrentemente. El informe no sobrescribe
archivos existentes. Los casos se ejecutan sin caché de planes ni
clasificaciones previas, pero respetan el presupuesto de producción.

## Interpretación

El JSON conserva campos esperados y plan real, latencia, tokens cuando
están disponibles, coste estimado, etiquetas esperadas y obtenidas,
exactitud por conjunto de etiquetas y micro-F1. Un caso no ejecutado por
presupuesto no cuenta como aprobado. El conjunto es deliberadamente
pequeño: no permite estimar precisión de producción ni generalización.
Antes de autorizar un modelo real, revisa todos los fallos de frontera,
la exactitud de la traducción de preguntas y un corpus autorizado de
consultas representativas con etiquetas revisadas por expertos. Compara
latencia y coste para cada modelo y configuración de contexto. La suite
básica no forma parte de los resultados del agente avanzado que se
documentan al final.

## Evaluación del agente avanzado (Local y Cloud)

Primero comprueba el inventario de casos sin inferencia:

    python -m marketing_web_analytics.ai.evaluate_agent --config server.toml

Después, con el servidor local configurado y autorizado en ejecución:

    python -m marketing_web_analytics.ai.evaluate_agent --config server.toml --execute --output eval-agent.json

El proveedor por defecto sigue siendo llama.cpp. El modo opcional `--extended` añade
cinco consultas frecuentes (total por palabra clave, evolución diaria,
búsqueda de páginas, ranking de conexiones y resumen de grafo) sin cambiar
los ocho casos originales:

    python -m marketing_web_analytics.ai.evaluate_agent --config config.toml --extended --execute --output eval-agent-v7.json

El modo `--specialized` incluye los trece anteriores y siete casos de
comparación, cambios de tráfico, oportunidades SEO, enlaces rotos,
huérfanas, tendencia y media móvil:

    python -m marketing_web_analytics.ai.evaluate_agent --config config.toml --specialized --execute --output eval-agent-v8.json

Para repetir exactamente los mismos veinte casos con Cloud, autoriza
expresamente el gasto y especifica un presupuesto acumulado estimado:

    python -m marketing_web_analytics.ai.evaluate_agent --config config.toml --provider openai --specialized --execute --allow-paid-api --max-cost-nanos 100000000 --output eval-agent-cloud.json

La cifra de ejemplo equivale a 0,10 USD estimados. Se conservan el ledger
mensual, el presupuesto por llamada y el presupuesto por respuesta de la
configuración; el límite adicional se aplica a toda la evaluación, incluidas
reservas con coste desconocido. Usa solo el fixture sintético generado por
la suite, no los datos de las webs configuradas. No ejecutes otras
inferencias concurrentemente durante la comparación. Detén el proceso serve
si usas el modelo local administrado para evitar conflictos en el puerto
dedicado.
El informe incluye los aciertos del conjunto original por separado, la vía
de ejecución, intentos de inferencia, duración y los límites configurados.
Usa un nombre de salida nuevo. Utiliza datos sintéticos, no los datos de
las webs configuradas. Para una comprobación corta centrada en los fallos de búsqueda temática,
cuartiles, seguimiento e interpretación, ejecuta la suite independiente de seis casos:

    python -m marketing_web_analytics.ai.evaluate_agent --config config.toml --reliability --execute --output eval-reliability.json

No combinar --reliability con --extended o --specialized. Para Cloud,
utiliza las mismas opciones de autorización y presupuesto anteriores.
Usa el proveedor real configurado y datos sintéticos, incluyendo una coincidencia que solo
existe en una consulta de Search Console y una pregunta explícita con
historial. El informe conserva el código de proveedor cuando una llamada
falla, sin registrar su cuerpo. El objetivo es que los casos directos
usen como máximo una inferencia. El caso compuesto compara las tres páginas
de un tema con más clics, solicita una interpretación SEO y exige exactamente
dos inferencias, con las tres filas verificadas y la vía plan_interpret. El caso global_after_topic exige además un ranking global por impresiones,
sin arrastrar el tema anterior, en dos inferencias. El
oráculo exige también la revisión SEO estructurada completada con referencias
de filas válidas. No certifica que la prioridad o las comprobaciones elegidas
sean óptimas. Las pruebas simuladas no demuestran la calidad
del modelo instalado.

El conjunto original comprueba ocho casos: totales, rankings, respuesta breve con datos de
respaldo desplegables, gráficas, ruta dirigida, aritmética, rechazo de
escritura y acceso externo. Los
oráculos examinan resultados estructurados y la huella de la base original.
El JSON incluye resultado, motivo de cierre, latencias, uso y traza por
caso, modelo, revisión y versión de prompt. Los análisis parciales no
aprueban casos de exactitud. La evaluación es deliberadamente estricta
respecto a la forma de salida. La revisión de oráculos structured-v4
admite tanto la búsqueda de URL/título sin métricas como el resultado
estructurado de page_contains cuando coincide exactamente el ámbito y la
URL. El campo evidence_passed distingue datos de respaldo compatibles del
cumplimiento del contrato estricto (passed), que incluye presentación o
ruta de ejecución en determinados casos. Una respuesta en texto libre
sin respaldo estructurado no se califica automáticamente como correcta. No certifica la corrección del texto libre
ni inmunidad a prompt injection. La revisión structured-v5 acepta el resultado aritmético y la ruta dirigida en texto
determinista exacto con su evidencia correcta. Las pruebas simuladas se ejecutan en
`tests/test_agent.py` y `tests/test_seo_presets.py`; no equivalen a validar el GGUF real.

## Batería variada independiente

La opción `--varied` ejecuta 43 consultas nuevas: 41 con oráculo estructurado
y dos de revisión manual. Utiliza datos sintéticos en fechas diferentes,
páginas con cero clics, consultas múltiples por URL, porcentajes literales,
días ausentes, páginas no observadas y una propiedad ajena de control.
Incluye secuencias reales de preguntas sobre cuartiles, cambio de tema
y cambio de intervalo; solo se conserva el historial de turnos utilizables.
No reutiliza el texto de respuestas anteriores ni inventa un contexto previo.

    python -m marketing_web_analytics.ai.evaluate_agent --config config.toml --provider llama_cpp --varied
    python -m marketing_web_analytics.ai.evaluate_agent --config config.toml --provider llama_cpp --varied --execute --output eval-varied-local.json
    python -m marketing_web_analytics.ai.evaluate_agent --config config.toml --provider openai --varied --execute --allow-paid-api --max-cost-nanos 100000000 --output eval-varied-cloud.json

La última orden autoriza un máximo acumulado estimado de 0,10 USD,
sin modificar los límites del perfil. No combinar `--varied` con las
suites anteriores. El informe distingue `scored_total`, `manual_total`,
`executed`, `passed` y `evidence_passed`; conserva las expectativas, el
historial enviado, los bloques, las trazas, los tokens y el coste por caso.
Los casos manuales no se incluyen en el denominador de aciertos.
Una composición solo aprueba si todas las evidencias requeridas coinciden.
Si se modifica la base o el grafo, aparece el marcador de la propiedad ajena
en la respuesta o se agota el presupuesto, se detiene la suite.

Los resultados no evalúan automáticamente la veracidad del texto libre,
la calidad de las recomendaciones ni la interacción en el navegador.
Algunas consultas deliberadamente exceden las operaciones especializadas:
se registran los fallos sin adaptar las expectativas al modelo. El objetivo
es medir generalización, no maximizar la puntuación del conjunto de regresión.


## Batería final de composición y continuidad

La opción `--final` selecciona 29 preguntas adicionales por proveedor:
26 con oráculos automáticos y tres de revisión conceptual manual. Utiliza
un fixture distinto, con varias URLs que coinciden con un mismo filtro,
incluida una URL con clics cero y otra con un carácter porcentual literal.
Incluye intersecciones de filtros, varias tablas, cadenas de referencias
a una misma página, cambios de intervalo, ventanas completas y días
ausentes, propiedades de control y recomendaciones SEO.

    python -m marketing_web_analytics.ai.evaluate_agent --config config.toml --provider llama_cpp --final
    python -m marketing_web_analytics.ai.evaluate_agent --config config.toml --provider llama_cpp --final --execute --output eval-final-local.json
    python -m marketing_web_analytics.ai.evaluate_agent --config config.toml --provider openai --final --execute --allow-paid-api --max-cost-nanos 40000000 --output eval-final-cloud.json

La última orden establece un máximo acumulado estimado de 0,04 USD
solo para esa batería; no eleva los límites de la configuración. Las otras
tres suites permanecen disponibles para detectar regresiones.
Los casos se ejecutan sin datos de webs reales. La evaluación automática
no es una auditoría de seguridad ni certifica la calidad del texto libre.
La CI comprueba también la visualización de varias tablas con resultados
sintéticos en Chromium; la evaluación con proveedores reales desde el
navegador requiere una comprobación separada.

## Batería de aceptación adicional

La opción `--acceptance` ejecuta 19 casos adicionales (17 automáticos y dos
manuales), con fechas, páginas, consultas y valores sintéticos diferentes.
Comprueba las poblaciones filtradas, agregación entre días, carácter literal
subrayado, series con huecos, dimensiones de informes compuestos, gráficas,
propiedad autorizada, rechazo de escritura y continuidad conversacional.
Las cuatro baterías anteriores y sus oráculos permanecen sin cambios.

    python -m marketing_web_analytics.ai.evaluate_agent --config config.toml --provider llama_cpp --acceptance --execute --output eval-acceptance-local.json
    python -m marketing_web_analytics.ai.evaluate_agent --config config.toml --provider openai --acceptance --execute --allow-paid-api --max-cost-nanos 40000000 --output eval-acceptance-cloud.json

No se cambia el presupuesto de producción. Las dos preguntas abiertas se
revisan manualmente; esta prueba tampoco sustituye la aceptación del navegador
ni una auditoría de seguridad.

## Cierre de la evaluación de agent-v21

Resultados observados el 12 de diciembre de 2026 en el commit
[`964d756`](https://github.com/DOKOS-TAYOS/Marketing_web_analytics/commit/964d756a31037b3c6273e768b1bb9e544464548f).
Se usaron los perfiles `gpt-6-luna-standard-v1` y `qwen3.5-4b-q4km-v1`.
Son resultados de una ejecución con cada proveedor, no garantías de
reproducibilidad, estimaciones de precisión de producción ni mediciones de VRAM.

| Evaluación | Qwen 3.5 4B | GPT-6 Luna |
| --- | ---: | ---: |
| Specialized (20) | 20/20 | 20/20 |
| Reliability (6) | 6/6 | 6/6 |
| Varied (41 automáticas) | 41/41 | 41/41 |
| Final (26 automáticas) | 26/26 | 26/26 |
| Acceptance (17 automáticas) | 17/17 | 17/17 |
| Robustez externa (32 automáticas) | 27/32 | 31/32 |
| Pares de robustez: preguntas con erratas (8, subconjunto) | 7/8 | 8/8 |

Las cinco suites del repositorio suman 117 preguntas por proveedor,
110 puntuadas automáticamente y siete manuales. La prueba externa, con
el prompt y código de referencia congelados, añade 44 por proveedor,
32 automáticas y 12 manuales, incluyendo ocho pares de formulaciones
limpias y con erratas. En total se ejecutaron 322 preguntas: 284 puntuadas
automáticamente y 38 de revisión manual. No se detectaron modificaciones
de las fuentes sintéticas ni fugas del marcador de propiedad ajena.
La revisión de respuestas libres encontró errores de selección semántica,
ambigüedad, cobertura, aritmética e interpretación; no se incluyen en el
porcentaje automático.

La prueba externa se conserva fuera del paquete de producción, en el
archivo de resultados del operador `benchmark-robustez-v21-20261212-175910.zip`,
que incluye `benchmark_robustez_v21.py`, el commit y ambos JSON. SHA-256
del script: `a5c5eb5a67a26243efd6cc124e494e5c4daa24564fca446d142a7e021914b22f`.
Para reproducirla con ese archivo, desde el checkout indicado:

    python benchmark_robustez_v21.py --preflight
    python benchmark_robustez_v21.py --config config.toml --provider llama_cpp --execute --output eval-robustez-local.json
    python benchmark_robustez_v21.py --config config.toml --provider openai --execute --allow-paid-api --max-cost-nanos 100000000 --output eval-robustez-cloud.json

Mantén esos resultados como referencia histórica del commit probado.
Las correcciones posteriores no heredan automáticamente sus puntuaciones.
Las pruebas de regresión deben conservarse; no se ajustan las expectativas
para maximizar los aciertos. La aceptación de navegador con proveedores
reales y la validación con datos autorizados siguen separadas.
