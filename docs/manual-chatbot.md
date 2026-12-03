# Manual del chatbot (API, desarrollo)

El primer incremento admite consultas de un solo turno sobre una web y un
intervalo seleccionados. No dispone todavía de memoria conversacional,
recuperación web en directo ni análisis de múltiples webs.
Los cálculos se realizan siempre con los datos originales; no se solicita
al modelo que invente cifras ni ejecute SQL.

## Uso desde el navegador

Arranca el servidor desde la copia del repositorio y abre
http://127.0.0.1:8000. Introduce las credenciales del operador, selecciona
una web, aplica las fechas y abre Chatbot. Selecciona un proveedor
configurado, escribe la pregunta y pulsa Consultar. Para GPT debes
autorizar expresamente el envío de cada pregunta. No se envía la base
de datos. La conversación visible no constituye memoria del modelo.
Al cambiar la web o intervalo se descartan respuestas del ámbito anterior.
Si hay datos Google, debes aplicar un intervalo válido antes de consultar.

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

Estas instrucciones describen la API en desarrollo. La precisión lingüística,
latencia, consumo y compatibilidad real de ambos proveedores se evaluarán
con casos representativos y autorización explícita para las llamadas pagadas.
