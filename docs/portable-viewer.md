# Visor portátil reutilizable

El visor nuevo es una aplicación HTML autónoma. Se entrega como un único archivo `viewer.html`. Abre el HTML en Chrome o Edge, pulsa Abrir grafo y elige el JSON de rastreo. Opcionalmente pulsa Abrir SQLite y elige la base `analytics.sqlite` producida por el colector. Selecciona propiedad y fechas. No necesitas instalar nada, iniciar sesión en Google, ni reconstruir el HTML. Sustituye cualquiera de los dos archivos cuando actualices datos; las métricas y el grafo se recalculan localmente.

## Obtener el archivo

El archivo compilado está versionado en [dist/viewer.html](../dist/viewer.html) de main. Abre esa ruta en tu copia local o descarga el archivo desde GitHub con Download raw file. También se incluye al descargar el ZIP del repositorio. El artefacto portable-viewer de GitHub Actions sigue disponible como alternativa, pero no es necesario. Puedes conservarlo y compartirlo con quien tenga autorización para ver los datos. No publiques los datos corporativos. El SQLite contiene las consultas y propiedades almacenadas, no solo el intervalo seleccionado. Comparte únicamente un archivo que contenga información autorizada para el destinatario. No compartas el JSON de credenciales de Google. Cierra el colector antes de copiar la base. No se admiten bases arbitrarias o volcados SQL; se espera SQLite v1 producido por esta aplicación.

El responsable de adquisición puede ejecutar:

    marketing-web-analytics pilot-crawl --config config.toml --confirm-authorized --data-only

Este modo genera únicamente el JSON, sin construir el informe HTML antiguo. La recogida Google sigue funcionando con collect-gsc --resume. Se conserva render-graph y report-bundle como exportación de informes autocontenidos con datos embebidos.

## Interacción

El mapa ocupa la zona central en pantallas anchas. El listado permite búsqueda por URL/título, estado y orden por enlaces entrantes, profundidad, clics o impresiones. Las páginas se seleccionan desde el listado o el mapa. Al pasar el ratón sobre una página se resaltan sus enlaces reales y se muestran título, URL, estado, grados y métricas cuando están disponibles. El inspector tiene resumen, enlaces, Google y señales de revisión. Arrastra el fondo, usa los botones de zoom o Ctrl+rueda; Ajustar vuelve al encuadre inicial. La selección también se puede realizar por teclado.

El mapa utiliza una disposición de fuerzas determinista (repulsión entre nodos, atracción por enlaces reales, inicialización por prefijo de URL y centrado). No es un árbol, no supone similitud semántica y no crea enlaces inferidos. Muestra hasta 220 nodos y 2.500 enlaces internos al subconjunto, con contadores explícitos; el listado permite acceder a todas las páginas admitidas. La selección prioriza su entorno en el subconjunto cuando es necesario recomponerlo. Tamaño de nodos según el selector. El encuadre se ajusta al contenido real del mapa, con etiquetas visibles en grafos pequeños y colocación que evita solapamientos aproximados con otros nodos y etiquetas. Los nodos ajenos a la selección conservan visibilidad; el hover intensifica temporalmente el contraste. La disposición se calcula en el navegador; no se promete coste cero ni idéntica geometría al cambiar filtros. El coste de la disposición es O(iteraciones × (V²+E)) sobre el subconjunto acotado.

## Datos y limitaciones

El lector de SQLite utiliza sql.js 1.17.0 (MIT, licencia incluida en el HTML) y WebAssembly embebido. No usa CDN ni solicitudes de red durante la visualización. Solo abre archivos elegidos explícitamente por el usuario, en memoria, con consultas fijas parametrizadas y query_only/trusted_schema=OFF. La política CSP restringe red, scripts y objetos. El archivo original nunca se modifica. Carga únicamente bases de confianza producidas por la aplicación, no bases desconocidas. El lector funciona en el hilo del navegador con límites de 64 MiB por archivo y 100.000 observaciones para un intervalo de hasta 366 días; reduce las fechas si supera el límite. La validación de estructura en el navegador verifica alcance, referencias y profundidad BFS, pero no sustituye validate-graph para validación completa de identidad SHA-256 y miembros JSON duplicados.

La asociación usa URL exacta. CTR = suma de clics / suma de impresiones; posición ponderada por impresiones. Las filas ausentes no son ceros. Se informa de días recogidos, limitados y URL sin correspondencia. El visor portátil incluye rankings, consultas compartidas, evolución diaria, rutas, auditoría y exportaciones. El informe antiguo sigue disponible para comparación entre dos snapshots y comparación de intervalos de igual duración. La validación real de Google sigue pendiente.

## Construcción (solo mantenimiento)

Desde la raíz del repositorio con Python y Node/npm, una vez:

    npm install --prefix .portable-deps --ignore-scripts --no-save --no-audit --no-fund --package-lock=false sql.js@1.17.0
    python scripts/build_portable.py --sql-js .portable-deps/node_modules/sql.js --output dist/viewer.html

La instalación obtiene el paquete de npm, no ejecuta sus scripts. La versión está fijada; npm verifica la integridad del paquete descargado según sus metadatos de registro. El empaquetador verifica nombre y versión y embebe la licencia, el JS, el binario WASM y los hashes CSP. El HTML se construye al cambiar el programa, no al cambiar los datos. Después de modificar los fuentes de web/, el empaquetador o sql.js, ejecuta la construcción y añade dist/viewer.html al mismo commit o PR que los cambios. CI reconstruye en build/portable/viewer.html, verifica que dist/viewer.html está versionado y compara ambos archivos byte a byte; si falta o difiere, falla. No se realizan commits automáticos a main. El archivo versionado se usa para la prueba de apertura desde file://, JSON y SQLite reales sintéticos, sustitución de ficheros, hover, fechas y tres resoluciones. Las capturas son de datos ficticios. El build no se ejecuta en el equipo de marketing.

## Vistas para analistas

- Páginas: orden por clics, impresiones, CTR, mejor posición, conexiones entrantes/salientes, profundidad y URL. Incluye URL devueltas por Google que no están en el grafo. Los filtros y exportaciones abarcan todas las filas correspondientes, no solo las 50 visibles.
- Consultas: rankings por impresiones, clics, CTR, posición o número de URL con impresiones; búsqueda y filtro de consultas compartidas. Selecciona un término para ver sus páginas y abrir su evolución. Las impresiones sumadas por página no son volumen de búsquedas único. Los clics orgánicos no son visitas totales.
- Evolución: serie diaria de la propiedad, página seleccionada o término seleccionado; cuatro métricas, tabla diaria, huecos para datos ausentes y puntos ámbar para días limitados. La posición usa una escala invertida (mejor arriba). No se imputan ceros. El intervalo aplicado limita el histórico disponible.
- Rutas: introduce URL exactas o utiliza la página seleccionada como extremo. BFS sobre el grafo completo (O(V+E)), distancia en número de enlaces y una ruta mínima. El modo dirigido sigue enlaces; el modo conectividad ignora dirección y marca cada paso inverso. Para rutas de hasta 220 nodos, el botón Mostrar ruta en el mapa permite aislar los enlaces de esa ruta en el explorador, manteniendo las flechas originales. Volver a mapa completo restaura el mapa habitual. La falta de ruta no demuestra que la web real esté desconectada. Las sugerencias contienen las primeras 2.000 URL, pero se puede introducir cualquier URL del JSON.
- Auditoría: HTTP de error enlazado, páginas observadas HTTP 200 no alcanzadas o sin enlaces entrantes distintos, profundidad >=4, metadatos ausentes y CTR bajo (>=100 impresiones, CTR <=2%, posición 4–20, todos los días visibles agotados). Son indicios, no pruebas de indexación o competencia perjudicial. No se realizan nuevas peticiones.
- Informes: resumen JSON con cobertura y métricas agregadas y última ruta calculada, y CSV de cada vista con sus filtros activos, intervalo y procedencia. Los CSV neutralizan textos susceptibles de interpretarse como fórmulas; no se escriben en la base original. Los CSV de consultas e históricos de términos pueden contener información sensible.

La agregación utiliza una sola lectura validada de hasta 100.000 observaciones; los rankings y series se calculan localmente con los mismos datos, incluyendo URL no asociadas. Las vistas no requieren instalar Python, contactar a Google ni reconstruir el HTML cuando cambian los datos.
