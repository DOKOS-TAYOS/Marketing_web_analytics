# Visor portátil reutilizable

El visor nuevo es una aplicación HTML autónoma. Se entrega como un único archivo `viewer.html`. Abre el HTML en Chrome o Edge, pulsa Abrir grafo y elige el JSON de rastreo. Opcionalmente pulsa Abrir SQLite y elige la base `analytics.sqlite` producida por el colector. Selecciona propiedad y fechas. No necesitas instalar nada, iniciar sesión en Google, ni reconstruir el HTML. Sustituye cualquiera de los dos archivos cuando actualices datos; las métricas y el grafo se recalculan localmente.

## Obtener el archivo

El archivo compilado está versionado en [dist/viewer.html](../dist/viewer.html) de main. Abre esa ruta en tu copia local o descarga el archivo desde GitHub con Download raw file. También se incluye al descargar el ZIP del repositorio. El artefacto portable-viewer de GitHub Actions sigue disponible como alternativa, pero no es necesario. Puedes conservarlo y compartirlo con quien tenga autorización para ver los datos. No publiques los datos corporativos. El SQLite contiene las consultas y propiedades almacenadas, no solo el intervalo seleccionado. Comparte únicamente un archivo que contenga información autorizada para el destinatario. No compartas el JSON de credenciales de Google. Cierra el colector antes de copiar la base. No se admiten bases arbitrarias o volcados SQL; se espera SQLite v1 producido por esta aplicación.

El responsable de adquisición puede ejecutar:

    marketing-web-analytics crawl --config config.production.toml --confirm-authorized

Usa el [perfil ampliado](guia-usuario.md#11-uso-ordinario-interno-rastreo-ampliado) para adquisición ordinaria autorizada. El comando genera únicamente el JSON, sin construir el informe HTML antiguo. Para una prueba pequeña, se conserva `pilot-crawl --data-only`. La recogida Google sigue funcionando con collect-gsc --resume. Se conserva render-graph y report-bundle como exportación de informes autocontenidos con datos embebidos.

## Interacción

El visualizador reúne tres modos: «Mapa de enlaces» representa hipervínculos observados; «Árbol» y «Visual» muestran la jerarquía de segmentos de URL. El listado y el inspector permanecen disponibles al cambiar de modo. El botón junto a «Páginas» contrae o expande el listado para dar más espacio al mapa. La leyenda «Secciones del mapa» se despliega para consultar todas las secciones visibles.

En Rutas se utiliza el mismo visualizador: selecciona el origen y después el destino pulsando páginas en el mapa, el árbol, la vista visual o el listado. Los botones «Elegir origen» y «Elegir destino» permiten sustituir cualquiera de ellos; también se pueden buscar o escribir URL exactas, intercambiarlas o limpiar ambos campos. Al calcular, las rutas de hasta 220 páginas se resaltan en el mapa y sus pasos se pueden desplegar. La búsqueda de ruta utiliza todos los enlaces del grafo, no solo los dibujados. En la tabla de páginas, las acciones para localizar una URL y consultar su evolución están al principio de cada fila.

El mapa ocupa la zona central en pantallas anchas. El listado permite búsqueda por URL/título, estado y orden por enlaces entrantes, profundidad, clics o impresiones. Las páginas se seleccionan desde el listado o el mapa. Al pasar el ratón sobre una página se resaltan sus enlaces reales y se muestran título, URL, estado, grados y métricas cuando están disponibles. El inspector tiene resumen, enlaces, Google y señales de revisión. Arrastra un nodo para recolocarlo y sus enlaces se actualizan mientras lo mueves; también puedes usar Mayús + flechas con el nodo enfocado. Las posiciones manuales se mantienen mientras se usa el mismo JSON (también al cambiar filtros o métricas), no se escriben en los datos y se descartan al reemplazarlo . Arrastra el fondo para desplazar el mapa y usa los botones de zoom o Ctrl+rueda; Ajustar encuadra los nodos sin borrar posiciones. El selector Color distingue secciones por prefijo de URL o estados HTTP; las agrupaciones de color no representan similitud semántica y algunos prefijos pueden compartir color. Los errores y los nodos no observados mantienen su codificación. Los enlaces recíprocos se dibujan como curvas separadas. La selección también se puede realizar por teclado.

El mapa utiliza una disposición de fuerzas determinista (repulsión entre nodos, atracción por enlaces reales, inicialización por prefijo de URL y centrado). No es un árbol, no supone similitud semántica y no crea enlaces inferidos. Muestra hasta 220 nodos y 2.500 enlaces internos al subconjunto, con contadores explícitos; el listado permite acceder a todas las páginas admitidas. La selección prioriza su entorno en el subconjunto cuando es necesario recomponerlo. Tamaño de nodos según el selector. El encuadre se ajusta al contenido real del mapa, con etiquetas visibles en grafos pequeños y colocación que evita solapamientos aproximados con otros nodos y etiquetas. Los nodos ajenos a la selección conservan visibilidad; el hover intensifica temporalmente el contraste. La disposición se calcula en el navegador; no se promete coste cero ni idéntica geometría al cambiar filtros. El coste de la disposición es O(iteraciones × (V²+E)) sobre el subconjunto acotado.

## Datos y limitaciones

El lector de SQLite utiliza sql.js 1.17.0 (MIT, licencia incluida en el HTML) y WebAssembly embebido. No usa CDN ni solicitudes de red durante la visualización. Solo abre archivos elegidos explícitamente por el usuario, en memoria, con consultas fijas parametrizadas y query_only/trusted_schema=OFF. La política CSP restringe red, scripts y objetos. El archivo original nunca se modifica. Carga únicamente bases de confianza producidas por la aplicación, no bases desconocidas. El lector funciona en el hilo del navegador con límites de 512 MiB para el grafo (hasta un millón de nodos y dos millones de aristas), 256 MiB para SQLite. No hay un tope fijo de días ni de observaciones para las consultas del visor; el tiempo y la memoria necesarios dependen del volumen de datos. «Inicio» establece la primera fecha disponible de la propiedad y «Todo» aplica el intervalo completo hasta la última fecha almacenada. Los límites de adquisición por día y la cobertura real de Google no cambian. La validación de estructura en el navegador verifica alcance, referencias y profundidad BFS, pero no sustituye validate-graph para validación completa de identidad SHA-256 y miembros JSON duplicados.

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
- Rutas: introduce URL exactas o utiliza la página seleccionada como extremo. BFS sobre el grafo completo (O(V+E)), distancia en número de enlaces y una ruta mínima. El modo dirigido sigue enlaces; el modo conectividad ignora dirección y marca cada paso inverso. Para rutas de hasta 220 nodos, el botón Mostrar ruta en el mapa permite aislar los enlaces de esa ruta en el explorador, manteniendo las flechas originales. Volver a mapa completo restaura el mapa habitual. La falta de ruta no demuestra que la web real esté desconectada. Las sugerencias consultan todas las URL del JSON por dirección o título, y se muestran hasta 12 coincidencias; selecciona una o confirma con Enter.
- Auditoría: HTTP de error enlazado, páginas observadas HTTP 200 no alcanzadas o sin enlaces entrantes distintos, profundidad >=4, metadatos ausentes y CTR bajo (>=100 impresiones, CTR <=2%, posición 4–20, todos los días visibles agotados). Son indicios, no pruebas de indexación o competencia perjudicial. No se realizan nuevas peticiones.
- Informes: resumen JSON con cobertura y métricas agregadas y última ruta calculada, y CSV de cada vista con sus filtros activos, intervalo y procedencia. Los CSV neutralizan textos susceptibles de interpretarse como fórmulas; no se escriben en la base original. Los CSV de consultas e históricos de términos pueden contener información sensible.

La agregación utiliza una sola lectura validada de todas las observaciones del intervalo seleccionado; los rankings y series se calculan localmente con los mismos datos, incluyendo URL no asociadas. Las vistas no requieren instalar Python, contactar a Google ni reconstruir el HTML cuando cambian los datos.


## Exploración y análisis comparativo

- La rueda desplaza el mapa (Mayús + rueda en horizontal); Ctrl + rueda amplía alrededor del cursor. El deslizador indica porcentaje relativo al encuadre, entre 25% y 800%. Al ampliar o reducir, los centros de los nodos cambian su separación, pero los radios en pantalla, el grosor de los enlaces y las puntas de flecha permanecen constantes. El tamaño relativo según la métrica se conserva; el tamaño base se adapta al encuadre al cambiar el conjunto de nodos. Ajustar restablece el encuadre. En escritorio, arrastra los separadores laterales o enfócalos y usa las flechas para ajustar anchuras.
- Comunidades por ruta: agrupación determinista por host y segmentos de URL, con separación visual de secciones y repulsión local. Los enlaces no determinan los grupos; las aristas preservan los hipervínculos reales. La distribución por fuerzas sigue disponible como alternativa. No se infieren temas semánticos. Se conserva el arrastre manual.
- Ocultar descargas: filtro reversible del explorador por extensión de archivo o ruta download/descarga. Es heurístico, no MIME; no altera el JSON, los cálculos completos, las tablas o las rutas. No elimina datos.
- Pulsa una cabecera de Páginas o Consultas para ordenar, y otra vez para invertir; ausentes al final. Longitud cuenta palabras separadas por espacios en blanco (una consulta vacía vale 0), ordena todas las filas filtradas antes de paginar y se incluye como `query_word_count` numérico en CSV y Excel. Es un indicador de especificidad, no una medida de intención comercial. El detalle de consultas por página también permite ordenar por longitud antes de aplicar su límite de filas. Los botones CSV exportan todas las filas del filtro, con UTF-8 BOM, disponibles para importar en Excel.
- Consultas admite hasta 100 URL exactas seleccionadas, incluidas las que solo aparecen en Google. El número de páginas, métricas, detalle y CSV corresponden a esa selección. Quita una URL desde su chip o vuelve a Todas las páginas. Las sugerencias contienen hasta 3.000 valores, pero se puede pegar cualquier URL exacta admitida.
- En Evolución, Comparar series elegidas permite hasta ocho series de página o consulta exacta, con eje común y colores distintos. Las series de consulta respetan la selección de páginas de Consultas; las de página suman las filas de esa URL. No se suman series potencialmente solapadas. El CSV contiene una fila por serie y día con cobertura.
- Informe PDF / imprimir: genera un informe local de resumen, cobertura, evolución de cuatro métricas, series comparadas si existen, rankings y señales de auditoría. Elige Guardar como PDF en Chrome/Edge. Los rankings de páginas son globales para la propiedad y los de consultas usan el alcance de URL indicado. No hace falta Word, conexión ni instalar paquetes. El JSON y CSV siguen disponibles; el botón Informe Word genera además un DOCX editable.

## Exportación Office y jerarquía

- Excel (.xlsx): las vistas Páginas, Consultas, Evolución y Auditoría exportan las filas filtradas y ordenadas de todo el conjunto, no solo la página visible. La hoja Datos conserva números y textos, y Contexto recoge procedencia, propiedad, fechas y cobertura. Los términos se guardan como texto, nunca como fórmulas. El CSV sigue disponible.
- Word (.docx): el informe usa el mismo contenido que el PDF, con títulos y tablas editables y gráficas PNG de las series reales. Las gráficas son imágenes, no objetos de gráfico editables. Ambos formatos se crean localmente, sin CDN ni librerías adicionales; los paquetes Office tienen límite de 64 MiB.
- Para comparar una URL y una consulta exactas, introduce ambos valores en Evolución y pulsa Añadir serie URL + consulta, o usa Comparar URL + consulta en el detalle del término. Puedes combinar hasta ocho series; cada par es independiente del alcance global de Consultas. Los huecos siguen siendo datos no disponibles.
- Mapa > Árbol: estructura expandible por host y segmentos de ruta. Solo aparecen relaciones padre-hijo de la estructura de URL, nunca enlaces entre ramas. Se cargan hasta 50 hijos por expansión con acceso al resto. Los hipervínculos reales permanecen en Mapa de enlaces; la tabla de jerarquía conserva sus recuentos como información adicional.
- Para intervalos extensos, la base puede contener más días que el visor admite simultáneamente. Si el presupuesto de observaciones o texto se supera, selecciona un intervalo menor. No se descartan filas silenciosamente.

Las tablas interactivas usan anchos fijos por tipo de columna, independientes del filtro, orden y paginación. Los textos largos se ajustan en varias líneas, y se puede desplazar horizontalmente la tabla cuando no cabe en pantalla.

La barra superior de Consultas, Evolución e Informes contiene el filtro de URL con sugerencias por título y dirección, ordenadas por impresiones cuando hay datos. El filtro afecta a consultas, no a las cifras globales de propiedad. En Evolución, Página y sus consultas permite elegir una URL y comparar su total con hasta siete consultas de esa misma URL. El informe añade cobertura explícita y prioridades por frecuencia; no interpreta los indicios como diagnósticos.

## Mapa visual del sitio y ayuda contextual

En Mapa, los modos Árbol y Visual mantienen dos representaciones de la misma estructura por host y segmentos de URL. Visual muestra tarjetas de color sobre fondo oscuro, conectadas exclusivamente con su padre. Al entrar se abre solo el primer nivel del host; pulsa una tarjeta de sección para desplegar o contraer sus hijos. Pulsa una página final para seleccionarla en el inspector. No se muestran hipervínculos cruzados ni se infiere la estructura editorial. Cada rama carga 10 hijos por vez y la vista tiene un máximo de 180 tarjetas; si alcanzas el límite, contrae ramas o navega a una sección desde la tabla. El lienzo admite desplazamiento horizontal y vertical, y los controles ajustan el tamaño de las tarjetas. Al cambiar de vista, nivel, archivo o intervalo se reconstruye el mapa visual. Los colores identifican ramas, no una valoración SEO.

Al pasar el cursor o enfocar una tarjeta con Tab, la barra de detalle muestra ruta, número de URL, observaciones, errores y métricas orgánicas de las URL del grafo con filas visibles. Las métricas se suman por URL exacta dentro de la rama; las URL que solo están en Google no forman parte del árbol. No se confunde ausencia de filas con cero. El detalle también se muestra al pulsar una tarjeta de sección. Los botones de ayuda (?) en cabeceras, mapa y controles permiten consultar explicaciones mediante hover, foco o clic; la información de cobertura y privacidad sigue visible. No hay peticiones de red ni dependencias nuevas.

El explorador permite ocultar descargas y rutas `wp-content` con casillas independientes, sin modificar los datos. El mapa reduce la intensidad de los enlaces en grafos densos. En Jerarquía visual, Ctrl+rueda amplía, la rueda desplaza, el buscador despliega la ruta bajo la raíz actual y el doble clic o Enter abre una página. Páginas permite filtrar por código HTTP y por texto de las consultas visibles en el intervalo aplicado.

La cabecera y los controles del mapa se mantienen en una sola fila con desplazamiento horizontal interno cuando falta ancho. Los iconos muestran su función al pasar el cursor o mediante su etiqueta accesible; el detalle de cobertura del mapa está en el icono de información. En Evolución, pega una URL exacta, selecciona una sugerencia por título/URL o confirma una URL escrita con Enter o Añadir: se activa inmediatamente el desglose. El icono de evolución de una página en Páginas o el inspector abre directamente su desglose individual. El filtro de alcance de Consultas solo se muestra en Evolución para las series de consulta y comparación. Si faltan datos Google o filas de la URL en el intervalo, el visor lo indica. Añade varias páginas (hasta 100) para obtener el total conjunto y las cinco consultas principales agregadas sobre ellas; el orden por impresiones o clics se puede cambiar y se pueden elegir hasta siete consultas. Los chips permiten quitar páginas y consultas. El total no debe sumarse a las series de consultas; los CTR y posiciones se ponderan a partir de las filas visibles, y los días ausentes no se convierten en ceros. En Auditoría, las casillas de descargas y `wp-content` afectan a las filas, los recuentos y las exportaciones CSV/Excel de auditoría, independientemente de Explorar. El informe general conserva los recuentos completos.

Las URL del inspector, las tablas y las hojas del árbol se pueden abrir en una nueva pestaña mediante enlaces HTTP(S) explícitos; el icono de localización conserva la selección interna del mapa. La lista del explorador incluye un acceso externo independiente. Los destinos de redirección observados (301, 302, 303, 307 y 308) se muestran en Páginas y en el inspector a partir de `crawl.acquisitions[].redirects`; los CSV/Excel de páginas incluyen los destinos registrados. No se consultan URL automáticamente ni se deducen redirecciones de la etiqueta canonical. Los snapshots sin ese dato no permiten conocer el destino.

Las tablas llenan el ancho disponible con columnas proporcionales y mínimos de legibilidad; el ancho se reajusta al cambiar el viewport o el zoom, sin depender del contenido de cada fila. En pantallas estrechas se desplazan dentro del panel. Rutas sugiere direcciones y títulos de todo el grafo para ambos extremos. Los iconos de exportación, selección y limpieza tienen etiquetas accesibles y ayuda emergente.

## Refinamiento de interfaz y agrupación por rutas

El mapa inicia con una distribución determinista según la jerarquía de URL del sitio (host y sección, incluyendo prefijos de idioma cuando procede); las páginas de rutas poco frecuentes se agrupan bajo otras. En grafos grandes se reserva parte del subconjunto para el entorno de la página seleccionada y el resto se reparte entre secciones. Las aristas siguen representando hipervínculos observados; los grupos no son comunidades semánticas ni un cálculo de modularidad. El botón Sección/HTTP alterna el color; el icono de distribución permite cambiar a fuerzas y restablecer las posiciones. El inspector muestra una URL subrayada y un acceso explícito en otra pestaña. Los controles de búsqueda tienen prioridad de anchura; los iconos verdes confirman/añaden y los rojos eliminan/cancelan. El modo nocturno se alterna con el icono de sol/luna; se intenta recordar localmente solo la preferencia visual, sin guardar datos del rastreo. En Evolución, la búsqueda de páginas aparece primero, el total de la selección se muestra junto a la leyenda y la ayuda de cobertura se consulta por hover o foco. PDF y Word comparten el informe ampliado: estados HTTP, profundidad, secciones, fuentes de descubrimiento, estado del rastreo, páginas por impresiones, consultas compartidas, evidencias por categoría y última ruta si existe. El resumen JSON sigue sin incluir consultas individuales. La impresión conserva tema claro.

## Chatbot local

La pestaña Chatbot comparte el diseño conversacional del servidor. En el HTML autónomo funciona exclusivamente con reglas locales sobre el grafo y SQLite cargados; no invoca modelos ni conecta a Internet. Incluye rankings, series diarias, gráficas, totales y resumen estructural mediante preguntas frecuentes. En el servidor, «Usar página seleccionada» inserta su URL en la pregunta para revisarla antes de enviar. El análisis avanzado y la autorización de Cloud están seleccionados por defecto y se pueden desmarcar. Las preguntas, planes y respuestas se conservan en el navegador por ámbito (hasta diez mensajes, ocho ámbitos y 900 kB); puedes desactivar o borrar la persistencia desde Opciones. Para interpretación de lenguaje natural mediante modelos locales o OpenAI, instala el servidor según [puesta en marcha](puesta-en-marcha.md) y consulta el [manual](manual-chatbot.md).

## Enlaces externos e histórico de URL

En **Enlaces externos**, pulsa **Cargar CSV de enlaces** y selecciona el CSV
extraído del informe Enlaces de Search Console (Enlaces más recientes o Más
enlaces de ejemplo). Se admiten exportaciones de páginas con enlaces en español
e inglés, separadas por coma, punto y coma o tabulador, con hasta 100.000 filas
y 32 MiB. Se muestran las páginas externas, sus hosts, las fechas que aporte
Google y los destinos explícitos del archivo. Si el CSV se exportó para una
página concreta, indica esa URL en el campo opcional antes de cargarlo. No
apliques ese campo a una exportación general. Si Google no proporciona destino,
se muestra como desconocido; una URL alternativa indicada por Google no prueba
que exista una redirección. Los destinos conocidos se cruzan con el grafo
cargado para consultar su estado y localizarlos en el mapa. No se rastrean las
páginas externas ni se modifican los enlaces o las métricas estructurales.

En **Histórico URL** se ven redirecciones, HTTP 404/410, errores, URL sin
comprobación, canónicas diferentes y hallazgos de la ampliación por collect.
Pulsa **Cargar reconciliación JSON** para abrir el archivo
`reconciliation-…json` del mismo sitio e ID de rastreo que el grafo. Esto
añade todas las candidatas históricas, métricas acumuladas, últimas fechas de
actividad y pertenencia al grafo original o ampliado. En el servidor, el
informe compañero del grafo publicado se lee automáticamente si está
disponible. Los datos importados manualmente se mantienen solo en memoria
del navegador hasta quitar el archivo, cambiar de grafo o recargar.

El selector Estado del mapa incluye Redirecciones, HTTP 404 / 410 y las
URL marcadas con procedencia histórica. Los CSV son muestras históricas de
Google, no comprobaciones de enlaces activos. HTTP 404/410 es una observación
del momento del rastreo; una URL bloqueada, fuera de alcance o no intentada
no se clasifica como eliminada. La canónica declarada se distingue de una
redirección HTTP observada.
