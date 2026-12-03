# Puertas de aceptación de la plataforma web

La plataforma continúa en la rama feature/ai-web-platform (PR 36).
Este documento registra las comprobaciones necesarias para una
aceptación interna. No equivale a una auditoría independiente.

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

No aprobar ni fusionar una revisión con CI fallida o sin comprobar su SHA
exacto. La prueba real de Search Console, el modelo local y OpenAI,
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
no se convierte en aprobada. No fusionar por el mero hecho de completar
una suite sintética.
