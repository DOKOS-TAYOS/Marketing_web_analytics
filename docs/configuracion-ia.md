# Configuración de IA

La IA es opcional. Configura uno o ambos perfiles en config.toml o
config.server.example.toml. El botón de cabecera selecciona Cloud por defecto
si está configurado, Local si solo hay llama.cpp, o IA apagada si no hay
perfiles. No realiza ninguna inferencia al cambiar la selección ni autoriza
transferencias cloud. Cada petición sigue indicando un proveedor y no hay
fallback automático. Los perfiles externos no descargan modelos; el modo
administrado WSL puede descargar el GGUF configurado en la primera inferencia
local. Véase [instalación WSL/CUDA](instalacion-llama-wsl.md).

## Instalación inicial

Instala los extras en un entorno virtual Python 3.11 o posterior:

    python -m pip install ".[server,ai]"

Crea una carpeta privada para el estado derivado. Por ejemplo, data/ai-state
junto a server.toml. Restringe sus permisos al usuario que ejecuta la
aplicación (ACL en Windows; permisos de propietario en Linux). No uses una
base de datos de Search Console como almacenamiento de IA.

Copia config.server.example.toml a server.toml, ajusta los datasets y
descomenta la tabla [ai] y los perfiles que vayas a utilizar. Configura
MWA_OPERATOR_PASSWORD en el entorno del proceso. No guardes claves en TOML,
Git, el navegador o los registros.

## GPT-6 Luna

Configura [ai.openai], su identificador de modelo disponible en tu cuenta y
OPENAI_API_KEY en el entorno. Usa una clave con permisos mínimos de un
proyecto dedicado. Verifica las tarifas actuales en la documentación de
OpenAI y actualiza la configuración antes de activar la API. El adaptador
usa exclusivamente https://api.openai.com/v1/responses y solicita store=false;
esto no equivale a garantía de retención cero por parte del proveedor.

Los valores monetarios son enteros en milmillonésimas de USD. Un presupuesto
mensual de 10 USD se expresa como 10000000000. Una tarifa de 0,10 USD por
millón de tokens se expresa como 100. Las tarifas del ejemplo son ilustrativas.
Ambos ejemplos de configuración empiezan con presupuesto cero. Habilitar el
perfil OpenAI requiere su clave, pero no autoriza gasto hasta configurar
límites positivos y dar permiso explícito por operación. Una suscripción
ChatGPT no sustituye la clave ni la facturación de API.

Cada llamada reserva una estimación conservadora basada en bytes de entrada,
margen de protocolo y máximo de tokens de salida. Se liquida con el uso
devuelto cuando es válido. Un fallo sin consumo conocido mantiene la reserva;
el reinicio no la elimina. No es un límite de facturación del proveedor:
configura también sus controles de gasto y revisa la factura.

## llama.cpp

Inicia llama-server por separado con un GGUF que admita salidas estructuradas.
Configura el alias del modelo, endpoint, timeout y una revisión que identifique
el modelo y su configuración. Para una instalación nativa en la misma máquina
puedes utilizar http://127.0.0.1:8080/v1. Para otro equipo, usa un endpoint HTTPS
privado aprobado por el administrador y autenticación mediante MWA_LLAMA_API_KEY
cuando proceda. El runtime local no se instala automáticamente. No expongas
llama-server directamente a Internet.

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

El chatbot envía al modelo la pregunta, las fechas seleccionadas y, si existe, hasta cuatro turnos previos compactos (preguntas y planes, no resultados numéricos ni la base de datos). El historial reside en el navegador; no se persiste una conversación en el servidor. Para OpenAI, se exige autorización explícita de todo el contexto y se rechazan
algunos identificadores reconocibles. Este filtro no detecta toda la
información sensible. No envíes datos corporativos no autorizados, secretos
ni datos personales. Si no puedes autorizar la transferencia, usa un modelo
local autorizado o desactiva la IA.

## Estado

La instalación y los contratos simulados se han comprobado en CI y en
una validación sintética local. La interoperabilidad con modelos reales
sigue pendiente antes de habilitar los perfiles. El frontend permite elegir los perfiles configurados; no modifica secretos ni endpoints. Véase [manual de chatbot](manual-chatbot.md).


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

El prompt del plan básico es `chat-plan-v4` y el del agente avanzado
`agent-v4`. Ambos incluyen ejemplos JSON específicos para llama.cpp.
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
