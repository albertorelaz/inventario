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
  con los ficheros que los usan), y en las plantillas no se leen bien. Mientras no se corrija, esa persona no se puede
  guardar desde la web: corrige el login en su ficha (y el usuario de su cuenta del inventario, si la tiene) y deja de
  salir.
- **Grupos de personas con un separador en el nombre.** En las plantillas, «A, B» se lee como dos grupos y «A / B» como una ruta: un grupo con una coma, un punto y coma o una « / » entre espacios en el nombre no se puede citar. Cámbialo por un guion en su ficha.
- **Personas que no se pueden citar en las plantillas.** No tienen login, código ni correo, y otra persona sin login se llama igual (sin mirar mayúsculas), o su nombre es el login, el código o el correo de otra: una celda con ese nombre no sabe cuál es, o encuentra a la otra. Ponle un login, un código o un correo.
- **Sedes con « · » en el nombre.** En las plantillas, el « · » entre espacios separa la sede de la ruta de una ubicación («Sede central · Planta 1»): cámbialo por un guion en su ficha.
- **Ubicaciones con « / » en el nombre.** En las plantillas, la « / » con un espacio a algún lado separa cada nivel de la ruta («Edificio B / Planta 1»); pegada a las dos palabras («Sala E/S») sí vale. Cámbiala por un guion en su ficha.
- **Perfiles de acceso cuyas claves no se pueden leer** con la clave de cifrado del servidor (se guardaron con otra,
  o falta la del `.env`): hasta que se vuelvan a escribir, ese perfil no sirve para leer ningún equipo (ver
  [SNMP](snmp.md#perfiles-de-acceso)).
- **Equipos descubiertos pendientes cuya MAC ya es de una máquina** (alguien se la puso después de que se
  descubriera): asócialos a ella desde su ficha y dejan de salir (ver [Equipos
  descubiertos](equipos-descubiertos.md#cuándo-desaparece)).
- **Máquinas virtuales alojadas en algo que no es un equipo físico de tipo Servidor** (otra virtual, un PC...), **equipos
  físicos con clúster que no son de una categoría de tipo Servidor** y **máquinas cuya ubicación es de otra sede**: la
  web y la importación ya no dejan guardarlas así, pero pueden venir de antes; corrige lo que esté mal en su ficha (ver
  [Máquinas](maquinas.md#virtuales-clústeres-y-sede)).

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

**Cuándo**: se lanza sola cada día a las 00:00 UTC desde el contenedor `tareas`, que está siempre en marcha (el del
descubrimiento no la lanza: ver [El escáner](escaner.md#cómo-funciona)). Antes de empezar toma un
candado en la base de datos: si ya hay otra en marcha, dice «La limpieza diaria ya está en marcha en otro proceso: no
se lanza otra.» y acaba sin error. Así nunca corren dos a la vez y no hace falta programarla con cron. Si una acaba
antes de que empiece la otra, la segunda no encuentra nada que borrar. El candado se suelta al acabar, también si
algo falla.

- **Las sesiones caducadas**: las que llevan sin usarse más de lo que dura una sesión (60 minutos si no se cambia) y
  ya no sirven para entrar, también las que se quedaron a medias en el segundo factor. Django no las borra solo: sin
  esto, se quedarían en la base y en cada copia de seguridad.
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
- **Las MACs vistas por SNMP (las de la tabla de MACs de un switch y las de la tabla ARP de un router o un
  cortafuegos) que no se ven desde hace más de 365 días**: con la lectura periódica la tabla crece con
  cada equipo que cambia de puerto, y un año basta para saber dónde estuvo cada uno. Las escritas a mano o importadas
  con su plantilla no se borran nunca (ver [SNMP](snmp.md#la-lectura-periódica)).
- **Los equipos descubiertos que ya no se ven**: los pendientes que no se ven desde hace 30 días y los ignorados que
  no se ven desde hace 180. Los dados de alta y los asociados no se borran nunca: dicen de dónde salió cada máquina (ver
  [Equipos descubiertos](equipos-descubiertos.md#cuándo-desaparece)).
- **Las apps encontradas que ya no se ven**: las nuevas cuyo puerto no se ve abierto desde hace 30 días y las
  descartadas que no se ven desde hace 180. Las dadas de alta no se borran: dicen de dónde salió cada aplicación (ver
  [Apps encontradas](apps-encontradas.md#cuándo-desaparece)).
- **El software instalado que deja de verse en los servidores, no**: lo quita la propia lectura SNMP, cuando lee
  entera la tabla de software de la máquina (ver [SNMP](snmp.md#qué-se-quita)).

Para lanzarla a mano (con el mismo candado: si la de las 00:00 UTC aún no ha acabado, no hace nada):

```
sudo docker compose exec web python manage.py limpieza_diaria
```
