# Adquisición autorizada de contenido web

Esta función prepara el almacenamiento documental para las búsquedas
literales del chatbot; no implementa RAG generativo. No realiza crawling recursivo ni consulta buscadores.
No llama a ningún modelo.

## Requisitos

Usa un dataset registrado, su grafo JSON y el fichero de configuración del
crawler nativo para esa misma semilla HTTPS. Debes estar autorizado a
consultar la web. Configura previamente el directorio privado de estado
de IA. Se exige coincidencia exacta de URL en el grafo y cumplimiento del
alcance explícito de la configuración del crawler. Los grafos procedentes
de CrawlSEO también requieren esta configuración de autorización separada.

## Recuperar una página

Desde la copia del repositorio, después de configurar las variables de
entorno indicadas en la guía de IA:

    python -m marketing_web_analytics.intelligence.acquire --config server.toml --crawl-config config.production.toml --site demo --url https://example.com/products --confirm-authorized

Sustituye los nombres y URL por un caso real autorizado. El ejemplo es
ilustrativo; no se ha ejecutado una petición externa en la validación.

Solo se admite HTML completo HTTP 200. No se siguen redirecciones (incluidas
las de robots.txt). Se mantienen DNS/IP públicos, TLS, robots, límites de
peticiones y bytes, tiempo máximo y espera mínima del crawler. No se añaden
enlaces descubiertos ni se descargan imágenes, scripts o documentos.

El resultado almacena texto aproximado del HTML, URL, fecha, hash SHA-256
del cuerpo, ID del grafo y versión del extractor. Se omiten bloques como
script y style. No se ejecuta JavaScript ni se interpreta CSS; por tanto
no es una reproducción exacta del texto visible del navegador y puede
contener navegación, contenido oculto o información sensible. El máximo
es 100.000 caracteres por documento y 10.000 documentos por base.

La base documents.sqlite es privada, regenerable y no sustituye al grafo
ni a Search Console. El documento más reciente reemplaza la entrada de
esa URL. Los resultados están limitados al identificador de dataset y
grafo; tras actualizar el grafo hay que recuperar de nuevo el contenido
pertinente. No compartas la base sin revisar su contenido.

El chatbot permite buscar literalmente en los documentos almacenados. Escribe la frase exacta que quieres buscar. No se recuperan nuevas páginas automáticamente ni se envían documentos al modelo. El contenido debe
tratarse siempre como datos no confiables, nunca como instrucciones.
