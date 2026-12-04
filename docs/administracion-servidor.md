# Administración, diagnóstico y protección de datos

## Comprobaciones

Antes de utilizar datos reales:

1. Ejecuta --check-config sin hacer inferencia.
2. Verifica el alcance del catálogo y los permisos de las carpetas.
3. Ejecuta una demo offline y un informe comercial sin IA.
4. Si necesitas IA, evalúa primero un conjunto sintético representativo
   con el modelo y revisión seleccionados, presupuesto explícito y
   autorización de transferencias.
5. Contrasta las cifras con el visor offline y los datos originales.

GET /health es una comprobación de proceso sin datos privados. GET /ready
requiere autenticación y comprueba la presencia de las fuentes y recursos,
no disponibilidad de proveedores. GET /api/v1/status muestra contadores
del proceso, latencia HTTP media, número de datasets, perfiles habilitados
y trabajos activos; no devuelve claves ni rutas locales.
GET /api/v1/ai/usage permite revisar gasto liquidado y reservado; devuelve
openai: null cuando no hay un perfil OpenAI habilitado.

El panel Diagnóstico y las API autenticadas exponen métricas de proceso,
latencia por ruta, consumo por modelo, presupuesto y eventos correlacionados.
Consulta [observabilidad y estimación de costes](observabilidad.md).
Los contadores de proceso se reinician; el historial de eventos es acotado
y persistente cuando se configura un directorio de estado. No contiene
preguntas, consultas, URL solicitadas, cuerpos ni cabeceras de autorización. Si una operación falla,
consulta su estado y los registros sin compartir secretos. Un error 400
suele indicar datos/configuración incompatibles; 401 credenciales, 403
origen no autorizado, 429 concurrencia o presupuesto y 503 fuentes
inaccesibles. El error 502 indica fallo del proveedor. No reintentes
automáticamente una operación que pueda facturarse.

## Copias de seguridad y recuperación

Las fuentes graph JSON y SQLite de Search Console son la referencia.
Las carpetas de estado contienen:

| Archivo | Función |
| --- | --- |
| telemetry.sqlite | Eventos operativos acotados, útiles para investigar fallos; no es el ledger |
| ai-usage.sqlite | Reservas y liquidaciones de gasto; preservar siempre |
| ai-cache.sqlite | Planes estructurados regenerables |
| documents.sqlite | Texto web y procedencia, regenerable mediante adquisición autorizada |
| query-labels.sqlite | Etiquetas y revisiones; preservar para evitar gasto repetido |
| manual-labels.sqlite | Revisiones del operador; preservar siempre |
| analysis-jobs.sqlite | Historial, estados y resultados; exportar informes importantes |

Detén el servicio y cualquier colector/CLI que utilice esas bases antes
de realizar una copia de archivos. Alternativamente usa la API de backup
SQLite para una copia coherente. Protege las copias con cifrado y acceso
restringido. Guarda la configuración TOML sin claves junto a un registro
de revisión del código, modelo y taxonomía. Gestiona secretos por separado.

Para recuperar, detén el servicio, conserva una copia del estado actual,
valida las fuentes recuperadas, restaura las bases privadas y ejecuta
--check-config antes de iniciar. Los trabajos activos se marcan
interrumpidos, sin repetirlos. La restauración de un ledger antiguo
puede omitir gasto posterior: reconcilia con la facturación de OpenAI
antes de habilitar nuevas llamadas. No borres reservas desconocidas ni
interpretes la cancelación como devolución de gasto.

## Actualización

Mantén la rama o commit aprobado. Haz backup de datos y estado, detén el
servicio, instala el nuevo paquete o reconstruye la imagen, verifica la
configuración y ejecuta la demo. Conserva el commit anterior para rollback.
No migres o borres bases de forma automática. Una reversión del código no
implica que sea seguro revertir el registro presupuestario.

## Límites operativos

Un proceso servidor por directorio de estado. No escales mediante workers
múltiples o réplicas con almacenamiento compartido. El servicio inicial
tiene un operador con acceso a todos los datasets del catálogo, autenticación
básica y sin gestión multiusuario. Usa loopback, túnel SSH, credenciales
fuertes y restricciones de red. No es una aplicación SaaS pública.
La configuración y los datos se consideran administrados y confiables;
no admiten subidas anónimas. Verifica los permisos reales del sistema de
archivos y las políticas de red de tu organización.

Los límites de CPU/memoria son parámetros iniciales, no garantías de
capacidad. Consulta las mediciones sintéticas en
[aceptación](aceptacion-plataforma.md). Reduce intervalos si se rechazan ventanas grandes. Una llamada
activa puede tardar hasta el timeout configurado por el proveedor (los
timeouts de transporte no constituyen una fecha límite total garantizada).
La cancelación se comprueba entre lotes. La parada forzada puede dejar una
reserva desconocida que debe reconciliarse.

No se ha realizado una auditoría independiente, prueba de carga corporativa,
validación de modelos reales ni aceptación de un servidor de producción.
No distribuyas la aplicación públicamente mientras la licencia global
permanezca sin confirmar.


## Evaluación previa a la aceptación

Consulta [evaluación de IA](evaluacion-ia.md) para probar un modelo
específico con datos sintéticos, sin reutilizar respuestas anteriores.
La CI no verifica las capacidades reales del proveedor ni su precio.
El operador debe conservar la revisión del modelo, los resultados y
la configuración aprobada. No confundas el coste local de API igual a
cero con el coste energético o de infraestructura del servidor.

El historial del chatbot es responsabilidad del navegador, no de la carpeta de estado del servidor. En equipos compartidos desactiva la persistencia o borra todos los historiales desde las opciones del chat. Conserva los registros de presupuesto y las etiquetas comerciales según sus políticas independientes.
