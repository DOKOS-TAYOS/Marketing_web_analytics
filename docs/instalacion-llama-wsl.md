# Instalación de IA local con NVIDIA en Windows/WSL2

Marketing Web Analytics se ejecuta en Windows. Solo llama.cpp y los pesos
GGUF se ejecutan en WSL2. No se requiere Docker ni una segunda terminal
para servir el modelo. El instalador es explícito y no se ejecuta desde
una petición HTTP ni pide privilegios al arrancar el servicio.

## 1. Requisitos del anfitrión

- Windows con WSL2 habilitado y una distribución Ubuntu 22.04/24.04/26.04
  o Debian 12/13 x86-64 inicializada. Si no está instalada, desde PowerShell
  sigue la [guía de Microsoft](https://learn.microsoft.com/windows/wsl/install)
  (`wsl --install -d Ubuntu`), reinicia si se solicita y crea tu usuario Linux.
- Driver NVIDIA de Windows compatible con la GPU y WSL2. Descárgalo de
  [NVIDIA](https://www.nvidia.com/Download/index.aspx) o utiliza el mecanismo
  corporativo autorizado. El driver se instala solo en Windows, no en Linux.
- Acceso de red autorizado a APT, GitHub y Hugging Face; espacio para
  toolkits, compilación y GGUF (varias decenas de GB pueden ser necesarios).

En PowerShell:

~~~powershell
wsl --update
wsl --list --verbose
wsl --exec nvidia-smi
~~~

Verifica que la distribución utiliza versión 2 y que aparece la RTX.
Si nvidia-smi no está en PATH, prueba
`wsl --exec /usr/lib/wsl/lib/nvidia-smi`. No desactives protecciones del
equipo ni instales drivers Linux para resolver políticas corporativas.

## 2. Instalación única

Desde la raíz del repositorio, en Windows PowerShell:

~~~powershell
.\scripts\install_llama_wsl.ps1
~~~

Opcionalmente selecciona la distribución y arquitectura:

~~~powershell
.\scripts\install_llama_wsl.ps1 -Distribution Ubuntu -Architecture 89
.\scripts\install_llama_wsl.ps1 -Distribution Ubuntu -Architecture 120
~~~

| Familia | Arquitectura | Toolkit |
| --- | --- | --- |
| GeForce RTX 40 (Ada Lovelace) | 8.9 / sm_89 | nvcc con soporte sm_89 |
| GeForce RTX 50 (Blackwell) | 12.0 / sm_120 | CUDA Toolkit 12.8 o posterior |

La opción predeterminada detecta la GPU y puede seleccionar ambas
arquitecturas. Se comprueba el soporte real de nvcc, no solo el nombre
de la GPU ni la versión de CUDA mostrada por nvidia-smi (que indica la
capacidad del driver, no el toolkit instalado).

El script instala mediante APT las dependencias, usa un toolkit compatible
si ya existe y, si falta, busca un paquete oficial de Toolkit compatible
con el driver. Puede agregar el repositorio oficial de NVIDIA para las
distribuciones citadas; usa `-NoNvidiaRepository` si la política del
equipo no lo permite. Solo instala paquetes Toolkit, nunca cuda-drivers
ni drivers Linux; inspecciona el plan de APT. Puede solicitar la
contraseña sudo en WSL. No repara automáticamente una instalación APT
rota ni modifica las políticas de ejecución de PowerShell.

Clona llama.cpp en `~/.local/share/mwa/llama.cpp`, usa una revisión
concreta por defecto, compila el servidor CUDA y verifica la enumeración
de dispositivos. No altera un checkout existente en `~/llama.cpp`,
no instala globalmente el binario ni inicia el servicio. Puede repetirse;
`-Ref` permite cambiar conscientemente la revisión y `-Jobs` el
paralelismo de compilación. Si una revisión distinta requiere nuevos
compiladores, sigue las instrucciones upstream y actualiza la revisión
del perfil de IA para invalidar cachés.

Referencias: [NVIDIA WSL](https://docs.nvidia.com/cuda/wsl-user-guide/index.html),
[compute capability](https://developer.nvidia.com/cuda/gpus),
[CUDA 12.8](https://docs.nvidia.com/cuda/archive/12.8.0/cuda-toolkit-release-notes/index.html)
y [llama.cpp build](https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md).

### Instalación manual o existente

Si ya tienes llama.cpp, no necesitas duplicarlo. Compílalo desde WSL con
CUDA y el toolkit adecuado. Por ejemplo para una RTX 4070:

~~~bash
cd ~/llama.cpp
cmake -B build-cuda -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=89
cmake --build build-cuda --config Release -j 4
./build-cuda/bin/llama-server --list-devices
~~~

Para RTX 50 cambia 89 por 120. En caso de necesitar preparar APT, instala
git, build-essential, cmake, python3, libssl-dev, libcurl4-openssl-dev y
ca-certificates. Si ya usaste nvidia-cuda-toolkit, verifica nvcc --version
y nvcc --list-gpu-code; no des por supuesto que admite Blackwell. Si el
toolkit es incompatible utiliza el instalador anterior o el repositorio
NVIDIA para tu distribución, sin drivers Linux. Si usas un binario propio,
configura su ruta Linux absoluta en executable.

## 3. Configurar el modelo una vez

La plantilla principal ya contiene [ai.llama_cpp]. En una instalación nueva puedes usar --managed-wsl con scripts/setup_workspace.py; si ya tienes config.toml, conserva [ai] y [ai.openai] y activa únicamente el bloque [ai.llama_cpp.launch]. El perfil completo queda así:

~~~toml
[ai.llama_cpp]
model = "qwen3.5-4b"
revision = "qwen3.5-4b-q4km-v1"
base_url = "http://127.0.0.1:8080/v1"
max_output_tokens = 4096
classification_batch_size = 12
classification_max_output_tokens = 2048
timeout_seconds = 120

[ai.llama_cpp.launch]
backend = "wsl"
# distribution = "Ubuntu" # omitir si utilizas la distribución predeterminada
executable = "llama-server"
hf_repo = "ggml-org/Qwen3.5-4B-GGUF:Q4_K_M"
context_size = 16384
gpu_layers = 99
threads = 4
startup_timeout_seconds = 600
idle_timeout_seconds = 300
~~~

Con executable=llama-server se prioriza el binario aislado del instalador;
si no existe se utiliza el instalado en PATH de Linux. Puedes elegir otro
binario con una ruta Linux absoluta. hf_repo descarga el GGUF en el caché
de llama.cpp la primera vez que se necesita; también puedes sustituirlo
por model_path="/ruta/absoluta/modelo.gguf" para un modelo ya descargado
y reproducible. No configures ambas opciones a la vez. No se descarga
el proyector multimodal porque el producto usa texto.

El modelo de ejemplo está en
[Hugging Face](https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF).
Q4_K_M, 16k de contexto y una secuencia son valores iniciales, no garantías
de velocidad, VRAM o calidad. Reduce contexto o capas si no cabe en la
GPU; gpu_layers=0 habilita explícitamente CPU. En modo GPU el servidor
comprueba que hay un dispositivo CUDA antes de servir. No hay fallback
automático a CPU ni cloud. El parámetro de revisión identifica el
modelo/artefacto para la caché: actualízalo al cambiar pesos o backend.
Para una reproducción exacta descarga y verifica el GGUF por separado.

## 4. Uso diario y diagnóstico

Arranca como siempre: marketing-web-analytics serve. El botón Cloud/Local
aparece junto al modo nocturno. Si ambos perfiles están configurados, se
selecciona Cloud al abrir la interfaz; si solo hay uno, se muestra ese
perfil; si no hay ninguno, la IA está apagada. No hay persistencia de la
selección entre recargas. El informe léxico sigue disponible.

Elegir Local no inicia WSL. La primera inferencia local que no se resuelve
por caché inicia un proceso, descarga/carga el modelo si es preciso y
espera a que esté disponible. La espera de arranque está limitada por
startup_timeout_seconds y es independiente del plazo de análisis
avanzado. La interfaz mantiene el indicador de análisis en curso.
Tras 300 segundos sin llamadas activas se detiene el proceso administrado;
la siguiente petición lo vuelve a iniciar. Cerrar el servidor también
solicita su parada. No se termina la distribución WSL completa ni otros
procesos del usuario. La memoria liberada depende del sistema operativo.

El endpoint debe ser HTTP en 127.0.0.1 con un puerto explícito y libre.
El modo administrado usa una clave efímera propia: elimina MWA_LLAMA_API_KEY
del entorno/.env para ese modo. No se conecta a un proceso ajeno si detecta
que el puerto ya está en uso. La comprobación de loopback permite hasta
10 segundos (Windows puede tardar varios segundos en rechazar un puerto
libre); una espera agotada sigue bloqueando el arranque por seguridad.
Las sondas de disponibilidad admiten hasta 5 segundos por operación.
No se expone el servicio en 0.0.0.0. La
selección cloud mantiene consentimiento por operación y límites de coste;
cambiar a cloud nunca autoriza automáticamente enviar datos.

Si falla el arranque, comprueba WSL, la distribución, la ruta del
binario, el puerto, nvcc y la enumeración CUDA. En Windows, nvidia-smi
permite observar la memoria GPU durante la primera consulta local.
El servidor emite trazas de arranque sin incluir credenciales ni prompts,
incluidos puerto ocupado, comprobación de puerto agotada y código de salida
si el proceso termina durante el arranque. Consulta la terminal de serve.
El 502 del chatbot incluye un ID para Diagnóstico; los mensajes del
subproceso no se exponen al navegador. Si el modelo no cabe, reduce el
contexto. Si el primer arranque supera el plazo por descarga lenta,
pre-descarga el modelo en una ruta privada o aumenta startup_timeout_seconds.

El modo gestionado requiere que el proceso Python se ejecute en Windows,
no dentro de un contenedor. Un llama-server externo (incluido Docker)
sigue siendo posible mediante [ai.llama_cpp] sin la tabla launch, con
endpoint y autenticación aprobados. No se monta el socket Docker ni se
inicia un daemon desde la aplicación.

La instalación real, carga de pesos, rendimiento y cierre de procesos
WSL dependen del equipo: los tests automatizados con dobles no sustituyen
esta comprobación en RTX 40/50.
