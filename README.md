# Marketing Web Analytics

Local-first website structure and organic-search analytics for authorized
websites. Collect Search Console history and crawl websites incrementally,
explore JSON/SQLite in a portable HTML viewer, or use the authenticated
local web app with optional Qwen or OpenAI inference. No Docker or external
database server is required.

## Comandos rápidos

**Windows PowerShell.** Ejecuta cada bloque desde la raíz de
`Marketing_web_analytics`, salvo el de clonado. No hace falta activar el
entorno virtual. Requisitos: Git y Python 3.11+ (3.13 probado en CI).
Si un comando falla, corrige el error antes de continuar.

| Operación | Bloque para copiar |
| --- | --- |
| Primera instalación | [1. Instalar](#1-instalar) |
| Actualizar instalación | [2. Actualizar](#2-actualizar) |
| Configurar una web | [3. Configurar](#3-configurar) |
| Rastreo web | [4. Crawl](#4-crawl) |
| Histórico de Google | [5. Collect](#5-collect) |
| Ambas operaciones | [6. Crawl y Collect](#6-crawl-y-collect) |
| Aplicación local | [7. Servidor local](#7-servidor-local) |
| ChatGPT Sites | [8. Sites](#8-sites) |
| Prueba con Cloudflare | [8.4. Quick Tunnel](#84-terminal-3-cloudflare-quick-tunnel-para-pruebas) · [8.5. Comprobar](#85-terminal-4-comprobar-el-túnel) |
| Solo visualizar | [9. Visor HTML](#9-visor-html) |

Linux/macOS: consulta la [guía de puesta en marcha](docs/puesta-en-marcha.md)
para la preparación del entorno y las diferencias de sintaxis.

---

## 1. Instalar

Instalación completa: crawler, Collect, servidor e IA. Ejecuta una sola vez.

```powershell
git clone https://github.com/DOKOS-TAYOS/Marketing_web_analytics.git
cd Marketing_web_analytics
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install ".[server,ai,intelligence]" -r requirements-gsc.txt
```

Si solo necesitas adquisición y HTML, sin servidor ni IA, utiliza
`pip install . -r requirements-gsc.txt` con el Python del entorno
en lugar del último comando.

---

## 2. Actualizar

Para una instalación existente, desde un checkout limpio en main y con
las adquisiciones y servidores detenidos. Conserva config.toml, .env y data/.

```powershell
git pull --ff-only
.\.venv\Scripts\python.exe -m pip install ".[server,ai,intelligence]" -r requirements-gsc.txt
```

---

## 3. Configurar

Solo una vez. Si ya tienes config.toml, no vuelvas a generar la configuración.
Revisa los archivos existentes y pasa a la operación que necesites.

### 3.1. Web nueva

El bloque solicita el ID, la URL HTTPS y la propiedad de Search Console.
Introduce los valores de tu web autorizada. Deja la propiedad vacía
si solo quieres Crawl. Elige un modo: local (servidor), offline (solo
adquisición) o sites (servidor con token para Sites).

```powershell
$site = Read-Host "ID de la web (ej. miweb)"
$url = Read-Host "URL HTTPS de la web"
$property = Read-Host "Propiedad de Search Console (vacío si no se usa)"
$mode = Read-Host "Modo: local, offline o sites"
$setupArgs = @("--mode", $mode, "--site-id", $site, "--url", $url)
if ($property) { $setupArgs += @("--property", $property) }
.\.venv\Scripts\python.exe scripts/setup_workspace.py @setupArgs
```

### 3.2. Alternativa: reutilizar datos existentes

En vez del bloque anterior, si ya tienes graph.json y analytics.sqlite
en data/ID_DE_LA_WEB/, con alcance explícito y una única propiedad válida:

```powershell
$site = Read-Host "ID del directorio existente en data/"
.\.venv\Scripts\python.exe scripts/setup_workspace.py --mode local --site-id $site
```

### 3.3. Revisar configuración y credenciales

- Para Collect: habilita Search Console API, obtén permiso de lectura y
  coloca el JSON OAuth Desktop en `../mwa-private/client_secret.json`.
  Para Sites o tareas desatendidas usa una cuenta de servicio autorizada.
  [Configuración de Google](docs/search-console.md) · [Guía paso a paso](docs/guia-usuario.md).
- Para servidor: conserva la contraseña MWA_OPERATOR_PASSWORD generada
  en .env. Si ya existía .env, comprueba que contiene la contraseña válida.
- Para IA: GPT-6 Luna y Qwen 3.5 4B son los perfiles predeterminados del
  servidor. Configura OPENAI_API_KEY para Cloud y el runtime de llama.cpp
  para Local, o elige los perfiles mediante `--providers none|local|cloud|both`
  al crear la configuración (offline solo admite none).
  [Configuración de IA](docs/configuracion-ia.md) · [WSL/CUDA](docs/instalacion-llama-wsl.md).

Abre los archivos privados, revisa el alcance, los hosts y límites del crawler,
y añade únicamente las credenciales necesarias. No los subas a Git.

```powershell
notepad config.toml
if (Test-Path .env) { notepad .env }
```

### 3.4. Validar e inicializar

```powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics check-config
.\.venv\Scripts\python.exe -m marketing_web_analytics init
```

No realiza peticiones a la web ni a Google.

---

## 4. Crawl

Rastrea una web ya configurada. Ejecuta solo con autorización para el alcance
configurado. No necesitas Google, IA ni servidor.

```powershell
$site = Read-Host "ID de la web"
.\.venv\Scripts\python.exe -m marketing_web_analytics crawl --site $site --confirm-authorized
```

**Todos los sitios autorizados:**

```powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics crawl --all --confirm-authorized
```

Salida: data/ID_DE_LA_WEB/graph.json y snapshots/logs. Incremental por defecto.

---

## 5. Collect

Recoge el histórico de Search Console de una propiedad ya configurada,
con autorización y credenciales válidas.

**Consultar días pendientes, sin llamadas a Google:**

```powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics plan --all
```

**Recoger histórico de una web:**

```powershell
$site = Read-Host "ID de la web"
.\.venv\Scripts\python.exe -m marketing_web_analytics collect --site $site --confirm-authorized
```

**Todos los sitios autorizados:**

```powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics collect --all --confirm-authorized
```

Salida: data/ID_DE_LA_WEB/analytics.sqlite. OAuth Desktop puede abrir el
navegador. Se reutilizan los checkpoints disponibles.

---

## 6. Crawl y Collect

Alternativa a ejecutar 4 y 5 por separado. Realiza ambas operaciones
secuencialmente (Crawl antes de Collect). Solo con autorización.

**Una web:**

```powershell
$site = Read-Host "ID de la web"
.\.venv\Scripts\python.exe -m marketing_web_analytics acquire-all --site $site --confirm-authorized
```

**Todos los sitios:**

```powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics acquire-all --all --confirm-authorized
```

No ejecutes adquisiciones concurrentes. Para recuperación o rastreo completo,
consulta [workspace](docs/workspace.md).

---

## 7. Servidor local

Necesitas la instalación completa, configuración local/Sites, contraseña
en .env y grafos disponibles para los sitios del catálogo. No es necesario
repetir el Crawl y Collect en cada arranque.

**Comprobar configuración del servidor:**

```powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics serve --check-config
```

**Arrancar servidor:**

```powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics serve
```

Abre [http://127.0.0.1:8000](http://127.0.0.1:8000).
Usuario: operator. Contraseña: MWA_OPERATOR_PASSWORD de .env
(o tus valores configurados). Mantén el terminal abierto; Ctrl+C lo detiene.

---

## 8. Sites

**Quick Tunnel: prueba privada con datos sintéticos exclusivamente.**
No expongas el workspace real, el puerto 8000 ni llama.cpp.

### 8.1. Preparar (una sola vez)

Necesitas la instalación completa, .env con MWA_OPERATOR_PASSWORD y
MWA_SITE_API_TOKEN independiente (el modo sites genera ambos si .env
no existía). Si el token ya existe, consérvalo. Si falta, genera uno y
añádelo al fichero privado sin cambiar la contraseña ni otros secretos.

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
notepad .env
```

No compartas la salida. La instalación de cloudflared se explica en 8.4.

```powershell
if (-not (Test-Path data/demo)) { .\.venv\Scripts\python.exe -m marketing_web_analytics demo --output data/demo }
if (-not (Test-Path server.toml)) { Copy-Item examples/legacy/config.server.example.toml server.toml }
```

Comprueba que data/demo contiene solo datos sintéticos y que server.toml
contiene únicamente el catálogo demo, sin IA activa. Si server.toml ya
existe con otro catálogo, no lo sobrescribas ni lo uses en esta prueba.
Detén cualquier otro servidor en el puerto 8000.

### 8.2. Terminal 1: servidor sintético (8000)

Introduce la misma contraseña que figura en .env.

```powershell
$env:MWA_OPERATOR_PASSWORD = [System.Net.NetworkCredential]::new("", (Read-Host "Contraseña de operador" -AsSecureString)).Password
.\.venv\Scripts\python.exe -m marketing_web_analytics.server.app --config server.toml --check-config
.\.venv\Scripts\python.exe -m marketing_web_analytics.server.app --config server.toml
```

Comprueba el panel en http://127.0.0.1:8000 antes de continuar.

### 8.3. Terminal 2: gateway Sites (8001)

```powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics.server.sites_gateway --env-file .env
```

### 8.4. Terminal 3: Cloudflare Quick Tunnel para pruebas

**Instalar cloudflared (una sola vez, Windows):**

```powershell
winget install --id Cloudflare.cloudflared --exact --source winget
```

Si no tienes WinGet, instala el MSI desde las
[descargas oficiales de Cloudflare](https://developers.cloudflare.com/tunnel/downloads/).
Abre un terminal nuevo para que se actualice PATH y comprueba la instalación:

```powershell
cloudflared --version
```

**Abrir el túnel temporal:**

Con el servidor sintético (terminal 1) y el gateway (terminal 2) ya activos,
ejecuta:

```powershell
cloudflared tunnel --url http://127.0.0.1:8001
```

Cloudflare mostrará una URL HTTPS del tipo
`https://nombre-aleatorio.trycloudflare.com`. Copia esa URL, sin rutas ni
credenciales. No necesitas cuenta, dominio ni `cloudflared tunnel login`.
Mantén el terminal abierto. Cualquier persona que conozca la URL puede
intentar conectarse: el token Bearer del gateway es obligatorio.
No expongas directamente el puerto 8000, ni uses datos reales.

### 8.5. Terminal 4: comprobar el túnel

Con los tres procesos anteriores activos, abre otro PowerShell y copia
este bloque. Introduce la URL HTTPS que acaba de mostrar cloudflared y
el token MWA_SITE_API_TOKEN de tu .env. No introduzcas la contraseña del
operador. El token se solicita sin mostrarlo y no se incluye en la URL.

```powershell
$tunnel = (Read-Host "URL HTTPS del Quick Tunnel").Trim().TrimEnd("/")
if ($tunnel -notmatch '^https://[a-zA-Z0-9-]+\.trycloudflare\.com

Configura las variables privadas en el runtime servidor de Sites:

| Variable | Valor |
| --- | --- |
| MWA_BACKEND_URL | URL HTTPS `*.trycloudflare.com` del terminal 3 |
| MWA_SITE_API_TOKEN | El token independiente de .env |

Si aún no existe el Site, sigue [SITES_PROMPT.md](docs/SITES_PROMPT.md).
No existe un comando local que lo cree o publique automáticamente.
Si cambia el túnel, actualiza MWA_BACKEND_URL. Verifica identidad,
autorización, CSRF y respuestas 401/200 según [SITES.md](docs/SITES.md).
Mantén los tres procesos abiertos mientras utilizas el Site.

### 8.7. Cerrar o reiniciar el túnel

Pulsa Ctrl+C en el terminal 3 para cerrar el acceso externo. Desactiva
el acceso de prueba del Site mientras esté desconectado. Después puedes
detener el gateway y el servidor con Ctrl+C en los terminales 2 y 1.
Si vuelves a iniciar el túnel, Cloudflare asignará otra URL: actualiza
MWA_BACKEND_URL en Sites y repite las comprobaciones del terminal 4.
Conserva el token si sigue siendo privado; rótalo si sospechas exposición.
Los Quick Tunnels no son un despliegue de producción.
[Referencia oficial de Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/).

### 8.8. Gateway con chat y adquisición (solo después de aceptación)

Para un workspace real autorizado y transporte estable ya validados,
arranca el servidor de la sección 7 en lugar del sintético.
Reinicia solo el gateway con este bloque si se han aceptado ambas funciones:

```powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics.server.sites_gateway --env-file .env --allow-actions --allow-acquisition
```

No lo uses en la primera prueba de solo lectura. Collect remoto necesita
cuenta de servicio y [acquisition].enabled = true.
Consulta [el contrato de Sites](docs/SITES.md) antes de habilitar acciones.

---

## 9. Visor HTML

Si ya tienes graph.json y analytics.sqlite, no necesitas Python ni servidor.

```powershell
Start-Process .\dist\viewer.html
```

Abre con Chrome/Edge y carga los archivos. Si estás en GitHub,
descarga el HTML raw: [dist/viewer.html](dist/viewer.html).
[Manual del visor](docs/portable-viewer.md).

## Prueba sin red ni credenciales

Crea una demo sintética nueva (el directorio de salida no debe existir):

```powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics demo --output data/demo
Start-Process .\data\demo\viewer.html
```

## Documentación y mantenimiento

- [Puesta en marcha detallada](docs/puesta-en-marcha.md) y [documentación completa](docs/README.md).
- [Configuración principal](config.workspace.example.toml), [.env.example](.env.example) y [taxonomía](config.taxonomy.example.toml).
- [Adquisición y recuperación](docs/workspace.md), [Docker/SSH](docs/instalacion-servidor.md), [mantenimiento y arquitectura](docs/maintenance.md).

Los comandos se han contrastado estáticamente con los entry points; no se
han ejecutado como parte de esta actualización. CI cubre Windows/Linux,
Python 3.11/3.13 y Chromium offline. La adquisición no usa IA. El presupuesto
de aplicación cloud predeterminado es USD 5/mes, no un límite de factura.
La inferencia facturable requiere consentimiento. La aceptación con datos y
proveedores reales y la seguridad del despliegue requieren validación separada.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## License

Project-authored software is licensed under [MIT](LICENSE). Third-party
dependencies and bundled assets retain their own terms and notices
([THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)). This does not grant rights
to collected content, analytics, models or external services. Commercial
distribution/deployment requires review of exact artifacts and applicable terms.) { throw "URL de Quick Tunnel no válida" }
$token = [System.Net.NetworkCredential]::new("", (Read-Host "Token del Site" -AsSecureString)).Password

function Get-HealthStatus($url, $headers) {
    try {
        $response = Invoke-WebRequest -Uri "$url/health" -Headers $headers -UseBasicParsing -MaximumRedirection 0 -TimeoutSec 30 -ErrorAction Stop
        return [int]$response.StatusCode
    } catch {
        if ($null -eq $_.Exception.Response) { throw }
        return [int]$_.Exception.Response.StatusCode
    }
}

try {
    foreach ($base in @("http://127.0.0.1:8001", $tunnel)) {
        $without = Get-HealthStatus $base @{}
        $wrong = Get-HealthStatus $base @{ Authorization = "Bearer invalid-test-token" }
        $valid = Get-HealthStatus $base @{ Authorization = "Bearer $token" }
        Write-Host "$base : sin token=$without; token incorrecto=$wrong; token válido=$valid"
        if ($without -ne 401 -or $wrong -ne 401 -or $valid -ne 200) {
            throw "Prueba fallida: se esperaba 401 / 401 / 200"
        }
    }
} finally {
    Remove-Variable token -ErrorAction SilentlyContinue
}
```

Resultado esperado tanto en localhost como en HTTPS: **401 / 401 / 200**.
Un 401 al abrir la URL directamente en el navegador es normal: el Site
autenticado debe enviar la cabecera Bearer desde su runtime servidor.
Si falla localhost, revisa el gateway y el backend; si solo falla HTTPS,
revisa la URL vigente, el proceso cloudflared y la conexión. No desactives
la autenticación para resolver un fallo.

### 8.6. Conectar el Site privado

Configura las variables privadas en el runtime servidor de Sites:

| Variable | Valor |
| --- | --- |
| MWA_BACKEND_URL | URL HTTPS `*.trycloudflare.com` del terminal 3 |
| MWA_SITE_API_TOKEN | El token independiente de .env |

Si aún no existe el Site, sigue [SITES_PROMPT.md](docs/SITES_PROMPT.md).
No existe un comando local que lo cree o publique automáticamente.
Si cambia el túnel, actualiza MWA_BACKEND_URL. Verifica identidad,
autorización, CSRF y respuestas 401/200 según [SITES.md](docs/SITES.md).
Mantén los tres terminales abiertos; Ctrl+C para detenerlos.

### 8.6. Gateway con chat y adquisición (solo después de aceptación)

Para un workspace real autorizado y transporte estable ya validados,
arranca el servidor de la sección 7 en lugar del sintético.
Reinicia solo el gateway con este bloque si se han aceptado ambas funciones:

```powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics.server.sites_gateway --env-file .env --allow-actions --allow-acquisition
```

No lo uses en la primera prueba de solo lectura. Collect remoto necesita
cuenta de servicio y [acquisition].enabled = true.
Consulta [el contrato de Sites](docs/SITES.md) antes de habilitar acciones.

---

## 9. Visor HTML

Si ya tienes graph.json y analytics.sqlite, no necesitas Python ni servidor.

```powershell
Start-Process .\dist\viewer.html
```

Abre con Chrome/Edge y carga los archivos. Si estás en GitHub,
descarga el HTML raw: [dist/viewer.html](dist/viewer.html).
[Manual del visor](docs/portable-viewer.md).

## Prueba sin red ni credenciales

Crea una demo sintética nueva (el directorio de salida no debe existir):

```powershell
.\.venv\Scripts\python.exe -m marketing_web_analytics demo --output data/demo
Start-Process .\data\demo\viewer.html
```

## Documentación y mantenimiento

- [Puesta en marcha detallada](docs/puesta-en-marcha.md) y [documentación completa](docs/README.md).
- [Configuración principal](config.workspace.example.toml), [.env.example](.env.example) y [taxonomía](config.taxonomy.example.toml).
- [Adquisición y recuperación](docs/workspace.md), [Docker/SSH](docs/instalacion-servidor.md), [mantenimiento y arquitectura](docs/maintenance.md).

Los comandos se han contrastado estáticamente con los entry points; no se
han ejecutado como parte de esta actualización. CI cubre Windows/Linux,
Python 3.11/3.13 y Chromium offline. La adquisición no usa IA. El presupuesto
de aplicación cloud predeterminado es USD 5/mes, no un límite de factura.
La inferencia facturable requiere consentimiento. La aceptación con datos y
proveedores reales y la seguridad del despliegue requieren validación separada.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## License

Project-authored software is licensed under [MIT](LICENSE). Third-party
dependencies and bundled assets retain their own terms and notices
([THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)). This does not grant rights
to collected content, analytics, models or external services. Commercial
distribution/deployment requires review of exact artifacts and applicable terms.