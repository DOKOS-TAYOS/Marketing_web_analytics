# Puesta en marcha

Elige una modalidad. **No necesitas instalar un servidor para obtener o
visualizar datos.** Usa Python 3.11+ (3.13 probado en CI) para la adquisición
y el servidor, y Chrome/Edge para el visor. Todos los comandos parten de la
raíz del repositorio. Los ejemplos no contactan con una web sin que confirmes
su autorización.

| Quiero… | Pasos |
| --- | --- |
| Abrir un grafo y SQLite que ya tengo, sin instalar nada | [A. HTML](#a-solo-visualizar) |
| Descargar webs e histórico, sin servidor | [B. Adquisición + HTML](#b-adquisición--html) |
| Usar el panel local con IA y botones Collect/Crawl | [C. Servidor local](#c-servidor-local) |
| Acceder desde un ChatGPT Site privado | [D. Sites](#d-sites-prueba-privada) |
| Actualizar los datos cuando todo está configurado | [E. Uso diario](#e-uso-diario) |

## A. Solo visualizar

Abre [dist/viewer.html](../dist/viewer.html) en el navegador (en GitHub,
descarga el archivo raw). Carga graph.json y, opcionalmente, analytics.sqlite.
Selecciona propiedad y fechas. No necesitas Python, IA, Google ni conexión
a Internet. El visor no llama a modelos ni sube los archivos.
[Manual del visor](portable-viewer.md).

## Preparación común para B, C y D

Si todavía no tienes el repositorio:

~~~powershell
git clone https://github.com/DOKOS-TAYOS/Marketing_web_analytics.git
cd Marketing_web_analytics
~~~

Windows PowerShell:

~~~powershell
if (-not (Test-Path .venv)) { python -m venv .venv }
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
~~~

Linux/macOS (en lugar de PowerShell):

~~~sh
python3 -m venv .venv
py="$PWD/.venv/bin/python"
~~~

En los bloques siguientes, en Linux/macOS sustituye `& $py` por `"$py"`.
No necesitas activar el entorno ni cambiar políticas de PowerShell.

Para importar datos existentes, colócalos en `data/<id>/graph.json` y
`data/<id>/analytics.sqlite`; conserva snapshots y demás archivos asociados.
Si la SQLite tiene otro nombre, usa --database NOMBRE.sqlite.

Para recoger histórico nuevo, necesitas acceso de lectura a la propiedad
de Search Console y Search Console API habilitada en Google Cloud. Usa una
[cuenta de servicio](search-console.md#service-account-for-unattended-collection)
para Sites y tareas desatendidas, u OAuth Desktop para uso interactivo local.
Guarda el JSON privado fuera del checkout, por ejemplo
../mwa-private/client_secret.json. Usa --client-secrets RUTA si es diferente.
[Pasos de OAuth Desktop](guia-usuario.md) y [contrato Search Console](search-console.md).
No hacen falta estas credenciales para visualizar datos existentes.

La configuración principal es
[config.workspace.example.toml](../config.workspace.example.toml).
El asistente de abajo genera config.toml y, cuando procede, .env.
Si ya existen, **no los sobrescribas**: conserva tus datos, configuración
y secretos, aplica los cambios del ejemplo manualmente y pasa a C, D o E según necesites.
No copies configuraciones de otra empresa. Comprueba los hosts, filtros y
límites antes de confirmar cualquier adquisición.

## B. Adquisición + HTML

Instala solo adquisición (sin servidor ni IA):

~~~powershell
& $py -m pip install . -r requirements-gsc.txt
~~~

Para una web nueva, sustituye example, la URL y la propiedad por las tuyas:

~~~powershell
& $py scripts/setup_workspace.py --mode offline --site-id example --url https://example.com/ --property sc-domain:example.com
& $py -m marketing_web_analytics check-config
& $py -m marketing_web_analytics init
~~~

Si ya tienes data/example/graph.json y analytics.sqlite, puedes omitir URL
y propiedad; se recuperan del grafo con alcance explícito y de una única
propiedad de SQLite. Si solo quieres rastrear, omite --property en una
web nueva. No se modifican los archivos existentes.

Una vez confirmada la autorización para la web y la propiedad:

~~~powershell
& $py -m marketing_web_analytics acquire-all --site example --confirm-authorized
~~~

Crawl genera/actualiza data/example/graph.json y Collect añade los días
pendientes a analytics.sqlite. Si utilizas OAuth Desktop, autoriza en el
navegador de este ordenador; una cuenta de servicio no requiere navegador. Abre dist/viewer.html y carga ambos archivos.
Para solo una de las operaciones usa los comandos de E.

## C. Servidor local

Instala las dependencias completas (si ya las tienes, este comando actualiza
la instalación sin reemplazar los datos):

~~~powershell
& $py -m pip install ".[server,ai,intelligence]" -r requirements-gsc.txt
~~~

Si no tienes config.toml, elige una de estas opciones:

~~~powershell
# Datos ya existentes en data/example/ con alcance y propiedad válidos:
& $py scripts/setup_workspace.py --mode local --site-id example

# O web nueva (requiere adquisición autorizada antes de servir):
& $py scripts/setup_workspace.py --mode local --site-id example --url https://example.com/ --property sc-domain:example.com
~~~

Solo ejecuta una opción. Los perfiles GPT-6 Luna y Qwen 3.5 4B están
configurados por defecto. El asistente crea una contraseña aleatoria en
.env si no existe; descomenta OPENAI_API_KEY y pon tu clave real en ese
archivo privado. No incluyas comillas ni espacios. Si solo quieres IA
local, añade --providers local al comando de configuración; para solo
GPT, --providers cloud; para ninguna IA, --providers none.
Los perfiles no seleccionados no se escriben y el presupuesto cloud es
cero si no hay perfil cloud.

Con llama.cpp externo, inicia tu llama-server en 127.0.0.1:8080 y confirma
su alias mediante /v1/models. Si el alias o puerto difieren, ajusta
[ai.llama_cpp]. En Windows con NVIDIA y WSL2 puedes elegir el modo
administrado: añade --managed-wsl al comando de configuración y ejecuta
una vez `.\scripts\install_llama_wsl.ps1`. No lo uses junto con otro
llama-server en ese puerto. [IA y modelos](configuracion-ia.md) ·
[Instalación WSL/CUDA](instalacion-llama-wsl.md).

~~~powershell
& $py -m marketing_web_analytics check-config
& $py -m marketing_web_analytics init
# Solo si todavía no tienes los datos y estás autorizado:
# & $py -m marketing_web_analytics acquire-all --site example --confirm-authorized
& $py -m marketing_web_analytics serve --check-config
& $py -m marketing_web_analytics serve
~~~

Abre http://127.0.0.1:8000. Usuario operator y contraseña de .env.
Mantén el terminal abierto. El panel tiene Collect/Crawl, selección
Cloud/Local, inteligencia y diagnóstico. El cambio de proveedor no
implica inferencia. Los datos no se envían a Cloud sin consentimiento
explícito por operación. El presupuesto mensual de aplicación es 5 USD
(estándar, no garantía de factura); verifica la facturación de API y
la autorización de transferencia.

## D. Sites (prueba privada)

Para una instalación nueva usa los mismos pasos de C, cambiando
`--mode local` por `--mode sites` al ejecutar el asistente. Crea el mismo
workspace y un token aleatorio independiente en .env; si el Site ya tiene
token, conserva el que funciona. Si ya tienes config.toml, no vuelvas a
generarlo: añade `[acquisition]` con `enabled = true` si quieres los botones y
añade MWA_SITE_API_TOKEN a .env con el token existente o uno aleatorio
generado mediante Python secrets.token_urlsafe(32). Nunca lo compartas
en el chat. La aplicación local no necesita ese token.

Para pruebas de conectividad usa exclusivamente datos sintéticos.
Si todavía no tienes una configuración sintética, usa la demo y el
ejemplo especializado de servidor de solo lectura (no es el workspace):

~~~powershell
& $py -m marketing_web_analytics demo --output data/demo
if (-not (Test-Path server.toml)) { Copy-Item examples/legacy/config.server.example.toml server.toml }
~~~

En server.toml conserva solo el catálogo demo. En una terminal separada
establece MWA_OPERATOR_PASSWORD desde tu gestor de secretos o entrada
privada y ejecuta:

~~~powershell
$env:MWA_OPERATOR_PASSWORD = [System.Net.NetworkCredential]::new("", (Read-Host "Contraseña de operador" -AsSecureString)).Password
& $py -m marketing_web_analytics.server.app --config server.toml --check-config
& $py -m marketing_web_analytics.server.app --config server.toml
~~~

Usa el mismo password de .env. No ejecutes simultáneamente el servidor
del workspace y el de prueba en el mismo puerto.

En otra terminal, desde la raíz, con .env privado válido:

~~~powershell
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $py -m marketing_web_analytics.server.sites_gateway --env-file .env
~~~

En una tercera terminal, con cloudflared instalado:

~~~powershell
cloudflared tunnel --url http://127.0.0.1:8001
~~~

En el Site existente configura MWA_BACKEND_URL con la URL HTTPS del túnel
y MWA_SITE_API_TOKEN con el token independiente de .env. Mantén el Site
privado. Si hay que actualizarlo, usa [SITES_PROMPT.md](SITES_PROMPT.md).
No se recrea la interfaz: el Site sirve los assets y API del servidor.
Al cambiar el túnel solo cambia MWA_BACKEND_URL. Después de verificar
identidad, autorización y CSRF en la prueba, --allow-actions habilita
chat/análisis y --allow-acquisition añade adquisición si el workspace
está configurado. No habilites estas acciones sin esas comprobaciones. Collect remoto requiere una cuenta de servicio en el host; consulta [Google](search-console.md#service-account-for-unattended-collection). Para un entorno ya validado, el comando de gateway con ambas opciones es:

~~~powershell
& $py -m marketing_web_analytics.server.sites_gateway --env-file .env --allow-actions --allow-acquisition
~~~

[Contrato completo y pruebas](SITES.md).

Quick Tunnels son temporales y no constituyen producción corporativa.
Para datos reales se necesita transporte estable autorizado, revisión de
privacidad, permisos de operadores y aceptación operativa. No compartas
el puerto original 8000 ni llama.cpp.

## E. Uso diario

No vuelvas a copiar config.toml ni .env. Desde la raíz:

~~~powershell
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $py -m marketing_web_analytics plan --all
~~~

Ejecuta solo lo que necesites (sustituye example por el ID configurado):

~~~powershell
# Actualizar histórico de Google:
& $py -m marketing_web_analytics collect --site example --confirm-authorized
# Actualizar estructura web:
& $py -m marketing_web_analytics crawl --site example --confirm-authorized
# Ambas operaciones para todos los sitios:
& $py -m marketing_web_analytics acquire-all --confirm-authorized
# Abrir el servidor local:
& $py -m marketing_web_analytics serve
~~~

El modo predeterminado es incremental. No borra el histórico. El crawler
conserva snapshots anteriores; un rastreo parcial no sustituye un grafo
completo anterior con el mismo alcance. Para abrir solo el HTML, no ejecutes
serve. Si está abierto el panel, puedes usar los botones y pulsar Recargar
al terminar. Reinicia el servidor si incorporas una base por primera vez
o cambias el catálogo. [Operación avanzada y recuperación](workspace.md).

## Si algo falla

| Problema | Qué revisar |
| --- | --- |
| No aparece un sitio | ID y directorio; graph.json debe existir y su alcance coincidir |
| No hay histórico | SQLite, propiedad exacta y fechas |
| No aparece Collect | [acquisition], propiedad, dependencias Google y JSON válido; Sites exige cuenta de servicio |
| No funciona Local | alias /v1/models, puerto, GGUF, contexto y logs de llama.cpp |
| No funciona Cloud | clave, modelo habilitado, consentimiento, presupuesto y tarifas |
| No conecta Sites | gateway, token, URL activa, ruta y autorización del Site |

No sustituyas secretos ni fuerces permisos para resolver un error.
Consulta [el índice de guías](README.md) para Docker, administración,
contratos técnicos y pruebas. Los comandos de puesta en marcha no han
sido ejecutados sobre tus datos reales.
