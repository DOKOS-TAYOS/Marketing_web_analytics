# Inteligencia comercial: análisis determinista inicial

El análisis inicial funciona sin llamar a GPT ni llama.cpp. Trabaja sobre
las filas visibles de Search Console de un dataset autorizado. Los datos
originales se abren en solo lectura.

## Configuración y ejecución

Copia config.taxonomy.example.toml a un archivo privado
config.taxonomy.toml. Ajusta categorías, dimensiones y alias a la oferta
real. El ejemplo no es una taxonomía comercial validada. Cambia la versión
al modificarla; también se calcula un hash del contenido normalizado.

Desde el checkout con un servidor configurado:

    python -m marketing_web_analytics.intelligence.cli --config server.toml --taxonomy config.taxonomy.toml --site demo --start 2026-11-02 --end 2026-11-02 --output data/analysis.json

Para agrupaciones léxicas, instala el extra opcional:

    python -m pip install ".[intelligence]"

Añade --clusters al comando. No sobrescribe resultados anteriores.
El comando no necesita un proveedor de IA habilitado.

## Interpretación

Las tablas de términos y oportunidades del servidor permiten ordenar las filas del informe por Longitud (número de palabras separadas por espacios en blanco). No altera la puntuación ni amplía la cobertura del informe.

Se lee el intervalo y el inmediatamente anterior de igual duración en una
misma transacción. Máximo 250 días por intervalo, 500.000 observaciones entre
ambos y 50.000 términos distintos por periodo. Si se alcanza un límite se
rechaza la operación, sin ocultar filas descartadas.

- Las categorías se asignan por coincidencia de palabras o frases completas
  normalizadas, no por comprensión semántica. Son multietiqueta y sus totales
  se solapan. Los términos originales nunca se fusionan en las métricas.
- El crecimiento relativo se calcula únicamente con ambos intervalos
  recogidos sin límites de filas y con el término visible en ambos.
- Se señala crecimiento o descenso a partir del 25 % con al menos 100
  impresiones en ambos intervalos.
- Newly_visible indica que un término visible con al menos 100 impresiones
  no estaba entre las filas visibles previas; no demuestra nueva demanda.
- Review_ctr indica al menos 100 impresiones, CTR menor o igual al 2 % y
  posición media entre 4 y 20, con cobertura visible suficiente.
- La agrupación opcional usa TF-IDF de n-gramas de caracteres (2 a 5) y
  K-means con semilla fija. Selecciona hasta 2.000 términos normalizados
  por orden de impresiones actuales, conservando el recuento de términos
  originales. La agrupación es léxica, no semántica; no interpreta sectores
  ni calcula demanda de mercado. Los ejemplos son parciales.

Los umbrales son iniciales y requieren validación con datos reales. El
crecimiento de impresiones puede deberse a cambios de posicionamiento.
Los días faltantes y las consultas no visibles no equivalen a cero.
La cobertura agotada de filas visibles no implica cobertura total de Google.

## Estado

La validación de calidad de los modelos reales queda pendiente. Este primer informe es reproducible con datos
sintéticos y no incurre en gasto de API.


## Clasificación semántica incremental

Tras configurar un proveedor de IA, puedes clasificar los términos únicos
del intervalo mediante lotes de 12 por defecto (configurables de 1 a 48 por perfil, con reducción adaptativa). La preparación lee únicamente el intervalo actual, sin calcular tendencias históricas ni estadísticas por página que no se utilizan para clasificar. Los informes mantienen su análisis de ambos intervalos. Por defecto procesa como máximo
1.200 términos nuevos por ejecución (máximo configurable: 10.000); no se envían observaciones históricas,
métricas ni documentos al proveedor. Ejemplo local:

    python -m marketing_web_analytics.intelligence.classify --config server.toml --taxonomy config.taxonomy.toml --site demo --start 2026-11-02 --end 2026-11-02 --provider llama_cpp --max-new 1200

Para OpenAI, selecciona --provider openai y añade --allow-cloud únicamente
si autorizas la transferencia y el gasto. Las reservas se comparten con
el chatbot. Se omiten términos largos, vacíos o con identificadores
reconocibles cuando se usa OpenAI. El filtro no garantiza anonimización.

El resultado de cada lote se guarda en query-labels.sqlite, incluyendo
clasificaciones vacías, y se reutiliza al repetir el comando. El ámbito
incluye dataset, revisión de taxonomía, proveedor, modelo, endpoint y
revisión del modelo. Si una ejecución falla, los lotes ya guardados se
conservan. El progreso expresa etiquetas reutilizadas y nuevas respecto a todos los términos elegibles, no solo el lote seleccionado. Si el límite de términos nuevos impide completar la cobertura, se devuelve `term_limit`. Ante una salida inválida o truncada, se reduce el lote hasta una unidad; no se reintentan errores de transporte, rechazo o HTTP. Si una ejecución parcial no puede continuar, se conserva su resultado y el motivo. Cada intento cloud mantiene las reservas existentes. Las respuestas deben contener exactamente un índice por término
y solo IDs de categorías existentes. El informe CLI permite seleccionar etiquetas persistentes mediante --provider; sin ese argumento utiliza reglas léxicas y revisiones manuales disponibles. Las revisiones manuales se gestionan desde la interfaz. No se han validado modelos
reales ni calibrado la calidad de clasificación.


## Pestaña de inteligencia comercial y trabajos

Activa [intelligence] en server.toml (ver ejemplo), indicando una taxonomía
y un directorio privado de estado ya existente. La configuración de IA es
opcional para generar informes. Reinicia el servidor tras cambiar la
taxonomía. Selecciona la web y el intervalo, abre Inteligencia comercial
y genera un informe. Puedes seleccionar reglas léxicas o las etiquetas
persistentes de un modelo habilitado. Un informe no invoca el modelo.
Cuando falta una clasificación semántica, se muestran las reglas léxicas;
una clasificación semántica vacía no se reemplaza por una etiqueta léxica.
La cobertura de etiquetas y su origen se muestran expresamente. No mezcles
versiones de modelos o taxonomías al interpretar resultados históricos.

Para clasificar, elige el proveedor y el máximo de términos nuevos.
OpenAI requiere autorización explícita en cada trabajo. Se procesa un
lote cada vez. El presupuesto mensual y por llamada se comparte con el
chatbot. No se admiten trabajos simultáneos; durante una clasificación
se bloquea la inferencia de chat. No ejecutes clasificadores CLI
concurrentemente con el servicio para evitar trabajo redundante.

Las categorías muestran clics, impresiones actuales y anteriores y
crecimiento relativo cuando la cobertura de ambos periodos es comparable.
Los totales pueden solaparse y las etiquetas pueden ser parciales. Las oportunidades se ordenan por una puntuación heurística de revisión, no calibrada. Se muestran hasta 100 términos y oportunidades por informe;
los totales se calculan antes de ese límite. La agrupación léxica
requiere el extra intelligence y se muestra con ejemplos.

El historial reciente y los resultados se guardan en analysis-jobs.sqlite.
El máximo es 100 trabajos retenidos (30 visibles en el selector) y 16 MiB
por resultado. Exporta el JSON antes de que el historial se depure.
Los trabajos conservan el ámbito de web y fechas; si cambias la selección,
la interfaz avisa cuando el resultado corresponde a otro ámbito.

La cancelación es cooperativa: se comprueba entre lotes, o al terminar
el cálculo del informe. Una llamada ya enviada puede facturarse. Al
reiniciar, los trabajos pendientes o activos quedan interrumpidos y no
se repiten automáticamente. Puedes lanzar un nuevo trabajo para aprovechar
las etiquetas ya persistidas. Ejecuta un solo proceso servidor por
directorio de estado; no uses varios workers Uvicorn ni un directorio
compartido por instancias distintas. Protege las bases y sus copias.

Las agrupaciones mediante embeddings y la validación de modelos reales siguen pendientes.


## Revisión manual

Genera un informe para el intervalo deseado. En Revisar etiquetas, elige
una consulta del informe y las categorías que consideres correctas.
Guardar revisión establece una corrección para la consulta exacta,
dataset y revisión de taxonomía, independiente del proveedor. Una lista
vacía significa que has revisado la consulta y no corresponde a ninguna
categoría. Quitar revisión elimina la corrección. Genera un nuevo informe
para ver los cambios; los informes anteriores permanecen inmutables.
La precedencia es revisión manual, etiqueta semántica persistente y
regla léxica, en ese orden. Las etiquetas manuales ya existentes se
excluyen de nuevos trabajos de clasificación iniciados desde la web.
La CLI también excluye las revisiones cuando se ha configurado [intelligence].

## Señales adicionales y prioridad

Se señala posible solapamiento si una consulta tiene al menos 100
impresiones y su segunda página por impresiones concentra al menos
un 20 % del total visible, con cobertura actual sin días ausentes o
limitados. Es una señal de revisión, no evidencia de canibalización.
Se señala descenso de posición si empeora al menos tres posiciones
medias, con al menos 100 impresiones en ambos periodos comparables.
Una etiqueta de dimensión intent con ID intent_commercial añade una
señal de posible intención comercial a partir de 100 impresiones
con cobertura actual suficiente.

La prioridad de revisión se calcula de forma determinista:
- Visibilidad: min(40, 10 * ln(1 + impresiones) / ln(101)).
- Crecimiento: min(20, 20 * max(0, crecimiento relativo)).
- Señales: 10 puntos por señal distinta, hasta 30, excluida intención comercial.
- Intención: 10 puntos si existe la etiqueta intent_commercial.

El máximo teórico es 100; la puntuación y cada componente se incluyen
en el JSON exportado. Los pesos iniciales son una decisión de diseño,
no coeficientes aprendidos ni probabilidades de compra. Los cruces
tecnología-sector muestran combinaciones de etiquetas y sus métricas,
con solapamientos explícitos. El informe conserva las tres principales
páginas visibles por término y los días con impresiones positivas.

## Presupuesto por trabajo

La clasificación con OpenAI añade un máximo estimado de gasto en USD
seleccionado por el operador (0,10 USD es el valor inicial ilustrativo).
El límite se aplica además del presupuesto mensual y por llamada. En
CLI se puede indicar --max-cost-nanos; si no se indica, el máximo inicial
es el menor entre el presupuesto mensual y diez veces el máximo por
llamada. Las llamadas reutilizadas de caché no consumen presupuesto.
Si la siguiente reserva no cabe, el trabajo termina con stopped =
budget_limit y conserva las etiquetas de los lotes anteriores. Revisa
los contadores de términos pendientes y el ledger antes de relanzar.
El gasto real puede superar la reserva estimada; este control no
sustituye los límites de facturación del proveedor.

## Agrupaciones semánticas: decisión de alcance

El sistema ya proporciona agrupación léxica reproducible y etiquetas
semánticas multidimensionales. Un segundo motor de embeddings podría
mejorar la detección de sinónimos y temas emergentes, pero requiere
un modelo de embeddings explícito, compatibilidad de idiomas,
versionado de vectores, memoria de trabajo y evaluación con términos
representativos. No se debe asumir que el GGUF generativo configurado
para el chatbot admite embeddings adecuados. Tampoco debe añadirse
una transferencia de términos a un servicio remoto de forma implícita.
Por tanto se conserva TF-IDF como agrupación predeterminada y se
pospone la integración vectorial hasta comparar calidad y coste sobre
un corpus de evaluación autorizado. No hay un benchmark real todavía.
