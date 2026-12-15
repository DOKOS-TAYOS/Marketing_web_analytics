# Marketing Web Analytics

Local-first website structure and organic-search analytics for authorized
websites. Collect Search Console history and crawl websites incrementally,
explore JSON/SQLite in a portable HTML viewer, or use the authenticated
local web app with optional Qwen or OpenAI inference. No Docker or external
database server is required.

## Puesta en marcha: comandos directos

Requisitos: Git, Python 3.11+ (3.13 probado en CI) y Chrome/Edge.
No necesitas Docker. Los comandos siguientes son para Windows PowerShell,
desde la raíz del repositorio. No necesitas activar el entorno virtual.
En Linux/macOS, consulta la [preparación común](docs/puesta-en-marcha.md#preparación-común-para-b-c-y-d)
y utiliza `.venv/bin/python` en lugar de `.\.venv\Scripts\python.exe` para
los comandos de Python. La sintaxis de variables y demás comandos de
PowerShell es específica de Windows.

| Quiero… | Ir a |
| --- | --- |
| Instalar o actualizar | [1. Instalación](#1-instalación) |
| Configurar una web por primera vez | [2. Configuración inicial](#2-configuración-inicial) |
| Hacer Crawl | [3. Crawl](#3-crawl) |
| Hacer Collect | [4. Collect](#4-collect) |
| Actualizar ambos | [5. Crawl y Collect](#5-crawl-y-collect) |
| Arrancar el servidor local | [6. Servidor local](#6-servidor-local) |
| Arrancar el gateway y conectar Sites | [7. ChatGPT Sites](#7-chatgpt-sites) |
| Abrir solo los archivos HTML/SQLite | [8. Visor sin servidor](#8-visor-sin-servidor) |

### 1. Instalación

Primera instalación completa (crawler, Google, servidor e IA):

~~~powershell
git clone https://github.com/DOKOS-TAYOS/Marketing_web_analytics.git
cd Marketing_web_analytics
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install ".[server,ai,intelligence]" -r requirements-gsc.txt
.\.venv\Scripts\python.exe -m marketing_web_analytics --help
~~~

Si ya tienes el repositorio y el entorno virtual, actualiza desde un
checkout limpio en main, sin trabajos de adquisición activos:

~~~powershell
git pull --ff-only
.\.venv\Scripts\python.exe -m pip install ".[server,ai,intelligence]" -r requirements-gsc.txt
~~~

Si solo necesitas Crawl, Collect y HTML (sin servidor ni IA), el comando
de instalación, después de crear .venv, es:

~~~powershell
.\.venv\Scripts\python.exe -m pip install . -r requirements-gsc.txt
~~~

### 2. Configuración inicial

**Solo una vez.** Si ya tienes config.toml, no vuelvas a ejecutar el
asistente ni sobrescribas .env; pasa directamente a los comandos diarios.

Para una web nueva, sustituye los tres valores de ejemplo por el ID estable
de tu web, su URL HTTPS y su propiedad exacta de Search Console:

~~~powershell
$site = "example"
$url = "https://example.com/"
$property = "sc-domain:example.com"
.\.venv\Scripts\python.exe scripts/setup_workspace.py --mode local --site-id $site --url $url --property $property
~~~

Si únicamente quieres adquirir datos sin servidor, usa `--mode offline`
en lugar de `--mode local`. Si quieres preparar la conexión de Sites desde
el comienzo, usa `--mode sites` en su lugar. Ejecuta un solo modo.

Para reutilizar un grafo y SQLite existentes, colócalos en
data/example/graph.json y data/example/analytics.sqlite (cambia example por
tu ID); si tienen alcance explícito y una única propiedad válida, puedes
usar en su lugar:

~~~powershell
.\.venv\Scripts\python.exe scripts/setup_workspace.py --mode local --site-id example
~~~

Para Crawl sin Google, omite `--property $property` en la configuración
de una web nueva. Para Collect, habilita Search Console API, consigue
acceso de lectura a la propiedad y coloca el JSON OAuth Desktop en
../mwa-private/client_secret.json (o indica `--client-secrets RUTA`).
Para Collect desatendido/Sites usa una [cuenta de servicio autorizada](docs/search-console.md#service-account-for-unattended-collection).
Los detalles de Google están en la [guía de usuario](docs/guia-usuario.md).
No confundas la propiedad de Search Console con una de GA4.

Revisa config.toml (hosts, alcance y límites); el modo local/Sites genera
una contraseña privada en .env si este no existe. Por defecto configura
GPT-6 Luna y Qwen 3.5 4B. Para configurar sin IA añade `--providers none`
al asistente, o selecciona `--providers local` / `--providers cloud`.
Para Cloud debes configurar OPENAI_API_KEY en .env; para Local debes
arrancar llama.cpp y comprobar alias/puerto. En Windows con NVIDIA/WSL2
puedes añadir `--managed-wsl` al asistente (con proveedor local) y ejecutar
una vez `.\scripts\install_llama_wsl.ps1`. No inicies otro llama-server en
el mismo puerto. Consulta [configuración de IA](docs/configuracion-ia.md)
y [WSL/CUDA](docs/instalacion-llama-wsl.md). La adquisición no utiliza IA.

Después de revisar la configuración:

~~~powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics check-config
.\.venv\Scripts\python.exe -m marketing_web_analytics init
~~~

Estos dos comandos no rastrean webs ni consultan Google. Si algún comando
falla, revisa su error antes de continuar.

### 3. Crawl

Desde la raíz, para un sitio configurado (cambia example por su ID).
Ejecuta solo cuando tengas autorización sobre los hosts configurados:

~~~powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics crawl --site example --confirm-authorized
~~~

Salida: data/example/graph.json y snapshots/logs del rastreo. Es incremental
por defecto; un resultado parcial no reemplaza un grafo completo compatible.

### 4. Collect

Con las credenciales de Google y la propiedad ya configuradas, primero
consulta el plan local y luego, si tienes autorización, recoge el histórico:

~~~powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics plan --site example
.\.venv\Scripts\python.exe -m marketing_web_analytics collect --site example --confirm-authorized
~~~

Salida: data/example/analytics.sqlite. OAuth Desktop puede abrir el
navegador para autorizar; la cuenta de servicio no lo necesita. Se reutilizan
los checkpoints disponibles. No necesitas iniciar el servidor.

### 5. Crawl y Collect

Como alternativa a los dos bloques anteriores, ejecuta ambos secuencialmente
para un sitio autorizado:

~~~powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics acquire-all --site example --confirm-authorized
~~~

Para todos los sitios configurados y autorizados, usa `--all` en lugar de
`--site example`. El comando hace Crawl antes de Collect; un Crawl posterior
puede incorporar candidatos URL de la SQLite ya recogida. No ejecutes
adquisiciones concurrentes. Para recuperación o actualización completa,
consulta [workspace](docs/workspace.md).

### 6. Servidor local

Necesitas la instalación completa, config.toml, .env con contraseña y un
grafo disponible para cada sitio del catálogo (adquirido o importado).
No necesitas volver a hacer Crawl/Collect cada vez que arranques.

~~~powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics serve --check-config
.\.venv\Scripts\python.exe -m marketing_web_analytics serve
~~~

Abre **http://127.0.0.1:8000**. Usuario: operator; contraseña:
MWA_OPERATOR_PASSWORD de .env (o los valores de tu configuración).
Mantén el terminal abierto; Ctrl+C detiene el servidor. Desde el panel
puedes usar Collect/Crawl si está habilitada la adquisición, además del
visor, chat e inteligencia cuando estén configurados. Recarga al terminar
la adquisición; reinicia si cambia el catálogo.

### 7. ChatGPT Sites

Sites es opcional: el backend sigue siendo el servidor anterior, el
gateway escucha en 127.0.0.1:8001 y el Site se conecta al gateway por HTTPS.
**El Quick Tunnel es exclusivamente para una prueba privada con datos
sintéticos. No expongas tu workspace real ni el puerto 8000.**

#### Preparar la prueba (una vez)

Usa una instalación completa. Si todavía no tienes .env, el asistente de
la sección 2 con `--mode sites` lo genera con contraseña y token distintos.
No hagas Crawl/Collect de los valores ficticios. Si tienes .env previo,
conserva MWA_OPERATOR_PASSWORD y añade MWA_SITE_API_TOKEN con un secreto
aleatorio independiente de al menos 32 caracteres (reutiliza el token del
Site si ya existe). Puedes generar uno localmente con:

~~~powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
notepad .env
~~~

Copia el resultado en MWA_SITE_API_TOKEN únicamente en el fichero privado.
No compartas la salida. Comprueba que cloudflared está instalado
([instalación oficial](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)).

~~~powershell
if (-not (Test-Path data/demo)) { .\.venv\Scripts\python.exe -m marketing_web_analytics demo --output data/demo }
if (-not (Test-Path server.toml)) { Copy-Item examples/legacy/config.server.example.toml server.toml }
~~~

Comprueba que data/demo contiene solo datos sintéticos y que server.toml
contiene únicamente el catálogo demo, sin perfiles de IA activos.
Si existe otro server.toml, no lo sobrescribas ni lo uses para esta prueba.
El modo demo es de solo lectura y no necesita Google ni IA.

#### Arranque: tres terminales simultáneos

Todos desde la raíz. Detén antes cualquier otro servidor en el puerto 8000.

**Terminal 1: servidor sintético (8000).** Introduce la misma contraseña
privada MWA_OPERATOR_PASSWORD de .env:

~~~powershell
$env:MWA_OPERATOR_PASSWORD = [System.Net.NetworkCredential]::new("", (Read-Host "Contraseña de operador" -AsSecureString)).Password
.\.venv\Scripts\python.exe -m marketing_web_analytics.server.app --config server.toml --check-config
.\.venv\Scripts\python.exe -m marketing_web_analytics.server.app --config server.toml
~~~

Comprueba el panel en http://127.0.0.1:8000 antes de continuar.

**Terminal 2: gateway Sites (8001), inicialmente de solo lectura.**

~~~powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics.server.sites_gateway --env-file .env
~~~

**Terminal 3: túnel HTTPS.**

~~~powershell
cloudflared tunnel --url http://127.0.0.1:8001
~~~

En el Site privado configura estas variables en su runtime servidor:

| Variable | Valor |
| --- | --- |
| MWA_BACKEND_URL | URL HTTPS `*.trycloudflare.com` que muestra el túnel |
| MWA_SITE_API_TOKEN | El token independiente de .env |

Si aún no existe el Site, créalo siguiendo [SITES_PROMPT.md](docs/SITES_PROMPT.md).
No hay un comando local que lo cree o publique automáticamente. Si reinicias
el túnel, actualiza MWA_BACKEND_URL. Verifica identidad y autorización de
visitantes, CSRF y respuestas 401/200 según el [contrato Sites](docs/SITES.md).
Mantén los tres procesos abiertos y deténlos con Ctrl+C al terminar la prueba.

**Solo para un workspace autorizado y un transporte estable ya validados**,
el servidor habitual se arranca como en la sección 6 y el gateway con
acciones y adquisición, si ambas han sido aceptadas, así:

~~~powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics.server.sites_gateway --env-file .env --allow-actions --allow-acquisition
~~~

No uses estas opciones como paso de la primera prueba de solo lectura.
Collect remoto requiere una cuenta de servicio en el host, y el workspace
debe tener [acquisition].enabled = true. No compartas credenciales ni datos.
En Linux, consulta los comandos nativos y el procedimiento de autenticación
en [Sites](docs/SITES.md).

### 8. Visor sin servidor

Abre [dist/viewer.html](dist/viewer.html) directamente en Chrome/Edge
(descarga el HTML raw desde GitHub), carga graph.json y opcionalmente
analytics.sqlite. No necesitas instalar Python ni arrancar el servidor
si ya tienes los archivos. [Manual del visor](docs/portable-viewer.md).

## One configuration

Use [config.workspace.example.toml](config.workspace.example.toml) for all
native workflows. The setup helper creates a private config.toml for
offline, local or Sites use, reuses existing data scope and property when
available, and never overwrites config.toml or .env.

- [Main configuration](config.workspace.example.toml): bounded operational
  crawler, Search Console, local server, GPT-6 Luna, Qwen 3.5 4B, diagnostics
  and commercial intelligence; monthly application budget of USD 5 (not a provider billing cap).
- [.env.example](.env.example): private credentials only.
- [Taxonomy](config.taxonomy.example.toml): default commercial classification.
- [Legacy examples](examples/legacy/README.md) and [Docker deployment](docs/instalacion-servidor.md#3-docker-compose):
  specialized formats, not the normal installation path.

See the [detailed quick start](docs/puesta-en-marcha.md) for scenario-specific
configuration, credentials and troubleshooting. The commands above were
checked against the repository entry points; the command sequences have
not been executed as part of this documentation update.

## Try it without network or credentials

~~~sh
python -m marketing_web_analytics demo --output data/demo
~~~

Open data/demo/viewer.html. The command creates a new synthetic directory
with a graph, historical analytics and a self-contained HTML; it does not
replace existing data. The committed portable viewer can open these files.

## Operation and maintenance

Read the [documentation index](docs/README.md) for AI setup, Google OAuth,
recovery, exports, Docker, the Sites gateway, diagnostics, architecture
and maintenance. The native crawler respects explicit host/scope policy,
robots.txt, sequential pacing and budgets. The local web app adds
authenticated same-origin APIs, read-only analytics tools, optional
inference and commercial reports. Workspace acquisition does not call AI.

~~~sh
python -m unittest discover -s tests -v
~~~

CI exercises Python 3.11/3.13, Windows/Linux, and offline Chromium. See
[maintenance](docs/maintenance.md) for additional tests. Real providers,
corporate data, paid inference, operational and security acceptance require
separate authorization and validation. Quick Tunnels are for private
synthetic trials, not production. Do not commit credentials or data.

## License

Project-authored software is licensed under [MIT](LICENSE). Third-party
dependencies and bundled assets retain their own terms and notices
([THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)). This does not grant rights
to collected content, analytics, models or external services. Commercial
distribution/deployment requires review of exact artifacts and applicable terms.