# Comprobación de datos y limpieza diaria

Dos tareas de mantenimiento: la **comprobación de datos** lista lo que alguien tiene que mirar a mano, y la **limpieza
diaria** borra lo que ya no hace falta guardar.

## La comprobación de datos

Administración → **Comprobación de datos** (la ve quien puede cambiar los [Ajustes](ajustes.md)): cada comprobación
con su número y su lista. Cada fila enlaza con la ficha de lo que hay que mirar y dice qué pasa. Algo deja de salir
cuando se arregla. Las filas de tablas que tu cuenta no puede ver no salen (solo cuántas son), y de cada comprobación
se enseñan las 200 primeras.

Las de hoy:

- **Filas con una nota de la migración en sus Comentarios.** Lo que no podía quedarse igual al hacer el Excel de
  inventario (un nombre repetido, un login o un nº de serie que ya tenía otra fila) se renombró o se quitó, y la fila lo
  dice en sus Comentarios con una nota que acaba en «(migración)»: «Se llamaba «Sede Norte» (migración).». La nota es
  parte del formato del Excel de inventario: la escribe `exporta_global` y la puede escribir cualquier programa que
  prepare ese Excel. Sale en cualquier tabla del inventario. Mira sus comentarios, arregla lo que haga falta y **borra
  la nota**: entonces deja de salir (lo de antes sigue en su historial).
- **Proveedores que no usa nada.** Ninguna otra fila del inventario apunta a ellos (tampoco es la empresa de ninguna
  persona). Si no hacen falta, bórralos desde su ficha.
- **Personas con un login que la web no admite.** Su login lleva espacios, comas o puntos y comas: la web no los
  deja escribir, pero el Excel de inventario los carga tal cual (cambiarlos a ciegas rompería el enlace con su cuenta y
  con los ficheros que los usan). Mientras no se corrija, esa persona no se puede guardar desde la web: corrige el
  login en su ficha y deja de salir.
- **Perfiles de acceso cuyas claves no se pueden leer** con la clave de cifrado del servidor (se guardaron con otra,
  o falta la del `.env`): hasta que se vuelvan a escribir, ese perfil no sirve para leer ningún equipo (ver
  [SNMP](snmp.md#perfiles-de-acceso)).
- **Equipos descubiertos pendientes cuya MAC ya es de una máquina** (alguien se la puso después de que se
  descubriera): asócialos a ella desde su ficha y dejan de salir (ver [Equipos
  descubiertos](equipos-descubiertos.md#cuándo-desaparece)).

Cada parte del inventario puede añadir las suyas: salen aquí solas. Si una falla, las demás salen igual y la suya
dice «Ha fallado» con el motivo (el detalle queda en el log del servidor).

Desde la consola, con las listas enteras y la dirección de cada ficha:

```
sudo docker compose exec web python manage.py comprueba_datos
```

Si alguna comprobación falla, la orden acaba con error.

## La limpieza diaria

`manage.py limpieza_diaria` hace todas las limpiezas y dice cuántas filas ha borrado o descartado cada una. Lo que
borra queda en el [registro de cambios](historial.md) con el autor «Limpieza diaria». Si una falla, se deshace solo
lo suyo, las demás se hacen igual y la orden acaba con error.

- **Importaciones sin importar de hace más de 30 días**: se descartan (se borra el fichero subido, que lleva datos
  personales; la importación sigue en la lista, como «Descartada»). La página de importar también lo hace al abrirse,
  por si la limpieza no está en marcha (ver [Importar y exportar](importar-y-exportar.md)).
- **El histórico de respuestas del escáner**: los periodos que acabaron hace más de «Días que se guardan los
  avistamientos» de [Ajustes](ajustes.md#escáner) (365 si no se cambia); uno que sigue abierto no se borra. Como ese
  histórico no va al registro de cambios, su borrado tampoco (ver [El escáner](escaner.md#cuánto-se-guarda)).
- **Los enlaces de LLDP/CDP y los puertos de red que el SNMP no ve desde hace más de 30 días**: primero los enlaces
  (los apuntados a mano o por plantilla, nunca) y después los puertos, como si se borraran a mano: su enlace se queda
  sin él (y se une con otro igual) y sus MACs vistas, sin puerto. Un puerto que el SNMP no ha visto nunca no se borra
  (ver [Categorías y menú](categorias-y-menu.md)).
- **Los equipos descubiertos que ya no se ven**: los pendientes que no se ven desde hace 30 días y los ignorados que
  no se ven desde hace 180. Los dados de alta y los asociados no se borran nunca: dicen de dónde salió cada máquina (ver
  [Equipos descubiertos](equipos-descubiertos.md#cuándo-desaparece)).

Para lanzarla a mano:

```
sudo docker compose exec web python manage.py limpieza_diaria
```
