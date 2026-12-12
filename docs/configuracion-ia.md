# Configuración de IA

**[Instala primero el workspace](puesta-en-marcha.md#c-servidor-local).**
La [plantilla principal](../config.workspace.example.toml) contiene los
dos perfiles completos. El asistente acepta --providers both/local/cloud/none
y --managed-wsl; no instala ni descarga modelos automáticamente.
Al abrir el panel se selecciona Cloud si existe, Local si solo hay llama.cpp
y IA apagada si no hay perfiles. Cambiar la selección no ejecuta inferencia.
No hay fallback entre proveedores.

## Ajustes recomendados

| Parámetro | GPT-6 Luna | Qwen 3.5 4B |
| --- | --- | --- |
| Modelo | gpt-6-luna | qwen3.5-4b |
| Razonamiento | low | control del GGUF/llama.cpp |
| Salida máx. | 8192 | 4096 |
| Clasificación: términos/lote | 24 | 12 |
| Clasificación: tokens máx. | 4096 | 2048 |
| Timeout por llamada | 120 s | 120 s |

El agente avanzado tiene 12 llamadas como máximo y plazo cooperativo de
300 s. La caché está desactivada. Los valores reproducen los ajustes
documentados del proyecto (PR #51 y #58) y una propuesta de límites
operativos; no son una medida de calidad del modelo real.
Cambia revision al cambiar modelo/GGUF, cuantización o configuración.

## GPT-6 Luna

1. Activa [ai.openai] y descomenta OPENAI_API_KEY en .env; introduce
   la clave de un proyecto dedicado. Si no usas OpenAI, elimina
   el bloque y deja los tres límites de presupuesto a cero.
2. Confirma la disponibilidad del modelo y las tarifas de tu cuenta.
   El ejemplo usa [GPT-6 Luna estándar](https://developers.openai.com/api/docs/models/gpt-6-luna),
   0,10 USD entrada, 0,01 entrada caché y 0,50 salida por millón de tokens
   (precios estándar de contexto corto comprobados 2026-12-08).
   Las tarifas largas, regionales u otros modos pueden diferir.
3. Revisa el presupuesto y consentimiento de transferencia antes de usar
   Cloud. El adaptador usa https://api.openai.com/v1/responses y store=false,
   que no equivale a garantía de retención cero.

Los valores monetarios son enteros en milmillonésimas de USD:
monthly_budget_nanos = 5000000000 (5 USD),
per_call_budget_nanos = 50000000 (0,05 USD),
agent_budget_nanos = 250000000 (0,25 USD por respuesta avanzada).
Una tarifa de 0,10 USD/millón = input_rate 100.
Estos son límites de la aplicación, no de la factura del proveedor.
Configura también controles de gasto en OpenAI y revisa la factura.
La reserva de cada llamada se liquida cuando el uso es válido; si el
consumo es desconocido mantiene la reserva. Reiniciar no la elimina.
Con los tres límites a cero se impiden llamadas pagadas. El consentimiento
por operación permanece obligatorio. Una suscripción ChatGPT no sustituye
la facturación de API.

## llama.cpp

Si ya tienes llama-server, arráncalo en loopback con el GGUF compatible
con salida estructurada y comprueba el identificador real:

~~~powershell
(Invoke-RestMethod http://127.0.0.1:8080/v1/models).data
~~~

Ajusta model, revision y base_url en [ai.llama_cpp]. No expongas
llama-server directamente a Internet. Para otro equipo utiliza HTTPS
privado autorizado y MWA_LLAMA_API_KEY si procede.

En Windows con WSL2 y NVIDIA, el modo administrado opcional utiliza
Qwen3.5-4B-GGUF Q4_K_M, 16384 tokens de contexto, 99 capas GPU, 4 hilos
y apagado tras 300 s sin uso. Ejecuta una vez
`.\scripts\install_llama_wsl.ps1` y activa [ai.llama_cpp.launch] del
ejemplo (o --managed-wsl al preparar un nuevo config). No mantengas un
llama-server independiente en ese mismo puerto. No necesitas instalar
otra copia si tu servidor ya funciona. [Guía WSL/CUDA](instalacion-llama-wsl.md).
Prueba el modo básico antes del avanzado y ajusta contexto y salida a
tu hardware; no se garantiza que un modelo pequeño resuelva todo.

## Caché y protección de datos

La caché es optativa y está desactivada en el ejemplo. Cuando se habilita,
guarda planes validados en SQLite durante siete días, con un máximo de
10.000 entradas. Su clave incluye el proveedor, modelo, revisión, esquema,
instrucciones, contexto y ámbito del dataset. Cambia la revisión al sustituir
el GGUF, su plantilla o un alias. Las etiquetas semánticas persistentes incorporan el dataset, proveedor,
modelo, endpoint, revisión y hash de taxonomía; las correcciones manuales
son independientes del modelo.

No guarda el texto original de la pregunta como columna, pero los planes
pueden contener filtros sensibles. Protege la carpeta y sus copias. Para
borrar la caché, detén el proceso y retira exclusivamente ai-cache.sqlite y
sus archivos auxiliares. No borres ai-usage.sqlite para resetear el gasto.

El chatbot envía al modelo la pregunta, las fechas seleccionadas y, si existe, hasta cuatro turnos previos compactos (preguntas y planes, no resultados numéricos ni la base de datos). El historial reside en el navegador (localStorage sin cifrar si está habilitada la persistencia); no se persiste una conversación en el servidor. Para OpenAI, se exige autorización explícita de todo el contexto y se rechazan
algunos identificadores reconocibles. Este filtro no detecta toda la
información sensible. No envíes datos corporativos no autorizados, secretos
ni datos personales. Si no puedes autorizar la transferencia, usa un modelo
local autorizado o desactiva la IA.

## Estado

La instalación y los contratos simulados se han comprobado en CI. Los
perfiles GPT-6 Luna y Qwen 3.5 4B Q4_K_M se han evaluado también con
inferencias reales sobre datos sintéticos el 12 de diciembre de 2026.
Consulta los resultados, commit y límites en [evaluación de IA](evaluacion-ia.md#cierre-de-la-evaluación-de-agent-v21).
La aceptación interactiva con proveedores reales y datos autorizados
sigue siendo una comprobación separada. El frontend permite elegir los perfiles configurados; no modifica secretos ni endpoints. Véase [manual de chatbot](manual-chatbot.md).


## Endpoint HTTPS privado

Si llama.cpp usa un certificado de una CA privada, configura ca_file en
[ai.llama_cpp] con la ruta al certificado PEM de esa CA (relativa a
server.toml o absoluta dentro del contenedor). El certificado debe estar
autorizado por el administrador y corresponder al hostname del endpoint.
Se valida TLS y el nombre del servidor; no existe un modo de ignorar
errores de certificado. No incluyas claves privadas en ca_file. La
configuración personalizada no se aplica a OpenAI.

El modo avanzado del chatbot utiliza el mismo proveedor estructurado y las mismas reservas, pero aplica además el límite acumulado de una respuesta, no usa la caché de planes y solicita autorización explícita de transferencia de resultados si se elige OpenAI.

En `[ai]`, `agent_budget_nanos` permite separar el presupuesto acumulado de una respuesta avanzada del presupuesto por llamada. Si se omite, conserva el límite anterior (`per_call_budget_nanos`); no incrementa el gasto sin configuración explícita. Debe estar entre cero y el límite mensual. `agent_max_calls` (2–24, por defecto 12) y `agent_timeout_seconds` (30–600, por defecto 300) regulan la profundidad y el plazo cooperativo del agente.

En `[ai.openai]`, `reasoning_effort` es opcional; usa un valor admitido por el modelo de tu cuenta (por ejemplo, `low` para operaciones estructuradas o `medium` para preguntas más difíciles). `max_output_tokens` admite hasta 32768 y en modelos de razonamiento incluye los tokens internos, no solo el JSON visible. Los ejemplos suben a 8192; los archivos privados existentes no se modifican. Ajusta también el presupuesto por llamada y el timeout, porque reservar más tokens requiere mayor presupuesto. Comprueba el modelo, tarifas y esfuerzos admitidos en https://developers.openai.com/api/docs/guides/reasoning. No se cambia automáticamente de modelo ni de proveedor.

Cada perfil admite `classification_batch_size` (1–48, por defecto 12) y `classification_max_output_tokens` (opcional, no superior a `max_output_tokens`). Así se puede reducir la sobrecarga por lote y separar el límite de salida de la clasificación del chatbot. Los ejemplos cloud prueban 24 términos y 4096 tokens; valida la calidad y el presupuesto antes de aplicarlo a tu modelo. Los archivos privados existentes conservan sus valores y los lotes siguen reduciéndose ante respuestas inválidas. Véase [manual](manual-chatbot.md#análisis-avanzado). No se necesitan nuevas dependencias para las gráficas SVG ni el subconjunto MathML.

## Perfil para modelos locales pequeños

El prompt del plan básico es `chat-plan-v7` y el del agente avanzado
`agent-v21`. Local utiliza un catálogo fijo de intenciones y operaciones frecuentes y
una salida de planificación acotada a 512 tokens; las consultas sencillas
no requieren una segunda generación. Una intención de interpretación admitida
usa una segunda generación de hasta 1536 tokens sobre evidencia acotada,
sin catálogo de herramientas. Para la revisión SEO de una cohorte de páginas,
la segunda generación se limita a 768 tokens y a referencias de filas y
comprobaciones de un catálogo fijo; Python redacta las observaciones verificadas.
Los límites de la configuración siguen siendo
superiores a cualquier límite interno aplicado; no se amplían para esta vía.
Las operaciones de estructura y estadísticas diarias también están disponibles
directamente en el esquema inicial de Local. Las familias siguen disponibles
con un único esquema adicional y el mismo límite de 512 tokens.
No cargan los tres catálogos ni devuelven sus resultados al modelo en sus presets directos.
Cloud usa el mismo compilador y las mismas operaciones deterministas para
consultas admitidas. El plan cloud incluye directamente las operaciones de
las tres familias, sin una segunda selección. Se limita la planificación y
la síntesis cloud a 2048 tokens de salida por llamada (incluido razonamiento),
o al máximo del perfil si es menor; no cambia el modelo, su esfuerzo de
razonamiento, la autorización de transferencia ni los presupuestos. Los
datos no se envían para una segunda inferencia cuando basta el resultado
determinista. El agente general conserva las herramientas y los límites
configurados.
Las peticiones inequívocas de cuartiles por URL, series diarias sin filtros y
algunos totales de la propiedad seleccionada se compilan sin inferencia. Las
órdenes explícitas de escritura se rechazan antes de consultar los datos.

El objetivo de hardware es una RTX 4060 Laptop de 8 GB de VRAM con Qwen
3.5 4B Q4_K_M y una única secuencia. No se aumenta el tamaño del modelo.
La configuración inicial mantiene 16384 tokens de contexto; si falta VRAM,
prueba context_size=8192 y max_output_tokens=2048 (mantén el límite de
clasificación igual o inferior). Una ventana más corta puede limitar los
análisis complejos; no se garantiza que todo el agente general quepa.
Comprueba la evaluación y el pico de VRAM en el propio portátil, con
`nvidia-smi --query-gpu=memory.used,memory.total --format=csv -l 1` en otra
terminal. La evaluación sintética del proveedor local se ha ejecutado,
pero no se han documentado mediciones de VRAM ni una aceptación completa
del navegador en ese equipo.
El adaptador solicita temperatura 0 para las salidas estructuradas locales;
la reproducibilidad exacta no está garantizada por el runtime. Para un GGUF
pequeño, empieza con modo básico y comprueba la evaluación avanzada antes
de habilitarlo en uso habitual. Ajusta la ventana de contexto del servidor
para que quepan el esquema, instrucciones, historial y resultados, y
`max_output_tokens` para el tamaño real de salida. No hay un número de
tokens equivalente garantizado al límite de bytes.
Las reparaciones por formato, truncación o cierre inválido de ambos proveedores consumen
el mismo máximo total configurado, con hasta dos reintentos de reparación;
nunca cambian de proveedor ni reintentan transporte o rechazo. Cada intento
cloud se reserva y contabiliza individualmente, incluso si falla.
El plazo temporal configurado es cooperativo: limita la admisión,
la materialización y ejecución SQL y el timeout de inferencia restante;
se comprueba durante lectura HTTP y tras las herramientas. No es una
cancelación estricta de operaciones síncronas ni un límite de tiempo
garantizado por HTTPX.
