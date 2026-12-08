# Mapa jerárquico de enlaces (visor servido)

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
- Busca rutas o títulos, selecciona una sugerencia y usa los iconos Mostrar
  solo, Añadir zona u Ocultar zona. Supr/Delete oculta el nodo enfocado
  sin borrar datos. El desplegable Ocultas permite restaurar cada zona o
  todas. Los filtros del listado también afectan al mapa, incluidos descargas
  y WP. Toda la web restablece el alcance jerárquico, sin modificar los filtros
  del listado. Los límites de nodos, aristas y peso están en Ajustes.
- Los grupos expandidos conservan islas anidadas y el color de su rama superior.
  En ramas anchas se usa una distribución radial de coste acotado.
  El zoom llega a 3200 %, mediante botones o Ctrl+rueda. Arrastra el fondo
  para desplazarte cuando el mapa está ampliado.
- El presupuesto de nodos se puede configurar entre 600 y 20.000 (6.000 por
  defecto). No hay muestreo ni bloques alfabéticos: si una expansión excede
  el presupuesto, aumenta el máximo, contrae otras ramas o acota el alcance.
- Las conexiones se ordenan por su número de pares dirigidos de URL. Se
  dibujan hasta 10.000 por defecto, configurables hasta 30.000; el umbral mínimo
  ayuda a despejar el mapa. Al enfocar un nodo se dibujan todas sus conexiones
  incidentes, incluidas las omitidas por el presupuesto de fondo o el umbral.
  Las flechas se muestran en este foco para no saturar el dibujo. Las
  conexiones omitidas del fondo permanecen en el detalle con sus recuentos exactos.
- El inspector original se mantiene. Seleccionar una página desde el listado
  despliega su ruta cuando pertenece al alcance del mapa. El mapa de páginas
  anterior permanece únicamente en Rutas para la selección de extremos y
  visualización de caminos mínimos. Árbol y Visual siguen disponibles.
- No se añaden dependencias. El HTML autónomo permanece intacto. La validación
  inicial se realiza en el servidor local antes de desplegar en Sites.
