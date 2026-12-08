# Guía de adquisición y autorización Google (referencia manual)

**Empieza por [puesta en marcha](puesta-en-marcha.md).** Esta referencia conserva el flujo manual anterior y los pasos detallados para Google OAuth, piloto y exportación. Para uso diario, utiliza el workspace único y sus comandos cortos.

**Nuevo flujo recomendado para compartir datos:** [visor portátil reutilizable](portable-viewer.md). Descarga el HTML una vez; usa `crawl` con el perfil ampliado o `pilot-crawl --data-only` para una comprobación inicial, y abre el JSON y el SQLite directamente en el navegador. Los pasos de instalación, adquisición y autorización Google de esta guía siguen siendo válidos. El informe combinado de la sección 5 corresponde a la exportación anterior, que permanece disponible.

Para analizar una web propia o autorizada, combinar su estructura con datos de Google Search Console y abrir el resultado en el navegador. No hace falta saber programar, instalar CrawlSEO, Docker, PostgreSQL ni desplegar un servidor. La aplicación se instala y ejecuta en tu ordenador; el informe HTML funciona sin Internet una vez generado.

**Estado actual:** versión de desarrollo, no una publicación definitiva. El piloto ha sido aceptado funcionalmente por el operador. Para uso interno ordinario está disponible `crawl`, con HTTPS, autorización explícita y límites ampliados; el piloto de 25 páginas se conserva para comprobaciones iniciales. La aceptación comunicada no sustituye una auditoría de seguridad independiente ni acredita por sí sola el consentimiento OAuth real.

## 1. Instalar en el ordenador

Necesitas Python 3.11 o posterior (recomendamos 3.13, probado en CI), un navegador basado en Chromium (Chrome o Edge) y acceso al repositorio. Descarga Python desde [python.org](https://www.python.org/downloads/). En Windows, habilita la opción de añadir Python al PATH si el instalador la ofrece.

En [GitHub](https://github.com/DOKOS-TAYOS/Marketing_web_analytics), pulsa **Code > Download ZIP** y extrae el contenido en una carpeta privada. Si ya tienes Git, puedes clonar el repositorio:

~~~sh
git clone https://github.com/DOKOS-TAYOS/Marketing_web_analytics.git
cd Marketing_web_analytics
~~~

Abre una terminal en la carpeta que contiene README.md y pyproject.toml. Los comandos de las siguientes secciones se ejecutan desde esa carpeta.

**Windows (PowerShell):**

~~~powershell
python --version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install . -r requirements-gsc.txt
~~~

**Linux (terminal):**

~~~sh
python3 --version
python3 -m venv .venv
./.venv/bin/python -m pip install . -r requirements-gsc.txt
~~~

Si Linux no permite crear el entorno, instala el paquete venv correspondiente a tu distribución. La instalación puede descargar dependencias; no instala ningún servidor. Si no vas a conectar Google, omite la parte "-r requirements-gsc.txt".

Para que los comandos posteriores sean iguales en ambos sistemas, activa el entorno:

~~~powershell
# Windows PowerShell
.\.venv\Scripts\Activate.ps1
~~~

~~~sh
# Linux
source .venv/bin/activate
~~~

Si PowerShell bloquea la activación, no cambies la política de seguridad: sustituye "marketing-web-analytics" en los comandos siguientes por ".\.venv\Scripts\python.exe -m marketing_web_analytics". En Linux puedes usar "./.venv/bin/python -m marketing_web_analytics" sin activar el entorno.

Comprueba la instalación:

~~~sh
marketing-web-analytics --help
marketing-web-analytics demo --output data/demo
~~~

Abre data/demo/viewer.html haciendo doble clic o con Chrome/Edge. La demo contiene datos ficticios y no hace peticiones de red. Si el directorio ya existe, usa otro nombre. En el selector de idioma del informe puedes elegir español.

## 2. Analizar tu web (sin Google todavía)

Si aún no tienes un `config.toml`, copia `examples/legacy/config.pilot.example.toml` a `config.toml`. Si ya existe, edítalo en lugar de sobrescribirlo. Puedes hacerlo con el explorador de archivos o desde la terminal:

~~~powershell
# Windows
Copy-Item examples/legacy/config.pilot.example.toml config.toml
~~~

~~~sh
# Linux
cp examples/legacy/config.pilot.example.toml config.toml
~~~

Abre config.toml con un editor de texto. Cambia la URL del apartado [site] por la dirección HTTPS de la web que tienes autorización para analizar. No cambies las comillas ni el nombre start_url. Revisa las exclusiones de [scope] y conserva los límites de ejemplo (15 páginas y 50 peticiones) para la primera prueba.

~~~toml
[site]
start_url = "https://example.com/"
~~~

Sustituye example.com por tu web real. Si la web utiliza www, pon el host correcto; el piloto no sigue redirecciones a otro host. La configuración de Google no va en este archivo. Los comandos de Google reciben la propiedad y la ruta del JSON de credenciales por separado.

~~~sh
marketing-web-analytics check-config --config config.toml
marketing-web-analytics pilot-crawl --config config.toml --confirm-authorized
~~~

El segundo comando realiza peticiones reales. Cada 1,5 segundos verás las peticiones y adquisiciones acumuladas, las adquisiciones por segundo y los errores de adquisición. Los máximos indicados son límites configurados, no el tamaño total de la web. Al terminar se distingue el tiempo de rastreo del total con exportación. La línea Timing desglosa las esperas obligatorias, las peticiones HTTP (incluidos los procesos aislados), el resto del trabajo local y la exportación; puedes compartir esa línea para diagnosticar rendimiento sin exponer direcciones de páginas. Usa la confirmación solo si tienes autorización sobre esa web. Se aplican robots.txt, las exclusiones y los límites de seguridad. No intentes eliminar estas protecciones.

En data/pilot se guardarán, si el rastreo produce un snapshot:

- crawl-ID.json: estructura del sitio, páginas observadas, enlaces, cobertura y errores.
- crawl-ID.html: informe listo para abrir en Chrome/Edge.

El ID se genera en cada ejecución y aparece en la consola. Conserva el JSON de esa ejecución para combinarlo con Google después. Si el rastreo es incompleto, puede conservar un snapshot parcial. No confundas el último informe de una ejecución anterior con uno nuevo si la ejecución actual falla.

## 3. Conectar Google Search Console (configuración inicial, una sola vez)

Para Sites o automatización utiliza la [cuenta de servicio de Google](search-console.md#service-account-for-unattended-collection). Los pasos de esta sección describen exclusivamente la alternativa OAuth Desktop interactiva.

Si el permiso lo tiene otra persona de la organización, un propietario puede añadir tu cuenta en Search Console > Ajustes > Usuarios y permisos. Empieza por acceso restringido, que permite consultar Rendimiento. No necesitas usar una cuenta ajena en el ordenador. En OAuth, elige tu propia cuenta.

No es Google Analytics (GA4). Search Console proporciona impresiones, clics, consultas y posición en la búsqueda orgánica de Google. Necesitas una cuenta con acceso a los datos de rendimiento de la propiedad; la propiedad debe estar verificada por su propietario.

1. Abre [Search Console](https://search.google.com/search-console/) y comprueba que puedes ver el apartado Rendimiento de tu web. Si no aparece, solicita acceso al propietario o verifica tu propia propiedad siguiendo las [instrucciones de Google](https://support.google.com/webmasters/answer/34592?hl=es).
2. En [Google Cloud Console](https://console.cloud.google.com/), crea un proyecto (por ejemplo, Marketing Web Analytics) o selecciona uno autorizado. El proyecto es para habilitar la API, no para alojar nuestra aplicación.
3. En [Biblioteca de APIs](https://console.cloud.google.com/apis/library), busca **Google Search Console API** y pulsa Habilitar. Comprueba que sigues en el proyecto correcto.
4. Abre Google Auth Platform > Branding (pantalla de consentimiento). Si está sin configurar, inicia la configuración, indica el nombre de la aplicación y tus correos de soporte/contacto. En Audience elige External para una cuenta personal normal, o Internal si tu organización lo permite. Si usas External en modo Testing, añade como usuario de prueba el correo con acceso a Search Console.
5. En Data Access, añade únicamente este permiso de lectura (puedes introducirlo manualmente):

   https://www.googleapis.com/auth/webmasters.readonly

6. En Google Auth Platform > Clients > Create Client, elige **Desktop app / Aplicación de escritorio**, ponle un nombre y crea el cliente. No elijas Web application, cuenta de servicio ni API key. Descarga el JSON en el diálogo de creación: Google puede mostrar el secreto solo en ese momento.

Guarda el JSON descargado, sin modificarlo, como client_secret.json en una carpeta privada fuera del repositorio. Por ejemplo, crea mwa-private dentro de tu carpeta personal:

~~~powershell
# Windows
New-Item -ItemType Directory -Force "$HOME/mwa-private"
~~~

~~~sh
# Linux
mkdir -p "$HOME/mwa-private"
chmod 700 "$HOME/mwa-private"
~~~

Mueve allí el archivo descargado con el explorador de archivos y renómbralo client_secret.json. Asegúrate de que no termina en .json.json. Restringe el acceso a esa carpeta a tu usuario (en Linux, chmod 600 "$HOME/mwa-private/client_secret.json"; en Windows, revisa los permisos de la carpeta).

El programa recibe la ruta con --client-secrets; no tienes que pegar el secreto en código, TOML, variables de entorno ni chat. No lo subas a Git ni lo compartas. La aplicación no guarda tokens en disco. Puedes revocar su acceso desde la configuración de seguridad de tu cuenta de Google.

Fuentes oficiales de los pasos (consultadas el 3 de diciembre de 2026): [requisitos de Search Console API](https://developers.google.com/webmaster-tools/v1/prereqs), [pantalla de consentimiento](https://developers.google.com/workspace/guides/configure-oauth-consent), [credenciales OAuth](https://developers.google.com/workspace/guides/create-credentials), [gestión de clientes](https://support.google.com/cloud/answer/15549257?hl=en) y [OAuth de escritorio](https://developers.google.com/identity/protocols/oauth2/native-app). Los nombres del menú pueden variar según el idioma o las políticas de la organización.

## 4. Descargar los datos de Google

Localiza el tipo exacto de propiedad en Search Console. El identificador de dominio es, por ejemplo, sc-domain:example.com; el de prefijo de URL es, por ejemplo, https://www.example.com/. Usa el identificador real, incluido protocolo y barra final si corresponde. No conviertas una propiedad de prefijo en una de dominio.

Este ejemplo utiliza una propiedad de dominio ficticia y fechas históricas de ejemplo. Sustituye la propiedad y selecciona fechas que Search Console ya muestre como definitivas (máximo 500 días por recogida). Los días se interpretan en la zona horaria del Pacífico de Search Console. Ejecuta la orden completa en una sola línea, en PowerShell o Linux:

~~~sh
marketing-web-analytics collect-gsc --client-secrets "$HOME/mwa-private/client_secret.json" --database "$HOME/mwa-private/analytics.sqlite" --property "sc-domain:example.com" --start 2026-11-01 --end 2026-11-07 --confirm-authorized --resume
~~~

Se abrirá el navegador para que inicies sesión con tu cuenta autorizada y concedas el permiso de lectura. Comprueba que el cliente es el que acabas de crear y que la cuenta y el permiso son correctos. No continúes si Google bloquea la autorización o hay permisos inesperados; revisa la configuración o consulta al administrador. La terminal debe permanecer abierta mientras autorizas (espera de callback limitada a 180 segundos). Puedes cancelar con Ctrl+C: se detiene el proceso de recogida y se conservan los días ya confirmados. Para diagnóstico añade `--verbose --log-file "$HOME/mwa-private/collect-01.log"` (nombre nuevo en cada ejecución). Los mensajes no contienen credenciales ni consultas. El archivo de log del proceso hijo puede terminar de forma abrupta al cancelar. Si hay días pendientes en futuras ejecuciones, puede volver a solicitar consentimiento.

Se creará analytics.sqlite en mwa-private automáticamente cuando se guarde el primer día válido; no hay que instalar SQLite ni crear la base a mano. --resume reutiliza días con resultados visibles agotados y vuelve a intentar días ausentes o limitados. No implica que Google haya devuelto todas las búsquedas.

Puedes comprobar qué fechas se han almacenado sin autenticarte:

~~~sh
marketing-web-analytics plan-gsc --database "$HOME/mwa-private/analytics.sqlite" --property "sc-domain:example.com" --start 2026-11-01 --end 2026-11-07
~~~

## 5. Abrir la web y Google juntos en un solo informe

Utiliza el nombre exacto del JSON obtenido en el paso 2, no el HTML. Sustituye crawl-ID.json, la propiedad y las fechas por tus valores. Mantén la misma base y propiedad que usaste al recoger los datos.

~~~sh
marketing-web-analytics report-bundle "data/pilot/crawl-ID.json" --output data/report-first --analytics-db "$HOME/mwa-private/analytics.sqlite" --property "sc-domain:example.com" --start 2026-11-01 --end 2026-11-07 --interactive-analytics
~~~

Abre data/report-first/viewer.html. La vista Explorar reúne el listado, el grafo y el detalle de página; puedes cambiar entre resumen, enlaces y analítica en el inspector. Las oportunidades, consultas compartidas y cobertura tienen vistas propias, accesibles desde la barra superior. El directorio también contiene graph.json, pages.csv (para Excel), pages.json y manifest.json. El informe se genera localmente sin contactar de nuevo con Google. No hace falta ejecutar ningún servidor para abrirlo.

--interactive-analytics incluye consultas individuales en el HTML y permite fechas, consultas compartidas, observaciones diarias y comparaciones temporales dentro del intervalo exportado. Omite esa opción para un informe con métricas agregadas y sin consultas individuales. Los informes pueden contener datos sensibles incluso sin esa opción; guárdalos de forma privada. La exportación interactiva rechaza más de 100.000 observaciones o 32 MiB de detalle serializado/escapado; si falla, reduce el intervalo o elimina la opción.

Interpretación: el tamaño del nodo puede representar métricas; las flechas son enlaces observados, no un árbol inferido. El diagrama muestra subgrafos de hasta 60 nodos por página; los filtros recorren el conjunto. Una métrica ausente no equivale a cero. La unión con Google usa URL exactas, por lo que pueden existir filas sin correspondencia. El CTR se calcula como clics/impresiones y la posición se pondera por impresiones. Las oportunidades son señales de revisión, no diagnósticos definitivos. Para una comparación de fechas, incluye ambos intervalos en la recogida y en la exportación.

## 6. Actualizar cada semana

Mantén la misma carpeta privada, el JSON de Google y la base SQLite. Selecciona nuevas fechas definitivas, repite collect-gsc con --resume y, si quieres actualizar la estructura, ejecuta de nuevo el piloto autorizado. Genera otro informe con un directorio nuevo, por ejemplo data/report-2026-12-03. Para comparar la estructura anterior con la nueva añade --baseline seguido de la ruta del JSON anterior compatible.

~~~sh
marketing-web-analytics verify-bundle data/report-first
~~~

Esto verifica los hashes del informe; no garantiza que el rastreo sea completo. Guarda los informes y la base en copias de seguridad privadas. Para actualización desatendida utiliza la cuenta de servicio; no se guardan tokens de acceso en disco.

## 7. Si algo falla

| Problema | Qué revisar |
| --- | --- |
| Python o el comando no se reconoce | Comprueba la instalación de Python, la carpeta actual y el entorno virtual. Usa el ejecutable del entorno directamente si no puedes activarlo. |
| No aparece un informe nuevo | Comprueba el código de salida, la URL HTTPS, robots.txt, el alcance y las rutas de salida. No reutilices por error un snapshot antiguo. |
| Google deniega el acceso o no abre el navegador | Comprueba el cliente Desktop, la API habilitada, el usuario de prueba, el permiso de lectura, la cuenta con acceso a la propiedad y la disponibilidad del navegador local. Ejecuta en la misma máquina con navegador, no en un servidor remoto sin interfaz gráfica. |
| Error al abrir el JSON de credenciales | Debe ser el JSON original de Desktop con la ruta correcta, no una API key ni una cuenta de servicio. No pegues su contenido en un mensaje de soporte. |
| No aparecen datos o faltan páginas | Comprueba la propiedad exacta, fechas definitivas, cobertura de plan-gsc, errores de cuota y las diferencias de URL. Las filas ausentes no son tráfico cero. |
| El directorio del informe existe | Elige otro nombre de salida. El comando no sobrescribe directorios existentes. |
| Error genérico Operation failed | Revisa rutas, configuración, dependencias y permisos. Los mensajes omiten detalles sensibles intencionadamente. Consulta la documentación técnica; comparte solo información anonimizada. |

Los códigos de salida de adquisición son 0 (operación terminada según su contrato), 1 (incompleta o limitada), 2 (error) y 130 (interrupción). Un 0 no certifica cobertura total de la web ni de Google. Para obtener ayuda sobre una orden concreta, añade --help, por ejemplo marketing-web-analytics collect-gsc --help.

## 8. Instalación, actualización y mantenimiento

La instalación local es el despliegue previsto; no necesitas publicar la web, levantar un contenedor ni abrir puertos. La conexión OAuth usa temporalmente el navegador y un puerto local de loopback. Cuando recibas una actualización del repositorio, conserva config.toml, data/ y mwa-private; actualiza el checkout (git pull --ff-only si lo clonaste y está limpio) o extrae el nuevo ZIP en otra carpeta, y vuelve a ejecutar los comandos de instalación del paso 1. No copies .venv de un sistema operativo a otro. Mantén las copias privadas y no subas credenciales, bases ni informes a Git.

Más información: [piloto](pilot.md), [Search Console](search-console.md), [visualizador](viewer.md), [informes](reports.md), [mantenimiento](maintenance.md), [roadmap](roadmap.md). El [adaptador CrawlSEO](crawlseo.md) es opcional y no interviene en ningún paso de esta guía.

## 9. Recuperar el histórico disponible de una web autorizada

Si tienes autorización sobre `https://example.com/`, utiliza la propiedad exacta que aparece en Search Console: `sc-domain:example.com` solo si existe y tienes acceso; si no, usa el prefijo verificado (por ejemplo, `https://example.com/`). Comprueba primero en Rendimiento las fechas definitivas disponibles. Google conserva aproximadamente 16 meses; recuperar fechas anteriores requiere exportaciones conservadas por la organización. No uses BigQuery si quieres evitar servicios con facturación.

Ejemplo de un intervalo de más de un año, a fecha 2026-12-03 (ajusta las fechas a las definitivas y disponibles en tu propiedad):

~~~sh
marketing-web-analytics collect-gsc --client-secrets "$HOME/mwa-private/client_secret.json" --database "$HOME/mwa-private/analytics.sqlite" --property "sc-domain:example.com" --start 2025-11-03 --end 2026-11-30 --max-requests 1000 --confirm-authorized --resume
marketing-web-analytics plan-gsc --database "$HOME/mwa-private/analytics.sqlite" --property "sc-domain:example.com" --start 2025-11-03 --end 2026-11-30
~~~

Si la recogida se interrumpe, revisa el motivo y repite la misma orden con `--resume`. Si hay una cuota agotada o autorización expirada, resuelve primero ese motivo. No se garantiza recuperar todas las consultas. Conserva la base para futuras actualizaciones. Si el visor supera sus límites de memoria o intervalo, selecciona un intervalo menor: la base conserva todos los días almacenados.

Para estructura, configura `start_url = "https://example.com/"` y utiliza el rastreo ampliado de la sección 11. El piloto de 25 páginas queda para comprobaciones iniciales. El grafo y el SQLite son fuentes distintas; las URL devueltas por Google también aparecen en Páginas aunque no estén en el grafo.

## 10. Obtener el máximo disponible de varias webs autorizadas

No existe un botón que descubra automáticamente todas las propiedades de la organización. En Search Console, anota los identificadores exactos de las propiedades autorizadas, evita duplicar una propiedad de dominio y sus prefijos solapados, y consulta Rendimiento > Fecha para identificar el primer y último día definitivo disponible. Google normalmente conserva 16 meses; las fechas anteriores requieren exportaciones previas de la organización. Guarda un SQLite separado por propiedad si el tamaño puede ser grande. Usa una carpeta privada distinta para cada sitio. El visor abre un grafo y una propiedad a la vez.

Desde el checkout actualizado, con el entorno virtual y el cliente Desktop configurados como en los pasos 1 y 3, ejemplo PowerShell (ajusta fechas a las definitivas y disponibles; estos comandos no se han ejecutado contra webs reales):

~~~powershell
$py = '.\.venv\Scripts\python.exe'
$private = Join-Path $HOME 'mwa-private'
$property = 'sc-domain:example.com' # solo si es la propiedad exacta autorizada
$database = Join-Path $private 'example-analytics.sqlite'
$start = '2025-08-03' # ejemplo para diciembre de 2026: confirmar retención real
$end = '2026-11-30' # confirmar datos definitivos
& $py -m marketing_web_analytics collect-gsc --client-secrets (Join-Path $private 'client_secret.json') --database $database --property $property --start $start --end $end --max-requests 1000 --confirm-authorized --resume
& $py -m marketing_web_analytics plan-gsc --database $database --property $property --start $start --end $end
~~~

Repite por cada propiedad autorizada con su propio archivo SQLite y fechas. Si hay días ausentes, revisa el motivo y reanuda. Los días limitados pueden seguir limitados después de reintentar; Google no garantiza devolver todas las filas. No uses BigQuery si quieres evitar servicios potencialmente facturables. No elimines la base al actualizar el visor.

Para estructura, prepara un TOML por host exacto autorizado, con salida privada distinta y ejecuta check-config y crawl (sección 11). El piloto alternativo conserva sus máximos de 25 páginas, 80 peticiones, 3 niveles y 120 segundos; no equivale a rastrear toda la web. Para uso ordinario utiliza el perfil ampliado descrito en la sección 11; el piloto sigue disponible. Si ya hay un export estructural compatible de CrawlSEO, existe un [importador offline](crawlseo.md) con límites documentados; tampoco garantiza cobertura total. Páginas incluye las URL que Google devuelve aunque no estén en el grafo. En el visor usa Mapa > Visual para desplegar ramas, y Evolución > Página y sus consultas para el histórico de una URL. Reduce el intervalo si superas los límites del visor. El perfil ampliado permite recoger más páginas, sin garantizar una cobertura exhaustiva.

## 11. Uso ordinario interno: rastreo ampliado

Tras la aceptación funcional comunicada por el operador el 3 de diciembre de 2026, se habilita el perfil ampliado, sin retirar las protecciones de red. Desde el checkout actualizado, copia `examples/legacy/config.production.example.toml` a `config.production.toml` solo si no existe (si existe, edítalo). Sustituye `start_url` por el host HTTPS autorizado y revisa las exclusiones y la salida privada. Para incluir un subdominio o alias, decláralo expresamente en `additional_hosts` solo si también está autorizado. No hay descubrimiento automático de dominios corporativos.

~~~powershell
if (-not (Test-Path config.production.toml)) { Copy-Item examples/legacy/config.production.example.toml config.production.toml }
$py = '.\.venv\Scripts\python.exe'
& $py -m marketing_web_analytics check-config --config config.production.toml
& $py -m marketing_web_analytics crawl --config config.production.toml --confirm-authorized
~~~

El comando escribe JSON con un ID único; abre el archivo y el SQLite en `dist/viewer.html`. No genera el HTML antiguo. El presupuesto operativo se toma del TOML validado: hasta 100.000 adquisiciones, un millón de peticiones y descubrimientos, dos millones de apariciones de enlaces, 64 GiB de cuerpos aceptados y siete días de ejecución cooperativa. Se mantiene HTTPS, un segundo mínimo entre peticiones y robots obligatorio. Ctrl+C solicita guardar un snapshot parcial tras el bootstrap; una segunda pulsación puede interrumpir el guardado. Revisa `crawl.stop_reason` y la cobertura. La configuración única permite recuperación explícita con --recover (véase [workspace](workspace.md)). El visor admite hasta 512 MiB de JSON, un millón de nodos y dos millones de aristas, sujetos a la memoria disponible. La adquisición no demuestra un censo total de la web. Las pruebas utilizan datos sintéticos, no webs corporativas. Para el histórico sigue la sección 10, preservando la base de datos existente.
