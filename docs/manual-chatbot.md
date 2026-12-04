# Manual del chatbot

El chatbot permite conversaciones sobre una web y un intervalo seleccionados. Conserva hasta diez mensajes (cinco preguntas y respuestas) por ámbito en el navegador; cada petición incluye hasta cuatro turnos anteriores y la pregunta actual. No hay recuperación web en directo ni análisis de múltiples webs. Las cifras se calculan siempre con los datos originales; el modelo interpreta operaciones, no inventa cifras ni ejecuta SQL.

## Uso desde el navegador

Arranca el servidor instalado y abre
http://127.0.0.1:8000. Introduce las credenciales del operador, selecciona
una web, aplica las fechas y abre Chatbot. Selecciona un proveedor
configurado, escribe la pregunta y pulsa Consultar. Para GPT debes
autorizar expresamente el envío de cada pregunta y su contexto. No se envían la base de datos, tablas de resultados ni documentos al modelo. El contexto incluye preguntas anteriores y planes de operación validados; los filtros exactos deben figurar en las preguntas conservadas. El límite de 16 KiB del cuerpo puede reducir el número de turnos enviados. Las referencias ambiguas a resultados concretos pueden no resolverse.

Escribe en el cuadro inferior (Enter para enviar, Mayús + Enter para salto de línea), con negrita, cursiva, código y listas Markdown básicas. Las preguntas frecuentes aparecen al iniciar y en un desplegable; plan, avisos y consumo se consultan en chips. El texto se renderiza sin HTML ejecutable.

El historial se restaura por sitio, snapshot, propiedad e intervalo. Se conservan hasta ocho ámbitos y un máximo aproximado de 900 kB, con resultados extensos omitidos de la persistencia. En Opciones puedes desactivar la persistencia, iniciar una conversación nueva o eliminar todos los historiales. Los datos se guardan en localStorage sin cifrado: no uses persistencia en navegadores compartidos. Si el navegador bloquea localStorage, solo se conserva en memoria durante la sesión. No existe almacenamiento de conversaciones en el servidor; la caché opcional de planes y el registro de presupuesto se mantienen independientes.

Si hay datos Google, aplica un intervalo válido antes de consultar. En `dist/viewer.html` se ofrece la misma interfaz con consultas locales por reglas, sin modelo ni conexiones de red.

## Operaciones disponibles

- Rankings de páginas y consultas por impresiones, clics, CTR o posición.
- Totales y series diarias, con filtros exactos de página o consulta.
- Comparación con el intervalo inmediatamente anterior de igual duración
  (hasta 183 días, para leer ambos intervalos en una transacción).
- Resumen estructural del grafo registrado, independiente de las fechas.
- Búsqueda literal en documentos previamente recuperados, con URL, fecha y hash. No envía documentos al modelo.
- Respuesta explícita de operación no disponible.

Ejemplos: "¿Cuáles son las 10 consultas con más clics?", "Muestra la evolución
diaria", "Compara con el periodo inmediatamente anterior". Si quieres filtrar
por una página o término, escríbelo exactamente como aparece en los datos.
No se admiten fechas libres fuera del intervalo seleccionado.

## Petición HTTP

Después de configurar y lanzar el servidor local (ver
[configuración de IA](configuracion-ia.md)), consulta GET /api/v1/ai/providers
con autenticación de operador para conocer los perfiles disponibles.
POST /api/v1/chat requiere autenticación, Content-Type: application/json y
X-MWA-Request: chat. Ejemplo de cuerpo con datos sintéticos:

~~~json
{
  "provider": "openai",
  "site_id": "demo",
  "start": "2026-11-01",
  "end": "2026-11-02",
  "question": "Muestra las consultas con más impresiones",
  "allow_cloud": true
}
~~~

Este ejemplo puede generar gasto real. Para llama.cpp, selecciona llama_cpp
y establece allow_cloud en false. El servidor no admite clientes de
navegador de otros orígenes. Para consultar datos sin gastar tokens utiliza
GET /api/v1/sites/{site_id}/metrics directamente.

El campo opcional `history` admite hasta cuatro objetos `{"question":"…","plan":null}` o un plan completo con el mismo esquema devuelto por la API. Se valida cada pregunta y filtro, se aplica el consentimiento de nube a todo el contexto y no se aceptan resultados anteriores arbitrarios. Los clientes existentes pueden omitirlo.

La respuesta incluye el plan validado, datos, advertencias, proveedor,
modelo, estado de caché, tokens reportados y coste estimado. El campo data
es la fuente de las cifras; la respuesta textual es una plantilla, no una
segunda generación del modelo. Revisa el plan antes de interpretar una
respuesta: el modelo puede entender mal la pregunta aunque el esquema sea
válido. Una consulta no disponible no implica ausencia de datos.

Las métricas agregan filas visibles página-consulta. Los días ausentes no
son ceros; los periodos con días faltantes o limitados no generan diferencias
comparativas. La posición menor representa mejor posición media. Una consulta
con cero filas visibles no demuestra que nadie la haya buscado.

GET /api/v1/ai/usage devuelve el presupuesto y consumo contabilizado de
OpenAI. Un 429 puede indicar presupuesto agotado o una inferencia en curso;
un 502 indica fallo del proveedor o respuesta inválida. No se repiten llamadas
automáticamente. Un 400 indica una petición o plan no admitido. Los errores
del proveedor no se exponen al cliente.

## Validación pendiente

La API se ha comprobado con respuestas simuladas. La precisión lingüística,
latencia, consumo y compatibilidad real de ambos proveedores se evaluarán
con casos representativos y autorización explícita para las llamadas pagadas.
