# Instalación y despliegue de la plataforma web

Estado: desarrollo interno, pendiente de aceptación final. El visor HTML
autónomo y los comandos de adquisición existentes continúan funcionando
sin servidor, Docker ni IA. Esta guía describe el modo web opcional.

## 1. Elegir instalación

- **Escritorio:** Python 3.11 o posterior, entorno virtual, acceso local
  mediante navegador. Adecuado si llama.cpp se ejecuta en el mismo equipo.
- **Servidor:** Docker Compose o Python nativo, acceso restringido por
  túnel SSH desde equipos autorizados. No publicar el puerto a Internet.
- **Solo visor offline:** utiliza dist/viewer.html y los ficheros locales.
  Consulta [el manual existente](portable-viewer.md).

El modelo generativo es independiente de la aplicación. Puedes utilizar
solo OpenAI o solo llama.cpp. El modelo y sus recursos de CPU/GPU no están
incluidos en la imagen. Consulta [configuración de IA](configuracion-ia.md).

Consulta primero la [lista de preparación y credenciales](puesta-en-marcha.md).
Para una prueba remota opcional con ChatGPT Sites y datos sintéticos, consulta
[el gateway separado](SITES.md). Nunca expongas directamente el servidor original.

## 2. Instalación nativa

Obtén la revisión aprobada del repositorio (consulta main y el SHA indicado
por el responsable de integración). No utilices una rama de desarrollo
arbitraria ni supongas que la integración autoriza un despliegue real. En Linux:

~~~sh
python3 -m venv .venv
.venv/bin/python -m pip install ".[server,ai,intelligence]"
.venv/bin/python -m pip check
.venv/bin/python -m marketing_web_analytics demo --output data/demo
mkdir -p data/ai-state data/analysis-state
cp config.server.example.toml server.toml
chmod 700 data/ai-state data/analysis-state
~~~

En Windows, desde PowerShell:

~~~powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install ".[server,ai,intelligence]"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m marketing_web_analytics demo --output data/demo
New-Item -ItemType Directory -Force data/ai-state, data/analysis-state
Copy-Item config.server.example.toml server.toml
~~~

Restringe las carpetas mediante ACL al operador en Windows. Los extras ai e
intelligence son opcionales: sin ellos no se ofrece inferencia ni agrupación
léxica respectivamente. No es necesario activar la configuración [ai].
Descomenta [intelligence] para habilitar informes deterministas.

Define MWA_OPERATOR_PASSWORD en el entorno de ejecución con una contraseña
aleatoria de al menos 24 caracteres ASCII imprimibles. Puedes generar una
con Python mediante secrets.token_urlsafe(32). No la guardes en el historial
del terminal ni en Git; utiliza un gestor de secretos o entrada segura.
Configura las claves de IA solo si activas el perfil correspondiente.

Valida primero (en Linux):

~~~sh
.venv/bin/python -m marketing_web_analytics.server.app --config server.toml --check-config
.venv/bin/python -m marketing_web_analytics.server.app --config server.toml
~~~

En Windows, sustituye .venv/bin/python por .\.venv\Scripts\python.exe.
Los lanzadores bash scripts/serve.sh y scripts/serve.ps1 utilizan el mismo
entorno virtual y aceptan los mismos argumentos. El comando instalado
marketing-web-analytics-serve también está disponible.

Abre http://127.0.0.1:8000, autentícate como operator y elige Demo.
El primer chequeo valida recursos y estructura, no llama a modelos ni
comprueba credenciales remotas. La carpeta de datos sintéticos es nueva;
el comando demo no sobrescribe otra existente.

## 3. Docker Compose

Requisitos: Docker Engine o Docker Desktop, Docker Compose v2 y una
máquina con memoria suficiente. El ejemplo reserva límites de 2 CPU y
2 GiB para la aplicación, ajustables según volumen y mediciones. No son
requisitos de llama.cpp. Para una primera prueba utiliza solo datos demo.

Desde Linux en la raíz del checkout (crea los datos demo mediante el
entorno virtual anterior si no existen):

~~~sh
mkdir -p deployment/config state/ai state/analysis
cp deployment/server.container.example.toml deployment/config/server.toml
cp config.taxonomy.example.toml deployment/config/taxonomy.toml
cp deployment/env.example .env
chmod 600 .env
chmod 700 state state/ai state/analysis
~~~

Edita .env con MWA_UID y MWA_GID no privilegiados del usuario propietario de las carpetas
(id -u e id -g en Linux; no uses UID/GID 0), un puerto libre y una contraseña aleatoria real.
No utilices el marcador del ejemplo. En Docker Desktop, asegúrate de que
los directorios montados son accesibles al UID/GID del contenedor.
El archivo .env se transmite al entorno del proceso; un administrador con
acceso al daemon Docker puede inspeccionarlo. No publiques docker inspect,
docker compose config ni los secretos que contienen.

~~~sh
docker compose build
docker compose run --rm --no-deps analytics --config /config/server.toml --check-config
docker compose up -d
docker compose ps
docker compose logs --tail=50 analytics
~~~

Abre http://127.0.0.1:8000 (o el puerto configurado). La aplicación
se ejecuta como usuario sin privilegios, con filesystem de solo lectura,
capabilities eliminadas, tmpfs temporal y datos/configuración montados en
solo lectura. Solo /state es persistente y escribible. El contenedor debe
mantener salida a los proveedores seleccionados; restringe su red a nivel
de infraestructura. La imagen usa un digest de base y restricciones de versiones de runtime
obtenidas de una CI satisfactoria (constraints-linux-py313.txt). Esto
reduce variaciones; no constituye un lock con hashes de todos los
artefactos ni fija todas las dependencias de construcción. Evalúa
vulnerabilidades y actualiza las restricciones con pruebas antes de liberar.

Docker no instala ni inicia el runtime de IA. La dirección 127.0.0.1 dentro
del contenedor es la del propio contenedor, no el host. Usa un endpoint
HTTPS autorizado de llama.cpp accesible desde la red del contenedor. No
desactives la validación TLS ni publiques llama-server a Internet.

## 4. Acceso privado desde otro ordenador

Por defecto el puerto de aplicación escucha únicamente en loopback del
host. En un equipo con SSH autorizado al servidor, ejecuta:

~~~sh
ssh -N -L 127.0.0.1:8000:127.0.0.1:8000 usuario@servidor
~~~

Con el túnel abierto, accede a http://127.0.0.1:8000 desde ese equipo.
Si hay conflicto, cambia el primer puerto. SSH cifra el tránsito y no
requiere publicar el backend en la red. Restringe las cuentas SSH,
usa claves y verifica la identidad del servidor. La contraseña del
operador sigue siendo obligatoria.

No cambies el puerto a 0.0.0.0 en el host para compartirlo. Un despliegue
HTTPS con proxy inverso, SSO o múltiples operadores con permisos
diferenciados requiere una configuración y evaluación adicional. No se
ha validado esa topología en esta versión. La aplicación no confía en
cabeceras X-Forwarded-* por defecto. No improvises un proxy con CORS
permisivo ni deshabilites la protección de mismo origen.

## 5. Registrar webs y actualizar datos

Consulta [guía de adquisición](guia-usuario.md) y
[Search Console](search-console.md). La aplicación web no altera
la adquisición: produce primero los grafos y bases SQLite mediante
el crawler nativo, CrawlSEO y el colector nativo de Search Console.
El registro no presupone que los datos pertenezcan a la web:
el administrador debe confirmar que cada propiedad y grafo corresponden
al ámbito autorizado.

En server.toml define una tabla [[datasets]] por web con id único,
label, graph y, cuando corresponda, database y property. Las rutas
son relativas a data_root. Para Docker, coloca archivos dentro de
./data y configura rutas relativas a /data. No se admiten rutas
arbitrarias desde el navegador. Si una web solo tiene estructura,
omite conjuntamente database y property.

No copies una base SQLite mientras se escribe; detén la colección o
utiliza la API de backup SQLite para obtener una copia consistente.
Coloca instantáneas completas y actualiza la configuración. Reinicia
el servicio al añadir datasets o cambiar rutas; Recargar vuelve a
leer las fuentes registradas. Mantén identificadores estables y evita
reutilizar un ID para otra empresa o propiedad. Conserva los históricos
originales, no solo el último informe.

## 6. Operación

Usa [el manual de administración](administracion-servidor.md),
[el manual del chatbot](manual-chatbot.md) y
[el manual comercial](inteligencia-comercial.md). La adquisición de
contenido sigue el procedimiento de [contenido web](contenido-web.md).
La autorización de Search Console sigue siendo un proceso explícito
de escritorio. No se incluye renovación OAuth desatendida, crawler
programado ni acceso a datos corporativos de demostración.
