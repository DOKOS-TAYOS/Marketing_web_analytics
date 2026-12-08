# Mapa jerárquico de enlaces (servidor y visor reutilizable)

El **Mapa de enlaces** de Explorar representa las ramas reales de la jerarquía
de host y ruta del snapshot completo. No se modifica el JSON ni la API.

- Cada círculo muestra una URL o una rama completa. Su número indica cuántas
  URL representa. Las variantes de la portada se agrupan bajo Inicio; cada
  URL exacta sigue siendo accesible. No se crean bloques «Más zonas».
- Clic fija el foco de una página o grupo; pasar el cursor no lo modifica.
  Clic derecho o el icono Quitar foco lo limpian. Ctrl + clic o clic central
  despliegan una rama; Ctrl + clic derecho sobre un hijo contrae su grupo
  inmediato (sobre un contorno contrae ese grupo). Intro enfoca,
  Ctrl + Intro despliega y Ctrl + Retroceso contrae desde el teclado.
  Desplegar nivel abre un nivel de las ramas visibles; Desplegar todo permite
  llegar a todas las URL exactas, sujeto al presupuesto de nodos.
  Los enlaces se agregan entre los nodos visibles, incluso entre niveles
  diferentes. Los enlaces internos se cuentan en el detalle.
- Busca rutas o títulos, selecciona una sugerencia y usa Ocultar zona.
  Supr/Delete oculta la selección sin borrar datos. El desplegable Ocultas
  permite restaurar cada zona o todas. La vista parte de toda la web;
  los checkboxes Descargas y WP ocultan esos conjuntos si están marcados.
  Toda la web restaura las exclusiones manuales, no los filtros del listado.
  Los límites de nodos, aristas y peso están en Ajustes, con ayudas al pasar
  el cursor.
- Mayús + arrastrar sobre el fondo (o activar Selección rectangular) selecciona
  nodos por su centro y grupos completos si su contorno queda dentro del
  rectángulo. Mayús + clic alterna elementos. Arrastrar una selección mueve
  todos sus miembros; Ctrl + clic, clic central o Desplegar nivel abren las
  ramas seleccionadas. Ctrl + clic derecho contrae sus grupos. Supr oculta
  todos los elementos seleccionados. Las ramas superpuestas se deduplican.
- El inspector derecho muestra los datos de la página elegida o los recuentos
  agregados de la carpeta o selección múltiple. El resumen del mapa está debajo
  del detalle. Sin selección no se muestra una página antigua.
- Los grupos expandidos conservan islas anidadas y el color de su rama superior.
  En ramas anchas se usa una distribución radial de coste acotado.
  El zoom llega a 3200 %, mediante el deslizador vertical dentro del mapa,
  botones o Ctrl+rueda. Arrastra el fondo
  para desplazarte cuando el mapa está ampliado.
- El presupuesto de nodos se puede configurar entre 600 y 20.000 (6.000 por
  defecto). No hay muestreo ni bloques alfabéticos: si una expansión excede
  el presupuesto, aumenta el máximo, contrae otras ramas o acota el alcance.
- Las conexiones se ordenan por su número de pares dirigidos de URL. Se
  dibujan hasta 10.000 por defecto, configurables hasta 30.000; el umbral mínimo
  ayuda a despejar el mapa. Al enfocar un nodo se dibujan todas sus conexiones
  incidentes, incluidas las omitidas por el presupuesto de fondo o el umbral.
  En vistas densas el fondo se agrupa en hasta doce trazados SVG por peso,
  se simplifican etiquetas a bajo zoom y el foco se limita al presupuesto
  de aristas (los recuentos y detalle siguen completos). Las flechas se
  muestran en el foco para no saturar el dibujo. Desplegar todo muestra un
  indicador antes del cálculo en grafos grandes; el cálculo sigue siendo
  síncrono y puede tardar según el equipo.
- El inspector original se mantiene. Seleccionar una página desde el listado
  despliega su ruta cuando pertenece al alcance del mapa. El mapa de páginas
  anterior permanece únicamente en Rutas para la selección de extremos y
  visualización de caminos mínimos. Árbol y Visual siguen disponibles.
- No se añaden dependencias. El HTML reutilizable comparte la implementación y conserva Mapa clásico como alternativa explícita. La validación
  inicial se realiza en el servidor local antes de desplegar en Sites.

## Redirecciones e indicios de aislamiento

Las aristas amarillas discontinuas son saltos HTTP observados entre URL, agregados
al nivel visible; no modifican el recuento de hipervínculos ni la profundidad.
Los destinos externos o ausentes del snapshot no crean nodos fantasma. Un nodo
página cuadrado identifica una URL cuyo componente de redirección conocido no
tiene hipervínculos entrantes ni salientes entre páginas distintas. Se recorren
también las redirecciones inversas para incluir alias y cadenas convergentes.
No se clasifica como aislado un componente con destinos ausentes, saltos sin
destino, URL no observadas, estado HTTP desconocido o fallo 5xx. Es un indicio
limitado al snapshot, no una prueba de desaparición, tráfico cero ni desindexación.
Los filtros del mapa no cambian esta clasificación. Las redirecciones entre
páginas dentro de una misma rama contraída no se dibujan hasta desplegarla.

El HTML compacto de render-graph/report-bundle conserva su mapa paginado,
con los mismos indicadores estructurales, redirecciones y fechas observadas.
