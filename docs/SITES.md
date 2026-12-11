# Acceso remoto opcional desde ChatGPT Sites

**Estado:** integración experimental para una prueba privada con datos
sintéticos. No es un despliegue corporativo aceptado ni un servicio
multiusuario con permisos por dataset.

## Arquitectura

El servidor original continúa escuchando en loopback (normalmente puerto
8000), con su autenticación HTTP Basic, configuración, SQLite, proveedor
de IA y único worker. No cambia su arranque ni el visor autónomo.

Un proceso opcional, `marketing_web_analytics.server.sites_gateway`,
escucha exclusivamente en 127.0.0.1:8001. El patrón de secreto independiente
y API cerrada procede de [Message Extraction Pipeline](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/blob/HEAD/docs/SITES.md).
Aquí se reutiliza el HTML **real** de Marketing, no se recrea el panel.

    Navegador autorizado -> Site privado (servidor)
        -> HTTPS Quick Tunnel -> gateway 127.0.0.1:8001
        -> servidor existente 127.0.0.1:8000 -> datos / IA

El Site entrega los mismos bytes de HTML, CSS y JavaScript desde las rutas
originales, y transmite las peticiones de la interfaz a la API existente.
No implementa ni duplica lógica analítica, inferencia ni almacenamiento.
El gateway añade autenticación Bearer y una lista cerrada de rutas; traduce
la credencial a HTTP Basic exclusivamente en loopback. Nunca se expone el
puerto original, la contraseña del operador ni el endpoint de llama.cpp.

## 1. Arranque local de prueba

Instala o actualiza el repositorio a la revisión aprobada, con el extra
`server` (y `ai` / `intelligence` si necesitas esas funciones).
Usa una configuración exclusivamente sintética como en
[instalación](instalacion-servidor.md). Arranca el servidor normal y verifica
que su interfaz local funciona. No ejecutes un segundo servidor sobre las
mismas bases de datos.

Usa [.env.example](../.env.example) como referencia del fichero privado
.env. El asistente --mode sites genera un token independiente si crea
.env; si el Site ya tiene token, reutilízalo. Si tienes un .env previo,
añade MWA_SITE_API_TOKEN sin sobrescribir otros secretos. El gateway
puede leer exclusivamente la contraseña del operador y el token del Site
desde el mismo fichero mediante --env-file; no inyecta claves de IA.

Windows (PowerShell, desde la raíz):

~~~powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics.server.sites_gateway --env-file .env
~~~

Linux:

~~~sh
.venv/bin/python -m marketing_web_analytics.server.sites_gateway --env-file .env
~~~

Sin --env-file conserva el contrato anterior de variables de entorno
explícitas. No compartas valores en prompts, Git, comandos o capturas.

Opciones: `--port 8001`, `--backend-port 8000`,
`--username operator` (el usuario de tu configuración) y
`--timeout 300` (segundos de socket local, entre 1 y 600).
El backend debe admitir el host 127.0.0.1, como en la configuración de
ejemplo. Sin un token válido e independiente no se inicia el gateway.
No se modifica el archivo TOML del modo local.

La primera prueba permite únicamente lectura. Para probar chatbot y
trabajos con datos sintéticos, reinicia **solo el gateway** con
`--allow-actions`. Los presupuestos, consentimiento cloud y validaciones
originales siguen vigentes. No actives inferencia facturable sin autorización.

Para comprobar el puerto local desde otro terminal, proporciona el token mediante entrada privada (no se imprime):

~~~powershell
$env:MWA_SITE_API_TOKEN = [System.Net.NetworkCredential]::new('', (Read-Host 'Token del Site' -AsSecureString)).Password
Invoke-RestMethod http://127.0.0.1:8001/health -Headers @{
  Authorization = "Bearer $env:MWA_SITE_API_TOKEN"
}
~~~

Sin cabecera Authorization, la misma ruta debe responder 401, igual que
el HTML, los recursos y la API. El servidor local original sigue accesible
como antes en 127.0.0.1:8000.

## 2. Quick Tunnel de Cloudflare (sin dominio)

Instala `cloudflared` siguiendo la [documentación oficial de Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/).
En un tercer terminal:

~~~sh
cloudflared tunnel --url http://127.0.0.1:8001
~~~

Copia la dirección HTTPS `*.trycloudflare.com` que muestre cloudflared.
No apuntes a 8000 ni a un proveedor de IA. Mantén el túnel abierto mientras
lo utilizas. No se necesita un dominio de empresa para esta prueba.
Desde una conexión autorizada comprueba /health sin token (401), con el
token (200) y con uno incorrecto (401). No incluyas el token en la URL.

Quick Tunnels son temporales, no tienen garantía de disponibilidad, no
admiten SSE y pueden tener límites de tamaño y duración adicionales.
La interfaz usa respuestas JSON ordinarias y polling de trabajos y progreso
opcional del chat; una llamada de chat larga puede exceder límites externos. No repitas
automáticamente una operación que pueda haber consumido presupuesto.
La URL cambia al crear otro túnel: actualiza solo MWA_BACKEND_URL en el
Site y guarda/publica según su runtime. El token puede permanecer igual
si sigue siendo privado. Retira el Site del acceso de prueba o desactiva
sus llamadas cuando cierres el túnel; no reutilices una URL caducada y rota
el token si sospechas exposición. Un túnel con hostname permanente es una
opción futura, no un requisito para esta prueba.

## 3. Crear o actualizar el Site

Sigue [SITES_PROMPT.md](SITES_PROMPT.md) en el flujo de creación de Sites
de ChatGPT. El repositorio no crea ni publica el Site automáticamente.
Configura dos valores privados en su runtime servidor:

| Nombre | Valor |
| --- | --- |
| MWA_BACKEND_URL | Base HTTPS del túnel actual, sin ruta, query ni credenciales |
| MWA_SITE_API_TOKEN | Exactamente el token privado del gateway |

El runtime servidor del Site llama al gateway con Authorization: Bearer.
Debe autenticar y autorizar a cada visitante en cada ruta, incluyendo
assets y API, no solo en la página inicial. No debe poner secretos en JS,
HTML, almacenamiento del navegador o parámetros de URL ni reenviar cookies
o credenciales del visitante al gateway. No se habilita CORS ni iframe.
El servidor del Site debe comprobar CSRF y origen antes de aceptar POST.

El gateway solo acepta GET/POST según la lista de abajo. Rechaza Origin y
Sec-Fetch-Site en las llamadas externas: las peticiones browser-to-Site
son same-origin, pero las peticiones Site-to-gateway deben ser del servidor.
En POST el Site genera X-MWA-Site-Actor (32–64 caracteres hexadecimales
minúsculos, seudónimo estable derivado de una identidad realmente autenticada,
p. ej. HMAC-SHA256 de un identificador de usuario con separación de dominio).
No uses un ID, correo o cabecera suministrado por el cliente. Si el runtime
no ofrece identidad fiable y autorización de visitantes en las rutas
servidor, **mantén las acciones desactivadas**. Los logs del gateway
registran ese seudónimo, operación, estado y correlación; no son un
sistema de auditoría durable ni proporcionan permisos individuales.

Referencias oficiales: [crear y usar Sites](https://help.openai.com/en/articles/20001339-creating-and-using-chatgpt-sites)
y [túneles privados](https://help.openai.com/en/articles/20001606-connecting-chatgpt-sites-to-private-services-with-tunnels).
Comprueba las opciones de invitación, identidad y runtime disponibles
en tu cuenta; no asumas acceso a túneles privados Enterprise. Los
invitados no necesitan instalar la aplicación ni recibir sus secretos.
No les otorgues permisos de edición del Site.

## Adquisición opcional

El frontend original incluye Collect y Crawl cuando se activa
[adquisición web](acquisition-ui.md) en el workspace. El gateway admite
POST /api/v1/acquisition solo con --allow-actions y --allow-acquisition.
El Site debe restringir ese POST a operadores explícitamente autorizados,
con X-MWA-Request: acquisition, X-MWA-Site-Actor y protección CSRF.
El consentimiento Google, si se requiere, ocurre en el ordenador servidor.
Collect remoto requiere una cuenta de servicio de Google configurada en el host; OAuth Desktop sigue siendo solo local. Cancelar adquisición utiliza el mismo POST autorizado. No se guardan tokens de acceso ni se transfieren credenciales de Google al Site.

## Contrato de rutas

El diagnóstico completo es **solo para el operador local**. El gateway
rechaza con 404 GET /api/v1/status, /api/v1/diagnostics,
/api/v1/diagnostics/events y /api/v1/ai/usage, incluso con acciones
habilitadas y actor autenticado. No debe existir un acceso remoto alternativo
a estas rutas. El visor oculta Diagnóstico y el presupuesto global en Sites.
Cada visitante puede ver los códigos sanitizados, motivo de cierre y el
ID de su propia petición de chat; no puede consultar eventos de otros
usuarios, recursos del host ni el ledger. Un 504 del gateway indica plazo
de espera de transporte, no cancelación garantizada de la acción original.

Requieren token **todas** las rutas, incluida /health. La API y sus
parámetros son los de [api-servidor.md](api-servidor.md), con esta lista
explícita de acceso remoto:

| Método | Rutas |
| --- | --- |
| GET | /, /assets/portable.css, /assets/server.css, /assets/viewer.js |
| GET | /health, /ready |
| GET | /api/v1/sites |
| GET | /api/v1/sites/{site_id}/{graph,reconciliation,dates,viewer-data,viewer-records,metrics} |
| GET | /api/v1/ai/providers, /api/v1/analysis/config |
| GET | /api/v1/jobs, /api/v1/jobs/{id} |
| GET | /api/v1/acquisition |
| POST | /api/v1/acquisition (X-MWA-Request: acquisition; requires --allow-acquisition) |
| POST | /api/v1/chat (X-MWA-Request: chat) |
| GET | /api/v1/chat/progress (solo con acciones habilitadas y actor verificado) |
| POST | /api/v1/jobs, /api/v1/jobs/{id}/cancel, /api/v1/analysis/review (X-MWA-Request: analysis) |

Identificadores de dataset: 1–64 caracteres minúsculos [a-z0-9_-];
identificadores de trabajo: 32 hexadecimales minúsculos.
POST requiere `--allow-actions`, actor autenticado, cabecera de operación
y JSON salvo cancelación (sin cuerpo). Los datos y estados del backend
se devuelven sin reinterpretar. No se reenvían redirecciones, cookies,
cabeceras arbitrarias ni credenciales. Se conservan Content-Type, CSP,
Retry-After y X-MWA-Request-ID. Las respuestas son no-store.
Límites adicionales del gateway: cuatro llamadas simultáneas al backend,
32 KiB por cuerpo POST, 64 KiB de query y 64 MiB por respuesta, con
timeout de socket configurable. El backend conserva sus límites más
estrictos. No hay SSE ni streaming; el Site puede imponer límites menores.

Para el progreso del chat, el proxy del Site debe reenviar exclusivamente
la cabecera opcional `X-MWA-Chat-Progress` (32 hexadecimales minúsculos)
del POST /api/v1/chat y exigirla para GET /api/v1/chat/progress. En ambos
casos deriva `X-MWA-Site-Actor` del usuario autenticado, nunca de una
cabecera de navegador. La lectura GET exige también `--allow-actions`,
sin query ni cuerpo. El gateway vincula el identificador y el actor al
reenviar las dos rutas; no debe reenviarse `X-MWA-Progress-Actor` desde
el navegador. El estado es efímero, no-store, de solo lectura y no contiene
datos analíticos. Mantén las mismas garantías de autorización, origen,
límites y no reintento del POST. Un proxy anterior que no admita el progreso
debe permitir que el chat siga usando su respuesta JSON original.

401 indica token ausente/incorrecto; 403, acceso o acción denegada; 404,
ruta no admitida; 429, gateway ocupado o límite del backend; 502, backend
no accesible, autenticación Basic incorrecta, respuesta no válida,
interrumpida o demasiado grande. Conserva Retry-After si existe.
Después de un timeout de POST, consulta el estado y reconcilia antes de
repetir; el backend puede haber ejecutado la acción.

## Aceptación y mantenimiento

Antes de compartir con otra persona, valida con datos sintéticos:

- El modo local sigue arrancando y funcionando sin gateway.
- GET de la página y los tres assets a través del gateway es idéntico
  byte a byte al servidor local; comparar capturas del Site y el modo
  local con el mismo navegador, viewport, tema y dataset.
- Probar catálogo, jerarquía, métricas, exportaciones, chatbot, cambio de
  proveedor, inteligencia comercial, trabajos, cancelación y diagnóstico,
  según módulos configurados; ninguna pantalla inventa resultados.
- Probar invitado autorizado, visitante no invitado, revocación, dos
  sesiones independientes, permisos POST y CSRF, aislamiento de historial
  del navegador y ausencia de secretos en la red del navegador.
- Parar backend, gateway y túnel por separado; comprobar error, recuperación
  y cambio de URL sin crear otro Site. Verificar límites de duración/tamaño.
- Comprobar que las llamadas concurrentes respetan el único worker, las
  reservas y el presupuesto y no repiten acciones con resultado incierto.

El modo local y el remoto comparten datos, trabajos y presupuesto. Todos
los visitantes autorizados de la prueba tienen acceso al mismo catálogo;
no hay roles por dataset, propiedad individual de trabajos ni separación
de facturación. El historial de chat original es localStorage por origen
y perfil de navegador, no por usuario del Site. Usa perfiles separados y
no compartas un perfil sin borrar/desactivar historial; verifica el cambio
de cuenta. Antes de datos reales se necesita una revisión de permisos,
auditoría, privacidad, residencia/retención, condiciones de OpenAI y
Cloudflare, identidad por visitante y aceptación operativa corporativa.
No enviar datos reales por un Quick Tunnel en este piloto.

Para desactivar el acceso remoto, cierra cloudflared y el gateway, retira
los permisos del Site y elimina su token cuando ya no se utilice. El servidor
original no necesita cambios. Para actualizar, instala el commit aprobado
en el ordenador, conserva configuración y secretos y reinicia ambos
procesos. El Site obtiene la interfaz de la misma versión en ejecución,
por lo que los cambios en HTML/CSS/JS no requieren recrearla si el runtime
admite esta entrega. Revisa las rutas permitidas en cada actualización;
si se cambia el contrato, usa el prompt para actualizar el mismo Site.
La aceptación de Sites debe repetirse después de cambios relevantes.

Pruebas del repositorio:

~~~sh
python -m pip install ".[server,ai]"
python -m unittest discover -s tests -p test_sites_gateway.py -v
python -m unittest discover -s tests -v
~~~

Las pruebas sintéticas ejercitan loopback HTTP real, paridad de bytes,
autenticación, allowlist, límites y errores sin túnel ni llamadas de IA
externas. No sustituyen la prueba real de ChatGPT Sites, Cloudflare y
concurrencia de empleados.

### Intervalos de análisis y mapa de enlaces

El chat consulta las métricas agregadas del intervalo seleccionado sin cargar todas las observaciones en el navegador. El visor servido muestra su intervalo efectivamente aplicado y avisa si todavía no coincide con el seleccionado. Al salir del chat hacia una vista de análisis se aplica el intervalo pendiente. Las lecturas del visor se dividen en ventanas de hasta 31 días; ante determinados errores de transporte o tamaño se subdividen hasta un día. Solo se aplica el conjunto cuando todas las ventanas son válidas. Si falla una ventana, se conserva el último intervalo completo. No se repiten automáticamente peticiones de IA ni de adquisición. La disponibilidad del proveedor de IA no condiciona la carga del visor.

Para un ranking de páginas por tema, la IA puede seleccionar la operación determinista de coincidencia literal en URL o título (sin distinguir mayúsculas ni acentos). Los clics se suman sobre todas las consultas visibles de cada página dentro del intervalo, no solo aquellas que contienen el tema. La ausencia de filas no equivale a cero clics. La coincidencia literal no es una búsqueda semántica.

El mapa servido mantiene el alcance de hosts autorizado en el snapshot, separa secciones y subrutas en islas y pondera la visibilidad de aristas por el grado de sus extremos. La selección inicial no activa el foco de un hub; al seleccionar o pasar por encima de un nodo se recuperan sus conexiones dentro del presupuesto de visualización. Los nodos de foco fuera del subconjunto visible siguen siendo páginas del alcance autorizado. No cambia el grafo almacenado ni el HTML portátil autónomo.
