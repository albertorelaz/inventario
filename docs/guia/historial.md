# Historial y registro de cambios

Cada alta, cambio y baja queda apuntada: quién, cuándo, qué cambió (antes → después) y por qué. Lo apunta la propia
base de datos, así que queda también lo que hacen el escáner, una importación o un script, no solo lo que se hace
en la web.

## El historial de cada cosa

Cada ficha tiene la pestaña **Historial**: sus cambios y sus notas, del más reciente al más antiguo.

![El historial de un segmento: el alta, un cambio y una nota](img/historial.png)

- **Cuándo** y **Quién**: la cuenta que lo hizo en la web, «Escáner» si fue el escáner, «SNMP» si fue la [lectura
  SNMP](snmp.md) (como el software que apunta y quita en los servidores), «Limpieza automática» si es lo que se quita
  del catálogo de software al acabar una [auditoría](importar-y-exportar.md#el-software-de-una-auditoría) porque ya
  no está en ninguna máquina, o «Sistema» si no se sabe (un script por consola, o una cuenta que ya se borró).
- **Qué**: Alta, Cambio o Baja.
- **Detalle**: cada dato que cambió, con el valor de antes tachado y el nuevo. En el alta, los datos con los que se
  creó. Arriba, el motivo, si lo tiene: el del escáner («Asignada → Candidata a liberar. Lleva 45 días sin
  responder...»), «Importación (nombre del fichero)» o «Auditoría del 01/12/2026» (el [software de una
  auditoría](importar-y-exportar.md#el-software-de-una-auditoría)), que enlazan con el resultado de esa importación si
  puedes abrirla (las tuyas; un superusuario, todas).

Se enseñan los 500 cambios más recientes; si hay más, lo dice arriba y la descarga los lleva todos.

Lo que cambia sin parar no se apunta: la última respuesta de una IP, cómo respondió y la MAC vista (cambian en cada
pasada del escáner), ni la última vez que se vio un puerto abierto.

### Las notas

**Añadir una nota**, arriba del historial, deja un texto con su tipo (Información, Correcto, Atención o Importante):
«equipo de reserva, lo devuelve Fulano en enero». Sale en el historial con tu nombre y la fecha. Pueden añadir notas
el grupo «Uso diario» y los superusuarios. Una nota no se cambia ni se borra desde la web: se borra con su objeto (al
borrar una máquina se van sus notas; lo que cambió sigue en el registro de cambios). Las notas que quedaron sin su
objeto antes de que fuera así salen en el registro de cambios, junto a la Baja de su objeto.

### Descargarlo

**Exportar**, arriba a la derecha del historial, lo descarga en Excel o en CSV (el CSV, como el de las listas: «;» y
lo que abre Excel en español):

- **Los cambios**, una fila por cada dato que cambió (un cambio de dos datos son dos filas; una baja, una sola fila),
  de lo más reciente a lo más antiguo: Cuándo (en la hora local, como en la web), Acción (Alta, Cambio o Baja),
  Tabla, ID (como en la columna ID de las exportaciones: maquina-23@…), Nombre, Campo, Antes, Después, Quién,
  Motivo, Página (la de la web desde la que se hizo) e Importación (su número, si vino de una).
- **Las notas**: Cuándo, Quién, Tipo, Texto, Tabla, ID y Nombre.

Una descarga lleva como mucho 100.000 filas, las más recientes. Si hay más, su primera fila lo dice («Solo las
100.000 filas más recientes: filtra para descargar el resto.») y la página lo avisa antes de descargar. Como los
cambios van en una fila por dato, la página no siempre sabe sin hacer la descarga si pasará del tope: entonces avisa
de que puede pasar.

Para descargar el historial y las notas de algo hace falta poder verlo.

## El registro de cambios

Administración → Registro de cambios: todo lo que ha cambiado en el inventario, de lo más reciente a lo más antiguo.

![El registro de cambios del último día](img/registro.png)

- **Quién**: una cuenta, el Escáner o el SNMP.
- **Qué**: un tipo de cosa (máquinas, direcciones IP, segmentos, Ajustes...).
- **Cuándo**: el último día, los últimos 7 días (lo que sale al entrar), 30, 90, el último año o todo.

Cada fila enlaza con la ficha y con su historial. Lo que ya no existe sale sin enlace, en su Baja y también en sus
altas y cambios de antes, con el nombre que tenía. Lo que no tiene un nombre propio sale como en su ficha: un
despliegue, «Intranet en srv-web01»; una licencia asignada, «Antivirus → PC-0001»; un software instalado, «Tomcat
9.0.85 en srv-web01». Junto a la Baja de un objeto salen las notas que se quedaron sin él. El motivo «Importación
(fichero)» enlaza con el resultado de esa importación si puedes abrirla.

Se enseñan los 400 cambios más recientes con esos filtros: para ir más atrás, filtra más. Cada persona ve solo los
cambios de lo que puede ver.

**Exportar** descarga con los filtros de la página (quién, qué y cuándo) los cambios o las notas de todo lo que
puedes ver, en Excel o en CSV, con las mismas columnas y el mismo tope que la descarga de una ficha (ver
[Descargarlo](#descargarlo)). Las notas de lo que ya no existe llevan el nombre que tenía y «(ya no existe)». Las de
una tabla que ya no existe en el inventario (las de los roles de contacto, que se quitaron) solo las descarga la
administración, sin elegir tabla en «Qué»: llevan la tabla («personas.rolcontacto») y el ID que tenían, y «(ya no
existe esa tabla)».

## Lo que ha hecho el escáner

- La pestaña **Cambios del escáner** de cada segmento: cada cambio de estado y cada alta, con el estado de antes, el
  nuevo y el motivo (ver [El escáner](escaner.md#en-cada-segmento)).
- En IPs → Avisos del escáner, el enlace «Todo lo que ha cambiado el escáner» abre el registro de cambios filtrado por
  el Escáner.
- Inicio enseña los últimos cambios en IPs, con su motivo.

## Lo que no está en el historial

Las cuentas de usuario y sus permisos, los avisos del escáner (tienen su propia página, con quién los revisó y
cuándo), el histórico de respuestas de cada IP (su pestaña Histórico) y las importaciones (la página de importar dice
quién subió cada fichero y qué se creó; lo creado, eso sí, queda en el historial).
