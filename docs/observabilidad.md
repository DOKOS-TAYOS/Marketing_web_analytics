# Observabilidad, diagnóstico y estimación de costes

El modo servidor incluye un botón **Diagnóstico**, disponible sin contratar
servicios externos ni instalar Prometheus, Grafana o agentes. El visor HTML
offline no cambia. El panel se actualiza manualmente y permite exportar un
JSON privado con un resumen y los 100 eventos recientes. No realiza inferencia.

## Configuración y almacenamiento

Al habilitar IA, telemetry.sqlite se crea automáticamente en ai.state_directory.
Si no hay IA pero sí inteligencia comercial, se utiliza su state_directory.
Para un servidor sin ambos módulos, los eventos quedan en memoria (hasta
1.000) salvo que configures un directorio privado explícito. Puedes dedicar
un directorio de estado al diagnóstico mediante:

~~~toml
[observability]
state_directory = "data/telemetry-state"
~~~

Crea previamente ese directorio (por ejemplo, New-Item -ItemType Directory
-Force data/telemetry-state en PowerShell o mkdir -p en Linux), restringe
sus permisos al operador y reinicia. En Docker puedes utilizar
/state/telemetry, creando el subdirectorio correspondiente en el host.
Los CLI de IA usan el directorio de estado de IA; si lo separas del servidor,
sus eventos estarán en otra base. No se modifican los SQLite de origen.

Se retienen como máximo 20.000 eventos persistentes, ordenados por inserción,
no un número garantizado de días. SQLite reutiliza páginas liberadas pero
no garantiza reducir el fichero físico. Copia el estado con el servicio
detenido o mediante la API de backup SQLite. Los logs de Docker conservan
la rotación existente (3 ficheros de hasta 10 MB por contenedor). En nativo
puedes redirigir la salida a un fichero privado gestionado por el operador;
la base de telemetría es la opción persistente acotada sin gestor de logs.
No borres ai-usage.sqlite para limpiar eventos: el ledger es independiente.
Ante un fallo de escritura de telemetría se emite mwa_telemetry_write_failed
y se incrementa un contador; no se repite una llamada de IA por este fallo.

## Qué se registra

| Categoría | Metadatos |
| --- | --- |
| HTTP | Método, plantilla de ruta, código, duración, identificador de petición |
| Servicio | Inicio y parada normal, ID de instancia |
| Trabajos | Encolado, ejecución, estado terminal, duración, progreso y error sanitizado; interrupciones detectadas en reinicio |
| IA | ID de intento, proveedor, modelo, revisión, tipo de operación, bytes de solicitud, tarifas, reserva, tokens, coste conocido, latencia, caché y resultado |
| Recursos | CPU acumulada del proceso, RSS/working set actual y pico cuando el SO lo permite, espacio libre del volumen de estado |

La salida estructurada usa una línea con prefijo mwa_event y un objeto JSON.
Los eventos contienen UTC, instancia, severidad y los identificadores
aplicables request_id, job_id, attempt_id y reservation_id. Los errores
del proveedor distinguen timeout, transporte, estado HTTP, rechazo,
incompletitud, tamaño o formato inválido; no registran el cuerpo remoto.
Las denegaciones de presupuesto, hits de caché y fallos de validación son
operaciones distintas de llamadas reales. Los errores HTTP incluyen
X-MWA-Request-ID en las respuestas gestionadas por la aplicación; el navegador
muestra ese ID si una operación falla. No se acepta un ID de correlación
arbitrario procedente del usuario.

No se registran secretos, URLs originales, consultas, prompts, respuestas,
contenido web, valores de filtros ni cuerpo HTTP. Los nombres de modelo y
revisión son metadatos definidos por el administrador: no introduzcas secretos
en esos campos. Tampoco se registran identificadores de clientes, propiedades
ni nombres de webs. Protege los registros y las exportaciones, aunque estén
saneados; revelan actividad y configuración operacional. No compartas
directamente las bases privadas ni los logs de terceros sin revisión.

## Interpretar métricas

- HTTP: peticiones por familia de estado y ruta, media, máximo, distribución
  en intervalos de latencia no acumulativos, concurrencia actual y pico.
  P95 se aproxima por el límite superior del intervalo que contiene el
  percentil (null si supera 30 segundos); no es un percentil exacto.
  La duración mide hasta la obtención de la respuesta en el middleware,
  no descarga completa al navegador. No se persisten eventos de sondeo
  rutinario exitoso de salud, diagnóstico o trabajos; sí sus errores.
- IA: agrupación por proveedor, modelo, revisión y operación; llamadas,
  reutilización, fallos, denegaciones, tokens de entrada/salida/caché,
  tiempos de proveedor y de operación, costes conocidos y desconocidos.
  Los tokens no reportados se contabilizan aparte; una suma cero no
  significa que el modelo no haya consumido tokens.
- Trabajos: estados y duración, eventos de reinicio e identificadores
  correlacionados con la petición original. El estado definitivo y el
  progreso siguen estando en analysis-jobs.sqlite.
- Sistema: uptime, CPU acumulada del proceso, memoria y espacio de disco
  cuando están disponibles. No son métricas de toda la máquina ni de un
  servidor remoto de inferencia. GPU/VRAM, energía y rendimiento del
  modelo remoto deben medirse en ese equipo. Los datos no disponibles son
  null, no cero. No hay sondeo de recursos automático ni alertas remotas.

Los contadores HTTP son de la instancia actual. Los agregados de IA y
eventos diarios UTC corresponden solo a la ventana retenida; pueden
perderse eventos al alcanzar el límite o si la escritura falla. Un
inicio sin evento final puede ser una llamada activa, interrumpida o
un evento final no registrado; no demuestra gasto ni fallo por sí solo.
Consulta siempre el ledger para el estado presupuestario.

## Estimar coste

Las tarifas configuradas en server.toml son nano-USD por token. Con
entrada I, salida O y tokens de entrada cacheados C, el coste conocido
en nano-USD es:

    (I - C) * input_rate + C * cached_input_rate + O * output_rate

Si no hay tarifa de caché, se usa la regular; si C es desconocido se
calcula con la tarifa regular. Si faltan tokens de entrada o salida,
el coste es desconocido y la reserva se conserva según el ledger.
Los inicios registran las tarifas y el importe reservado de cada llamada.
La media de coste conocido por llamada puede multiplicarse por un volumen
futuro comparable, pero no incluye resultados de coste desconocido.
Ejemplo ilustrativo: 1.000 llamadas de coste medio conocido 0,001 USD
darían 1 USD, antes de diferencias de uso y tarifa. No es una previsión
garantizada ni una factura.

El panel muestra presupuesto actual, liquidado, retenido y hasta los
últimos 12 meses registrados en ai-usage.sqlite. La fecha es UTC y el
ledger agrupa por mes de reserva. No se inventan meses sin registros.
El coste conocido de la ventana de telemetría no se suma al ledger:
ambos describen parcialmente las mismas llamadas. Una llamada local
tiene coste API OpenAI cero, no coste energético o de infraestructura cero.
Contrasta el gasto con la factura y los controles del proveedor.

## Diagnosticar incidencias

El panel completo y sus exportaciones son solo del operador local. El
gateway Sites deniega status, diagnostics, diagnostics/events y ai/usage;
la interfaz remota conserva únicamente los detalles de la propia operación.
El chat distingue presupuesto de inferencia ocupada, timeout del proveedor
de timeout del túnel y, cuando se conoce, el estado HTTP del proveedor.
Los subtipos cerrados de salida inválida son token_limit, empty_content,
reasoning_only, invalid_json, schema_mismatch y unexpected_envelope.
No se incluyen mensajes, cuerpos, pensamientos ni argumentos originales.
Un análisis incompleto muestra el motivo, último fallo y su ID de petición
(si el transporte lo entregó); desde el visor local puede abrirse su traza
filtrada. Un fallo de transporte no implica que la operación se cancelara.

1. Anota el ID de petición visible en el error y abre Diagnóstico.
2. Pega el ID en el filtro de trazabilidad, actualiza y exporta el JSON
   si necesitas conservar la evidencia. La búsqueda recorre toda la
   ventana retenida y devuelve hasta 500 coincidencias.
3. Busca el ID, el estado HTTP y los eventos AI/trabajo asociados. En
   Docker, consulta docker compose logs --tail=200 analytics.
4. Si hay 429, comprueba reserva mensual, límite por llamada o trabajo y
   concurrencia; si hay 502, examina el código del proveedor. No reintentes
   automáticamente una llamada potencialmente facturada.
5. Ante 503, revisa datos, límites, espacio libre, permisos y SQLite.
   Un fallo de telemetría no invalida automáticamente el resultado
   ni libera una reserva. Conserva las reservas desconocidas hasta
   reconciliar con la facturación.
6. Para adquisición de Search Console usa collect-gsc --verbose --log-file
   con una ruta privada nueva, y plan-gsc para los días ausentes/limitados.
   Para rastreos, consulta cobertura y crawl.stop_reason del snapshot.
   Estos procesos separados conservan su propio diagnóstico; no se
   agregan automáticamente al panel del servidor.

## API y comprobaciones

GET /api/v1/diagnostics devuelve resumen; GET /api/v1/diagnostics/events?limit=500
devuelve una ventana de eventos. Añade identifier=<ID hexadecimal de 32
caracteres> para buscar por petición, trabajo, intento o reserva. Ambas
rutas exigen autenticación del
operador. GET /health solo mide vida del proceso, y /ready no llama a
proveedores. No habilites estas rutas fuera del acceso privado autorizado.

La regresión se prueba mediante tests/test_telemetry.py,
tests/test_ai_runtime.py y la prueba Chromium tests/verify_server.mjs,
usando datos y proveedores simulados, además de la CI completa. Las
instrucciones de despliegue no requieren llamadas pagadas. La utilidad
real de los indicadores y la sobrecarga con cargas corporativas necesitan
medición en destino.

## Trazabilidad del agente analítico

Los eventos `agent_started`, `agent_step` y `agent_finished` se correlacionan
por `agent_id` (también filtrable en Diagnóstico), `agent_step` y `request_id`.
Las llamadas al proveedor heredan los identificadores del agente y del paso.
Se registran versión del prompt, modelo, revisión, herramienta, estado, código
de error, duración y tamaño del resultado, nunca argumentos, SQL, prompts o
resultados. En Diagnóstico, filtra por el identificador de agente visible en
la traza de herramientas del chat para reconstruir una ejecución, incluidos
los eventos de inferencia. Las tablas de ejecuciones por modelo y prompt
y pasos por herramienta agregan exclusivamente la ventana retenida.
La duración de una herramienta comprende ejecución y validación; un paso de
inferencia fallida incluye la espera al proveedor. Los eventos ai_finished
mantienen las métricas de tokens, coste y tiempo de proveedor independientes.
La vía plan_interpret registra la herramienta determinista y un paso separado
interpretation para la segunda inferencia. Un error en este paso conserva
los datos y se distingue de un fallo de planificación o de ejecución de la
herramienta. El visor indica el número real de intentos; no se guardan
argumentos, texto de interpretación ni evidencia en la telemetría.
Un cierre distinto de completed indica falta de evidencia, análisis parcial o
error. Un inicio sin cierre no prueba que una ejecución siga activa.
No hay nuevas dependencias, migraciones de bases de origen ni envío de logs
a terceros. No habilites captura de prompts en servidores externos.

## Lectura rápida del diagnóstico

El panel local muestra un resumen antes de las tablas técnicas, con las
incidencias de la ventana consultada y hasta cinco descripciones de errores
recientes. El recuento corresponde a eventos, no a consultas únicas ni a
fallos definitivos (un error puede haber sido recuperado). Si se filtra una
petición con cierre de agente, también se indica su resultado final. Las
tablas de recursos, consumo, herramientas y eventos están en un desplegable
y la exportación JSON conserva los datos originales. Las explicaciones
del chat utilizan metadatos de ejecución existentes, sin nuevas inferencias.

El diagnóstico conversacional de la última consulta («¿Por qué has
fallado?») se resuelve en el cliente, sin llamar al modelo. Diferencia
un resultado vacío de un error de ejecución y, cuando existe información
del modo de coincidencia, identifica los filtros exactos. No reutiliza
la respuesta fallida como contexto analítico. Los detalles siguen
restringidos a la conversación seleccionada; no se habilitan rutas de
diagnóstico remoto ni se almacenan nuevos mensajes originales del proveedor.
