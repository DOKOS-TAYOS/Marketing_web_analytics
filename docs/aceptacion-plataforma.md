# Puertas de aceptación de la plataforma web

La plataforma web se desarrolla en el [PR #36](https://github.com/DOKOS-TAYOS/Marketing_web_analytics/pull/36).
El alcance de su integración es una versión preliminar interna con
validación funcional sintética, no una aceptación operativa en producción.
Este documento registra las pruebas y las puertas de aceptación restantes.

| Área | Comprobación | Evidencia requerida |
| --- | --- | --- |
| Regresión original | CLI, crawler, OAuth sintético, CrawlSEO SQL y visor offline | CI completa y coincidencia del HTML regenerado |
| API y seguridad | Autenticación, host, origen, límites, propiedad y filtros exactos | Contratos unitarios y pruebas de HTTP |
| Navegador | Catálogo, filtros, gráficos, chatbot y trabajo comercial | Chromium sintético |
| Instalación | Wheel instalado fuera del checkout y contenedor aislado | CI Linux/Windows y container smoke |
| Cálculos | CTR y posición ponderada, cobertura, periodos iguales, etiquetas y prioridades | Casos sintéticos y contraste con un dataset autorizado |
| Proveedores | Esquemas, negativas, presupuesto, caché y errores | Transporte simulado; suite real por cada perfil |
| Operación | Cancelación, reinicio, copias, actualización y recuperación | Pruebas sintéticas y ensayo en destino |
| Rendimiento | Volumen histórico real, concurrencia, memoria y latencia | Mediciones de la instalación objetivo |
| Distribución | Licencia, dependencias, vulnerabilidades, imágenes y secretos | Aprobación del propietario y revisión de seguridad |

## Riesgos residuales conocidos

- El servicio es monoproceso y de operador único. No es un servicio público
  multiusuario; el acceso remoto soportado es el túnel SSH.
- El presupuesto es una estimación con reservas conservadoras, no un límite
  garantizado por OpenAI. Los fallos de transporte pueden generar gasto.
- El filtro de identificadores no anonimiza todos los términos. La transferencia
  necesita autorización explícita y una evaluación de privacidad.
- Las fuentes y carpetas privadas son administradas; no se aceptan ficheros
  de usuarios anónimos ni se garantiza resistencia a modificaciones locales
  maliciosas del catálogo o las bases.
- La búsqueda documental es literal, no RAG generativo. El extractor aproxima
  texto HTML y no interpreta JS/CSS. El buscador SQLite usa lower(), cuya
  insensibilidad a mayúsculas es limitada para caracteres no ASCII.
- Los límites del visor, el chatbot y los informes no son iguales: 500,
  366 y 250 días respectivamente (comparación de chat: 183). No se recorta
  automáticamente un intervalo para obtener una respuesta.
- Las señales comerciales no estiman demanda total, ventas ni causalidad.
  Las ponderaciones iniciales y etiquetas requieren calibración.
- Los embeddings son opcionales y se han pospuesto hasta evaluar calidad
  y coste; la clasificación semántica y TF-IDF ya funcionan por separado.
- Las versiones fijadas del contenedor no son un lock criptográfico de toda
  la cadena de suministro. Se necesita revisión de vulnerabilidades y de
  licencias antes de liberar o distribuir.

## Cierre

No fusionar una revisión con CI fallida o sin comprobar su SHA exacto.
La integración del código preliminar en la rama principal y la autorización
para un despliegue operativo son decisiones separadas. La prueba real de Search Console, el modelo local y OpenAI,
la caracterización de recursos y la recuperación en destino requieren
acceso y autorización del operador. No efectuar llamadas pagadas por
defecto. Registrar por separado lo que se comprueba en CI y lo que se
comprueba en infraestructura real.


## Validación en la infraestructura de destino

Ejecutar sobre el SHA exacto aprobado en CI y conservar un informe de
resultados con ese SHA, sistema operativo, versión de Python, Docker,
modelo y revisión. No usar credenciales reales en el informe. Separar
cada comprobación en aprobada, fallida o no ejecutada, con motivo.

1. Preparar un entorno virtual limpio e instalar los extras server, ai e
   intelligence. Ejecutar pip check y las pruebas originales y opcionales.
   Usar los pasos de .github/workflows/tests.yml como referencia.
2. Generar un dataset demo nuevo. Validar la configuración sin red y
   ejecutar el modo servidor nativo y el contenedor. Comprobar el acceso
   autenticado, la selección de web, los filtros, el chatbot con respuesta
   simulada, las tablas, las exportaciones y los trabajos comerciales.
3. Ejecutar la suite de evaluación con el llama.cpp disponible y, solo si
   el operador autoriza gasto, con el perfil OpenAI. Registrar respuestas
   válidas, fallos, latencia, tokens y coste; sin sustituir el modelo por
   otro ni relanzar automáticamente. Ver evaluacion-ia.md.
4. Si existen fuentes corporativas autorizadas, registrar copias de
   solo lectura de un grafo y SQLite. Contrastar las cifras del servidor
   y del visor offline para fechas y filtros idénticos. Comprobar
   intervalos incompletos, varios datasets, una clasificación incremental
   y una revisión manual. No enviar términos corporativos a un modelo
   remoto sin autorización separada.
5. Medir tiempos y memoria para intervalos típicos y máximos admitidos,
   con una única instancia. Verificar cancelación entre lotes, reinicio
   controlado y backup/restauración en un estado sintético aislado.
6. Revisar vulnerabilidades conocidas de dependencias e imagen con las
   herramientas disponibles, registrar base de datos y fecha del escáner
   y separar hallazgos confirmados de falsos positivos. No modificar
   versiones automáticamente sin pruebas. Confirmar licencia con el
   propietario y mantener el despliegue privado.

Las comprobaciones de red y modelos reales no son prerrequisito para
usar el visor offline. Para aprobar la plataforma con IA, cada perfil
que vaya a habilitarse necesita aceptación propia. Una prueba omitida
no se convierte en aprobada. No declarar aceptado el despliegue por el mero hecho de completar
una suite sintética.


## Evidencia de validación sintética (2026-12-03)

El operador aportó el informe de Codex de la revisión inicial
`42316eeb5c23b867e22e5fe615feff3aaf81a74a` y la revisión corregida
`47127ce6f00f80b2ebd336b8fe6dd44680f1e3cf`. La CI de ambas revisiones
se contrastó remotamente: los cuatro trabajos finalizaron correctamente
([Tests final](https://github.com/DOKOS-TAYOS/Marketing_web_analytics/actions/runs/47217487109),
[Container smoke final](https://github.com/DOKOS-TAYOS/Marketing_web_analytics/actions/runs/47217486940)).
Los resultados locales y del escáner que siguen son los comunicados por
el operador; sus ficheros privados originales no se han vuelto a ejecutar
ni inspeccionar desde GitHub.

Entorno local informado: Windows, Python 3.12.10, Edge Chromium 158,
WSL Ubuntu 26.04, Docker Engine 29.6.2. CI: Ubuntu Python 3.11/3.13,
Windows Python 3.13 y contenedor Linux.

| Comprobación local | Resultado comunicado |
| --- | --- |
| Originales y opcionales | 180 aprobadas, incluidas 6 Chromium |
| CrawlSEO | SQL sintético en PostgreSQL 16 aislado aprobado |
| Instalación | Wheel fuera del checkout y pip check aprobados |
| Offline | HTML idéntico byte a byte; SQLite y exportaciones Excel, Word, PDF y JSON |
| Web | Dos webs sintéticas, filtros, chat simulado, informes, etiquetas manuales y JSON |
| Operación | Presupuesto, cancelación, restauración de historial/etiquetas y trabajo interrumpido |
| Evaluación IA | 8/8 planes correctos y micro-F1 1,00 en seis términos, con proveedor simulado |
| Docker | Smoke local y CI aprobados |
| Ruff | Lint de archivos Python modificados aprobado; lint global 122 avisos (125 iniciales), no aprobado |

Paridad de servidor y visor offline para dos días sintéticos: 29 clics,
570 impresiones, CTR 5,0877 % y posición ponderada 5,6667. No son datos
corporativos. No se efectuaron llamadas reales a modelos.

### Rendimiento informado

Una instancia local con 150.000 observaciones sintéticas. Mediana de nueve
peticiones después de calentamiento; memoria máxima observada del proceso.

| Intervalo | Agregación (ms) | Registros (ms) | Pico de memoria (MiB) |
| --- | ---: | ---: | ---: |
| 7 días | 2,1 | 8,7 | 50,8 |
| 30 días | 5,8 | 39,1 | 56,2 |
| 90 días | 14,7 | 109,8 | 62,1 |
| 366 días | 60,9 | 406,5 | 101,8 |
| 500 días | No admitido | 572,5 | 118,3 |

Informe comercial HTTP de dos periodos de 250 días: mediana 795,2 ms,
pico 115,1 MiB. No constituye una prueba de concurrencia, capacidad
garantizada ni un benchmark reproducido en la infraestructura objetivo.

### Seguridad y correcciones

El commit de Codex fija LF para scripts Bash, añade detección común de
Chrome/Edge y migra la imagen fijada a Debian 13 con SQLite parcheado y
libzstd1=1.5.7+dfsg-1+deb13u1. Elimina pip y los bundles de ensurepip de
la imagen de ejecución. Referencias:
[SQLite CVE-2025-7458](https://security-tracker.debian.org/tracker/CVE-2025-7458)
y [libzstd CVE-2026-124851](https://security-tracker.debian.org/tracker/CVE-2026-124851).
La CI de la revisión corregida pasó.

Trivy final, según el informe: 0 avisos críticos, 53 avisos altos
correspondientes a 13 CVE de Debian sin versión corregida indicada.
pip-audit y npm audit no reportaron avisos en las dependencias comprobadas.
No hay un resultado consultable de GitHub Code Scanning. Estos resultados
no acreditan ausencia de vulnerabilidades: falta la lista individual de
CVE y su aplicabilidad, la fecha/base del escáner y la revisión de la imagen
exacta que se ejecute en destino. No se descarta un riesgo solo porque no
haya versión corregida. Conservar los informes originales en privado y
resolver o aceptar formalmente cada riesgo material antes de producción.
No se modificaron las alertas ni se redujeron las protecciones.

### Pendientes de aceptación

El alcance que se puede validar con fixtures y proveedores simulados es
independiente de la puesta en marcha con datos y servicios reales.
La autorización del propietario para integrar el código no autoriza
llamadas pagadas, uso de credenciales, tratamiento de datos reales,
distribución ni una exposición pública del servidor. Los controles de
destino de este documento siguen abiertos. El lint global no se
reformatea en bloque dentro de este PR para preservar el código existente.
