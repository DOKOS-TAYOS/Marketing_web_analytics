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
