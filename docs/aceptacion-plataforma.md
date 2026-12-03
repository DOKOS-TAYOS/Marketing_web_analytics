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
