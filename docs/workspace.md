# Configuración única y actualización diaria

La configuración de trabajo centraliza las rutas y los sitios autorizados. No
es necesario editar fechas, credenciales ni destinos en cada ejecución. Los
comandos anteriores con TOML del crawler y server.toml siguen disponibles.

## Preparación única (Windows PowerShell)

Desde la raíz del repositorio, con Python 3.11+ y las credenciales OAuth
Desktop de Google descargadas según la [guía](guia-usuario.md):

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install ".[server,ai,intelligence]" -r requirements-gsc.txt
Copy-Item config.workspace.example.toml config.toml
Copy-Item deployment/workspace.env.example .env
~~~

No sobrescribas un config.toml o .env existentes sin conservar una copia.
Edita config.toml una vez: ajusta data_root, client_secrets y los bloques
[[sites]] (ID estable, etiqueta, URL HTTPS, propiedad exacta, directorio y
nombre de SQLite). Las rutas globales pueden ser absolutas o relativas al
TOML; directorio y base de cada sitio son relativos a sus raíces respectivas.
Puedes apuntar a un SQLite anterior dentro del directorio del sitio para
conservar los datos. Mantén credenciales y configuración fuera de los
directorios de resultados; los directorios de los sitios no se solapan.
No configures propiedades o hosts no autorizados. Si añades o quitas un
sitio del catálogo, añade o quita su bloque; las páginas internas nuevas
o desaparecidas no requieren editar la configuración. No se borran
automáticamente archivos de un sitio retirado.

Edita .env con MWA_OPERATOR_PASSWORD (24 caracteres ASCII imprimibles como
mínimo) y OPENAI_API_KEY. Usa líneas KEY=VALUE literales sin comillas,
exportaciones o expansiones. Las variables de entorno ya existentes tienen
prioridad; los secretos se cargan solo durante la configuración del servicio.
No se imprimen ni se incluyen en el TOML. Protege ambos ficheros privados.

En [ai.openai], confirma el identificador de modelo de tu proyecto de API
y sus tarifas. El ejemplo gpt-6-luna y las tarifas son ilustrativos,
no una verificación de acceso o facturación. Los presupuestos iniciales
son cero para evitar llamadas pagadas involuntarias. USD nanos = USD * 1e9;
tarifa USD/millón de tokens * 1000 = nanos/token. Configura límites positivos
solo después de aprobar el gasto. El chatbot mantiene el consentimiento
explícito por operación. La taxonomía de ejemplo funciona sin editarla.
Para habilitar también llama.cpp en Windows con GPU NVIDIA, ejecuta una
vez `.\scripts\install_llama_wsl.ps1` y descomenta [ai.llama_cpp] y
[ai.llama_cpp.launch] del ejemplo; consulta la
[guía WSL/CUDA](instalacion-llama-wsl.md). No sobrescribas el TOML privado.
Cloud es el modo inicial si están configurados ambos; la primera consulta
local inicia el servidor automáticamente. Si no usas OpenAI, elimina
[ai.openai] y no necesitas OPENAI_API_KEY.

~~~powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics check-config
.\.venv\Scripts\python.exe -m marketing_web_analytics init
~~~

check-config valida la adquisición sin red ni escrituras; init crea los
directorios de datos y estado sin contactar con Google o OpenAI.

## Operaciones

El [panel de adquisición web](acquisition-ui.md) permite lanzar Collect y
Crawl con la misma configuración cuando se activa [acquisition].enabled.
El OAuth de Google continúa siendo local e interactivo.

Con el entorno virtual activado, los comandos son:

~~~sh
marketing-web-analytics plan --all
marketing-web-analytics collect --all --confirm-authorized
marketing-web-analytics crawl --all --confirm-authorized
marketing-web-analytics acquire-all --confirm-authorized
marketing-web-analytics crawl --site example --confirm-authorized
marketing-web-analytics crawl --site example --full --confirm-authorized
marketing-web-analytics serve --check-config
marketing-web-analytics serve
~~~

Sin activarlo, sustituye marketing-web-analytics por
.\.venv\Scripts\python.exe -m marketing_web_analytics (Windows) o
./.venv/bin/python -m marketing_web_analytics (Linux).
El TOML por defecto es config.toml; --config permite seleccionar otro.
Las operaciones con red requieren confirmación explícita. Sin --site se
procesa todo el catálogo. No hay descubrimiento automático de dominios
corporativos: la autorización de Search Console no equivale a autorización
de crawling. La adquisición es secuencial; una cancelación detiene el lote.
Los códigos 0/1/2 indican finalizado según contrato, incompleto y error,
respectivamente; 130 indica cancelación.

collect usa un intervalo móvil de hasta 16 meses con cuatro días de margen
(configurable) para evitar fechas todavía provisionales. La fecha base
utiliza UTC-08 como aproximación conservadora al día del Pacífico.
--incremental es el modo predeterminado: conserva la base, reutiliza días
completos y reintenta ausentes o limitados. --refresh vuelve a consultar el
intervalo vigente, conservando el resto de datos. No garantiza recuperar
todas las filas de Google. No elimina observaciones anteriores a la
retención móvil. Consulta plan para ver cobertura. Los logs se escriben
por sitio con nombre UTC único. OAuth sigue siendo interactivo por propiedad
pendiente, con sesión en memoria; no hay autorización desatendida persistente.

crawl actualiza el grafo; acquire-all ejecuta primero crawl y después collect
por cada sitio con propiedad Search Console. Un rastreo parcial o fallido
no impide recuperar métricas históricas independientes; se conserva el código
de estado más grave. Una cancelación detiene el lote inmediatamente.
Si ya existe histórico de Search Console de ese sitio, `crawl` reutiliza sus
URLs automáticamente como raíces adicionales tras agotar la navegación normal.
No requiere nuevas credenciales ni consultas a Google; se respetan el alcance,
robots.txt y los mismos presupuestos. En `acquire-all` se reutilizan los datos
que ya existían antes de comenzar ese rastreo. Si no queda presupuesto, las URLs
pendientes se registran como no comprobadas; no se consideran eliminadas.
La adquisición no llama a la IA. La lista de sitios del servidor se construye a partir del
mismo config. Los sitios sin grafo publicado se omiten hasta adquirirlo;
si no hay ninguno, el servidor no arranca. Tras añadir/quitar sitios o
incorporar una primera base SQLite, reinicia el servicio. Para un sitio
ya registrado, recarga el dataset para leer el nuevo graph.json.
Abre http://127.0.0.1:8000 (o el puerto configurado).

El contenido documental opcional también admite el mismo TOML:
~~~sh
python -m marketing_web_analytics.intelligence.acquire --site example --url https://example.com/ --confirm-authorized
~~~
No descarga todo el texto de todas las páginas automáticamente; el
almacén documental sigue siendo independiente y acotado.

## Rastreo incremental y trazabilidad

Cada ejecución vuelve a consultar robots.txt, sitemaps y las páginas
descubiertas desde las raíces actuales; no copia la frontera anterior
ni considera eliminada una URL solo porque no aparezca. El crawler usa
un caché local de extracción de la representación anterior para URLs
exactas con ETag fuerte. Si la URL devuelve HTTP 304 y confirma el mismo
ETag, se reutilizan metadatos y enlaces extraídos, incluyendo multiplicidad,
y se aplican de nuevo el alcance y presupuestos actuales. Se registra el
304 real en la adquisición y el estado 200 de la representación validada
en el nodo. Si el servidor devuelve contenido nuevo se analiza de nuevo;
si el validador es débil, ausente, ambiguo o no reutilizable se descarga
normalmente. Un 304 no verificable fuerza una petición incondicional
acotada; un segundo 304 no solicitado es un error. No se envían validadores
a destinos de redirección. No se reutiliza contenido sin revalidación.
Un cambio de alcance, versión del extractor o caché incompatible provoca
una descarga normal. --full omite el caché previo y genera uno nuevo.

El caché derivado (256 MiB, máximo 100.000 entradas, 1 MiB por entrada)
no guarda cuerpos HTML; permanece privado. Solo se conserva para el
grafo publicado correspondiente. El ahorro principal es de bytes
transferidos y parseo, no de número de peticiones ni de espera obligatoria.
El beneficio depende de que los servidores implementen ETag correctamente.
No se debilitan TLS, DNS, robots, aislamiento, autorización ni límites.

Por cada sitio:

- crawl-AAAAMMDDTHHMMSS.microsegundosZ-ID.json: snapshot histórico, UTC,
  con identificador único y created_at. Se conservan incluso los parciales.
- graph.json: copia atómica del snapshot publicado que consume el servidor.
  Una ejecución completa según los límites sustituye el grafo actual;
  una parcial no sustituye un grafo completo anterior del mismo alcance. Antes de obtener
  el primero completo, se publica el último parcial no cancelado y
  se marca complete=false. Un error o cancelación no borra el anterior.
- navigation-AAAAMMDDTHHMMSS.microsegundosZ-ID.json: grafo de navegación
  antes de explorar las URLs del histórico, si existían candidatos.
- reconciliation-AAAAMMDDTHHMMSS.microsegundosZ-ID.json: auditoría de las
  URLs del histórico, con métricas visibles acumuladas, estados HTTP,
  redirecciones, canonicalización y conectividad observada. Comparte ID con
  el snapshot expandido, que referencia ambos archivos en `crawl.supplemental`.
  Los dos grafos son compatibles con el visor existente. Consulta [crawl.md](crawl.md#reusing-collected-urls-automatically).
- page-cache.json: extracción reutilizable del grafo publicado.
- analytics.sqlite (o el nombre configurado), logs de GSC y crawler.

El campo crawl.complete describe la finalización según contrato, no un
censo del sitio. El agotamiento de la frontera con exclusiones legítimas
por robots o alcance (excepto una semilla denegada) puede ser completo.
No se permiten peticiones adicionales a URL denegadas. Si no se puede
obtener o interpretar una política robots, el rastreo sigue fallando de
forma segura y se considera incompleto. `failed_acquisitions` conserva
el recuento de todas las adquisiciones con error; `robots_denied_acquisitions`
y `technical_failed_acquisitions` lo desglosan. `incomplete_reasons` y el
registro `Crawl coverage` explican las causas de incompletitud.
Además, crawl.baseline_crawl_id y crawl.revalidated_pages
identifican la reutilización. El ID real del snapshot se mantiene en el
contenido aunque el alias se llame graph.json. Conserva los snapshots
para comparar con compare-graphs. No interpretes ausencia en un rastreo
parcial como eliminación; una URL que devuelve 404/410 es una observación
HTTP, y una URL no descubierta no prueba que haya desaparecido.
No hay borrado automático de snapshots. Ejecuta un solo proceso de
adquisición por directorio/base de datos; no solapes dos tareas diarias.
Puedes programar la parte crawl con el programador de tu sistema;
la colección Google necesita consentimiento cuando faltan días.

Los ejemplos son contratos de CLI; la validación automatizada emplea
fixtures sintéticos, no datos corporativos ni peticiones de pago.

## Recuperar un rastreo incompleto

Los presupuestos operativos de `[crawler]` (o las excepciones por sitio
en `[sites.crawler]`) se respetan sin recortes silenciosos. El TOML valida
hasta 100.000 adquisiciones, un millón de peticiones y descubrimientos,
dos millones de apariciones de enlaces, 32 MiB por cuerpo, 64 GiB de cuerpos
aceptados y siete días. Los ejemplos proponen un presupuesto de 30.000
páginas, 100.000 peticiones, 200.000 descubrimientos, dos millones de
apariciones, 16 GiB y 48 horas, no una estimación de cobertura.
Se mantienen HTTPS, robots y un segundo mínimo de separación de peticiones.
El piloto mantiene su perfil restringido. Las apariciones se agregan en
pares origen-destino y `edges[].count` guarda la multiplicidad. El lector
admite hasta 512 MiB, un millón de nodos y dos millones de aristas; mide
la memoria real antes de elevar los presupuestos. No son garantías de
capacidad para todos los metadatos o equipos.
Ctrl+C solicita una cancelación cooperativa y guarda un snapshot fechado
incompleto después del bootstrap, sin reemplazar `graph.json`.
Una segunda pulsación puede abortar el guardado. Si se cancela durante
robots inicial, puede no existir un snapshot recuperable.

Los errores se resumen por tipo: tamaño, timeout, DNS, TLS, conexión,
protocolo HTTP, política de red y otros fallos. Si una representación no
cabe en el presupuesto restante reducido, el rastreo se detiene con
`response_byte_budget` en lugar de marcar todas las URL siguientes como fallidas.
El límite cuenta cuerpos aceptados, no todos los bytes de red.

Para continuar el intento incompleto más reciente de un sitio, sin descargar
de nuevo las observaciones directas HTTP 200 previamente correctas:

~~~sh
marketing-web-analytics crawl --site example --recover --confirm-authorized
~~~

Se leen los robots y sitemaps actuales, se recorre la frontera con enlaces
previos conservados y se adquieren las URL pendientes o fallidas alcanzables.
Los redireccionamientos se vuelven a verificar. Se exige el mismo alcance.
Si hubo enlaces omitidos, solo se conservan las extracciones completas por
origen, identificadas por `crawl.incomplete_link_sources`. En snapshots
anteriores sin esa información, se conserva únicamente el prefijo verificable
antes del límite de enlaces o las extracciones completas del caché asociado.
Las páginas con enlaces inciertos se vuelven a adquirir; si ninguna extracción
completa se puede demostrar, se informa del bloqueo sin modificar el snapshot.
No se reutiliza una página ahora denegada por robots. Los errores de recuperación
indican la condición de bloqueo; el traceback completo queda en el último
`crawl-*.log` local (puede contener rutas o URL privadas).
Cada adquisición retenida tiene `retained_from` (ID de su observación anterior);
`crawl.recovered_from` y `crawl.retained_pages` identifican la recuperación.
El resultado mezcla observaciones de distintos momentos, no demuestra frescura
ni que las URL no redescubiertas hayan desaparecido. El rastreo diario normal
sigue revalidando todas las representaciones que usa. Los presupuestos de
peticiones y bytes corresponden al nuevo intento, y el límite de páginas
incluye las observaciones retenidas. El snapshot anterior no se modifica.

## Enlaces externos e histórico en el visor

Las pestañas **Enlaces externos** e **Histórico URL** están disponibles tanto
en la interfaz del servidor como en el HTML portátil. Los CSV de enlaces se
seleccionan localmente en el navegador; no se almacenan en el servidor ni
amplían el ámbito del crawler. El servidor lee automáticamente el informe de
reconciliación asociado al grafo publicado cuando existe. El HTML portátil
permite cargarlo manualmente. El ID de rastreo y el sitio deben coincidir.
Consulta [la guía del visor](portable-viewer.md#enlaces-externos-e-histórico-de-url).
