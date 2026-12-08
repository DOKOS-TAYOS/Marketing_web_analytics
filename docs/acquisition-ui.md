# Adquisición desde el panel web

El workspace permite iniciar **Collect** (actualización incremental de Search
Console) y **Crawl** (rastreo incremental) desde el catálogo del servidor.
Ambos reutilizan la CLI, no llaman a IA y no cambian el visor offline.

## Activación

Usa config.toml basado en [config.workspace.example.toml](../config.workspace.example.toml).
Conserva el directorio, propiedad exacta y alcance del grafo existente: sus
campos site, allowed_hosts y crawl.scope deben coincidir con el workspace.
Instala .[server,ai,intelligence] y requirements-gsc.txt para Collect.
Configura un JSON de cuenta de servicio o cliente OAuth Desktop privado y el acceso autorizado a la propiedad. Habilita explícitamente:

~~~toml
[acquisition]
enabled = true
~~~

El valor por defecto es false; un server.toml legado con [[datasets]] sigue
funcionando sin botones. Ejecuta init, check-config y serve --check-config
como en [workspace.md](workspace.md). Arranca serve en el ordenador con
sesión gráfica del operador.

Selecciona un sitio, pulsa Collect o Crawl y confirma la autorización.
Se inicia un proceso local con la configuración del workspace, equivalente
a collect/crawl --site ID --confirm-authorized. No se admiten comandos,
URLs, rutas, opciones ni credenciales desde el cliente. El trabajo no
bloquea la petición HTTP y continúa si se cierra el navegador. El estado se
consulta aproximadamente cada cinco segundos mientras el panel está visible.
Al terminar, pulsa Recargar. Si Collect crea la primera base SQLite del
sitio, reinicia el servidor para incorporar esa base al catálogo.

Collect admite una cuenta de servicio (recomendada para Sites y automatización)
o el antiguo OAuth Desktop local. El JSON explícito de [search_console].client_secrets
determina el modo; sigue [la configuración de Google](search-console.md#service-account-for-unattended-collection).
El modo Desktop abre el navegador del servidor, tiene un límite de callback
de 180 segundos y un plazo duro de autorización de 240 segundos en el proceso
aislado. El Site no puede iniciar Collect interactivo. No se guardan tokens
de acceso ni se transmiten credenciales al Site. Sin dependencias, credencial
válida o propiedad, Collect no se habilita. Crawl conserva el grafo completo anterior ante un rastreo parcial;
Collect conserva transacciones diarias.

Solo un trabajo web simultáneo. Un bloqueo de sistema operativo por
data_root impide solapar collect, crawl y acquire-all del workspace,
también desde CLI. No borres .mwa-acquisition.lock. Los comandos directos
antiguos (collect-gsc o crawl legado) no participan de ese bloqueo; no los
ejecutes sobre los mismos datos. No uses varios servidores ni un sistema
de archivos compartido.

El último estado web es memoria del servidor, no historial durable:
running, completed (0), partial (1), cancelled (130), timed_out o failed. Consulta
los logs locales crawl-*.log y gsc-*.log por sitio. No se exponen logs,
rutas privadas, tokens ni stdout al navegador. No hay reintento automático. Pulsa Cancelar adquisición para interrumpir y esperar la salida del proceso; los días completos permanecen guardados. Un watchdog independiente del navegador limita Collect a 300 + 60 × max_requests segundos y Crawl a max_duration_seconds + 120 segundos. Al parar el servidor se solicita la interrupción del hijo y se fuerza su
cierre si no termina. Tras un cierre abrupto, comprueba los procesos
pendientes antes de reiniciar; el bloqueo evita solapar trabajos cooperantes.

## API y Site

GET /api/v1/acquisition devuelve enabled, sites (capacidades collect/crawl
por ID) y job (último trabajo o null). POST a la misma ruta exige
X-MWA-Request: acquisition, JSON de hasta 1024 bytes con site_id, kind
(collect/crawl), confirm_authorized=true, autenticación y origen válidos.
Devuelve HTTP 202, 403 si no autorizado o 409 si hay trabajo activo o el
workspace cambió (reinicia el servidor). Consulta GET antes de repetir
una operación cuyo resultado es incierto. Para cancelar, POST a la misma ruta con kind="cancel", site_id del trabajo activo, job_id exacto y confirm_authorized=true. El gateway marca internamente el acceso remoto y no permite lanzar OAuth Desktop desde Sites. El estado incluye collect_auth (desktop, service_account o null).

El gateway requiere ambas opciones --allow-actions y --allow-acquisition.
En el Site, restringe el POST a operadores explícitamente autorizados,
con CSRF y X-MWA-Site-Actor autenticado. No a todos los invitados por
defecto. Sigue [SITES.md](SITES.md) y [SITES_PROMPT.md](SITES_PROMPT.md).

Antes de usar datos reales, valida la adquisición local autorizada,
logs y actualización de graph.json / analytics.sqlite; después valida
el Site con datos sintéticos, permisos negativos y desconexión. Quick
Tunnels son para pruebas. El acceso corporativo requiere aprobación,
transporte adecuado, identidad/autorización y revisión de privacidad y
operación. No se ha comprobado el consentimiento real ni Sites en CI.
