# Grafo jerárquico de enlaces (visor servido)

La nueva pestaña **Grafo jerárquico** ofrece una representación distinta del mapa
de páginas y del árbol de URL. No es un muestreo: parte de todas las páginas y
aristas del snapshot validado. Los datos no se modifican.

- Cada círculo muestra una URL o una rama de la jerarquía de host y ruta. Su
  número indica las URL representadas. Las variantes exactas de URL conservan
  su identidad. Pulsa una rama para sustituirla por sus hijos; su contorno
  señala el grupo y permite contraerlo. También puedes contraer desde los
  chips de ramas desplegadas o volver al nivel inicial.
- Una arista dirigida agrega todos los pares dirigidos de URL entre los dos
  nodos visibles. Su intensidad y grosor crecen con ese recuento. Los enlaces
  internos a un nodo no dibujan bucles: se cuentan en el detalle. El detalle
  también indica las apariciones originales de enlaces por conexión.
- Busca una ruta o título y usa Mostrar solo, Añadir zona u Ocultar zona.
  Empieza con Mostrar solo para construir una selección de varias ramas.
  Los filtros se aplican en cualquier nivel, sin duplicar páginas solapadas.
  Quita los chips para restaurar zonas o usa Toda la web. El mapa se puede
  contraer conservando los filtros.
- Los grupos expandidos se mantienen en islas anidadas sin inferir enlaces
  parentales. El empaquetado es determinista, basado en la jerarquía y el
  tamaño de los grupos y la afinidad entre ramas enlazadas; las posiciones
  pueden cambiar al desplegar ramas. El color identifica la zona superior,
  no una métrica SEO. Usa los botones de zoom, Ctrl+rueda o Ajustar para leer
  etiquetas y arrastra el fondo para desplazar el lienzo ampliado.
- Se muestran hasta 160 nodos simultáneos; las ramas anchas tienen grupos
  explícitos Más zonas que permiten acceder a todos sus hijos. Si una
  expansión supera el presupuesto, contrae otras ramas o acota el alcance.
  Se dibujan hasta 650 conexiones agregadas, por peso; el umbral mínimo
  permite despejar el mapa. El contador declara el total y el detalle del
  nodo permite revisar todas sus conexiones agregadas, incluso las omitidas.
  No hay nodos fantasma. El inspector original y las rutas mínimas siguen
  disponibles en Mapa.
- No se añaden dependencias ni se cambia el contrato del grafo o la API.
  La vista pertenece al visor servido; el HTML autónomo permanece intacto.
  La validación inicial se realiza en el servidor local antes de desplegar
  la revisión en Sites.

