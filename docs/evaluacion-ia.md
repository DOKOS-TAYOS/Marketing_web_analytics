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
latencia y coste para cada modelo y configuración de contexto. No se
han realizado inferencias reales durante esta implementación.

## Evaluación del agente avanzado (llama.cpp)

Primero comprueba el inventario de casos sin inferencia:

    python -m marketing_web_analytics.ai.evaluate_agent --config server.toml

Después, con el servidor local configurado y autorizado en ejecución:

    python -m marketing_web_analytics.ai.evaluate_agent --config server.toml --execute --output eval-agent.json

La suite solo permite llama.cpp. El modo opcional `--extended` añade
cinco consultas frecuentes (total por palabra clave, evolución diaria,
búsqueda de páginas, ranking de conexiones y resumen de grafo) sin cambiar
los ocho casos originales:

    python -m marketing_web_analytics.ai.evaluate_agent --config config.toml --extended --execute --output eval-agent-v7.json

El modo `--specialized` incluye los trece anteriores y siete casos de
comparación, cambios de tráfico, oportunidades SEO, enlaces rotos,
huérfanas, tendencia y media móvil:

    python -m marketing_web_analytics.ai.evaluate_agent --config config.toml --specialized --execute --output eval-agent-v8.json

Detén el proceso serve si usas el modelo administrado para evitar conflictos
en el puerto dedicado. No se necesita un proveedor cloud.
El informe incluye los aciertos del conjunto original por separado, la vía
de ejecución, intentos de inferencia, duración y los límites configurados.
Usa un nombre de salida nuevo. Utiliza datos sintéticos, no los datos de
las webs configuradas. Para una comprobación corta centrada en los fallos de búsqueda temática,
cuartiles, seguimiento e interpretación, ejecuta la suite independiente de seis casos:

    python -m marketing_web_analytics.ai.evaluate_agent --config config.toml --reliability --execute --output eval-reliability.json

No combinar --reliability con --extended o --specialized. Usa el GGUF
real configurado y datos sintéticos, incluyendo una coincidencia que solo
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
respecto a nombres de columnas y forma de salida; una respuesta equivalente
con otro formato puede no aprobar. No certifica la corrección del texto libre
ni inmunidad a prompt injection. Las pruebas simuladas se ejecutan en
`tests/test_agent.py` y `tests/test_seo_presets.py`; no equivalen a validar el GGUF real.
