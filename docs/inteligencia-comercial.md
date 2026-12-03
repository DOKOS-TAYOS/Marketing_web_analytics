# Inteligencia comercial: análisis determinista inicial

El análisis inicial funciona sin llamar a GPT ni llama.cpp. Trabaja sobre
las filas visibles de Search Console de un dataset autorizado. Los datos
originales se abren en solo lectura.

## Configuración y ejecución

Copia config.taxonomy.example.toml a un archivo privado
config.taxonomy.toml. Ajusta categorías, dimensiones y alias a la oferta
real. El ejemplo no es una taxonomía comercial validada. Cambia la versión
al modificarla; también se calcula un hash del contenido normalizado.

Desde el checkout con un servidor configurado:

    python -m marketing_web_analytics.intelligence.cli --config server.toml --taxonomy config.taxonomy.toml --site demo --start 2026-11-02 --end 2026-11-02 --output data/analysis.json

Para agrupaciones léxicas, instala el extra opcional:

    python -m pip install ".[intelligence]"

Añade --clusters al comando. No sobrescribe resultados anteriores.
El comando no necesita un proveedor de IA habilitado.

## Interpretación

Se lee el intervalo y el inmediatamente anterior de igual duración en una
misma transacción. Máximo 250 días por intervalo, 500.000 observaciones entre
ambos y 50.000 términos distintos por periodo. Si se alcanza un límite se
rechaza la operación, sin ocultar filas descartadas.

- Las categorías se asignan por coincidencia de palabras o frases completas
  normalizadas, no por comprensión semántica. Son multietiqueta y sus totales
  se solapan. Los términos originales nunca se fusionan en las métricas.
- El crecimiento relativo se calcula únicamente con ambos intervalos
  recogidos sin límites de filas y con el término visible en ambos.
- Se señala crecimiento o descenso a partir del 25 % con al menos 100
  impresiones en ambos intervalos.
- Newly_visible indica que un término visible con al menos 100 impresiones
  no estaba entre las filas visibles previas; no demuestra nueva demanda.
- Review_ctr indica al menos 100 impresiones, CTR menor o igual al 2 % y
  posición media entre 4 y 20, con cobertura visible suficiente.
- La agrupación opcional usa TF-IDF de n-gramas de caracteres (2 a 5) y
  K-means con semilla fija. Selecciona hasta 2.000 términos normalizados
  por orden de impresiones actuales, conservando el recuento de términos
  originales. La agrupación es léxica, no semántica; no interpreta sectores
  ni calcula demanda de mercado. Los ejemplos son parciales.

Los umbrales son iniciales y requieren validación con datos reales. El
crecimiento de impresiones puede deberse a cambios de posicionamiento.
Los días faltantes y las consultas no visibles no equivalen a cero.
La cobertura agotada de filas visibles no implica cobertura total de Google.

## Estado

La interfaz de inteligencia comercial, la clasificación mediante modelos,
las etiquetas manuales y los trabajos persistentes se incorporarán en
incrementos siguientes. Este primer informe es reproducible con datos
sintéticos y no incurre en gasto de API.
