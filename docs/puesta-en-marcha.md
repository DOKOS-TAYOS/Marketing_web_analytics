# Puesta en marcha: qué necesitas y en qué orden

Este es el punto de entrada para el operador. La aplicación puede usarse
sin IA, sin Docker y sin acceso a Google cuando ya dispone de datos
recogidos. No es necesario instalar todas las modalidades.

## 1. Preparar recursos privados

| Recurso | Cuándo se necesita |
| --- | --- |
| graph.json por web | Para estructura, enlaces y catálogo |
| SQLite original de Search Console | Para histórico, métricas e inteligencia comercial |
| Configuración TOML de crawler y propiedad exacta | Para renovar datos y asociarlos correctamente |
| MWA_OPERATOR_PASSWORD | Solo modo servidor: elige una contraseña aleatoria propia de 24 a 256 caracteres ASCII imprimibles sin espacios |
| client_secret.json (OAuth de escritorio) y acceso de lectura a la propiedad Google | Solo para adquirir o actualizar Search Console; no para visualizar datos existentes |
| OPENAI_API_KEY | Solo si habilitas OpenAI; verifica el modelo accesible, tarifas, facturación y presupuesto |
| GGUF y llama.cpp | Solo para IA local; WSL2/CUDA administrado desde Windows o endpoint externo autorizado |
| Acceso SSH | Si el servidor está en otra máquina |

No hacen falta claves de GA4, Bing ni cuentas de servicio de Google.
No copies tokens OAuth: el colector usa consentimiento explícito y tokens
en memoria. Guarda client_secret.json fuera del repositorio. Si necesitas
CrawlSEO, utiliza el export estructural autorizado; las credenciales de su
PostgreSQL solo son necesarias en la máquina que realiza ese export.
No se requieren para importar el fichero resultante.

Genera la contraseña de operador localmente:

    python -c "import secrets; print(secrets.token_urlsafe(32))"

No pegues valores reales en el chat ni en los comandos versionados. En
instalación nativa se pasan mediante el entorno del proceso. Docker Compose
lee un .env privado a partir de deployment/env.example. Los presupuestos
de ejemplo son cero y la IA no se activa hasta configurar un perfil.
Mantén el acceso al fichero y al daemon Docker restringidos.

## 2. Elegir modo

- Offline: abre dist/viewer.html y carga graph.json y SQLite.
- Servidor nativo: entorno virtual y navegador local. Consulta
  [instalación](instalacion-servidor.md#2-instalación-nativa).
- Docker: [instalación en contenedores](instalacion-servidor.md#3-docker-compose).
  Usa UID/GID no privilegiados, datos y configuración en solo lectura,
  estado persistente privado y puerto host en loopback.
- Remoto: túnel SSH a ese puerto. No expongas directamente el backend.

## 3. Probar sin datos reales

Genera un directorio demo nuevo:

    python -m marketing_web_analytics demo --output data/demo

Instala el extra server, copia config.server.example.toml a server.toml,
crea data/analysis-state y activa [intelligence] en la copia si quieres
informes sin IA. Configura la contraseña de operador en el entorno.
Los comandos siguientes validan y lanzan el servidor:

    python -m marketing_web_analytics.server.app --config server.toml --check-config
    python -m marketing_web_analytics.server.app --config server.toml

Abre http://127.0.0.1:8000, usuario operator (o el configurado). Selecciona
Demo, aplica el intervalo 2026-11-02 a 2026-11-02 y abre Inteligencia
comercial. Genera un informe sin llamadas IA. Para clustering instala
el extra intelligence. El ejemplo usa datos ficticios; no es necesario
ningún proveedor de IA para estas comprobaciones.

## 4. Registrar las webs reales

Mantén un ID estable por web. Registra una tabla [[datasets]] en el
server.toml privado con id, label, graph y, cuando corresponda, database
y property exacta. Reutiliza una base con varias propiedades solo
indicando explícitamente la propiedad de cada dataset. No renombres ni
recortes los históricos. El servidor no actualiza Search Console por sí
mismo; usa los procedimientos autorizados de la
[guía de adquisición](guia-usuario.md) y [Search Console](search-console.md).
No copies bases en curso de escritura. Reinicia tras cambiar el catálogo.

## 5. Habilitar IA solo después de comprobar el entorno

Sigue [configuración de IA](configuracion-ia.md) y
[evaluación](evaluacion-ia.md). En Windows con RTX 40/50 usa el
[instalador WSL/CUDA](instalacion-llama-wsl.md): `scripts/install_llama_wsl.ps1`.
El botón de cabecera selecciona el proveedor (Cloud por defecto si está
configurado); el modelo local administrado arranca al necesitarse. El informe determinista no invoca modelos;
usa etiquetas almacenadas si las seleccionas. El acceso al modelo remoto
requiere autorización de transferencia y presupuesto. No hay reintentos
ni cambios automáticos de proveedor. Abre Chatbot para consultar datos con el proveedor elegido. El historial de diez mensajes se conserva en el navegador por ámbito; puedes borrarlo o desactivar la persistencia en Opciones. El HTML offline usa consultas locales por reglas, no modelos.

## 6. Antes de declarar operativo el despliegue

Completa las puertas de [aceptación](aceptacion-plataforma.md) y el
[manual de administración](administracion-servidor.md). La validación
sintética no sustituye el ensayo con datos y modelos reales ni la
revisión de vulnerabilidades de la imagen. No publiques una distribución
mientras la licencia siga pendiente.
