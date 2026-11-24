# Equipos descubiertos

En **Descubrimiento → Equipos descubiertos** está la cola de lo que la red enseña y no está en el inventario: IPs que
responden sin estar registradas, MACs que nadie conoce en los puertos de los switches, equipos de las tablas ARP de
los routers y vecinos LLDP/CDP que no son ninguna máquina. Nada entra solo en el inventario: una persona revisa cada
uno. La página se abre con los pendientes; con **Estado: Todos** salen también los revisados y los ignorados.

## Cómo se apunta cada equipo

- **Una fila por equipo**: por su MAC o, si no se le ve ninguna (un equipo detrás de un router, que solo contesta al
  ping), por su IP. Si después se le ve la MAC en esa IP, es la misma fila. Cada vez que se vuelve a ver se ponen al
  día la última vez visto, de dónde (la fuente y, si sale de la tabla de un switch o un router, cuál) y la IP; lo
  detectado (nombre, sistema operativo, fabricante, modelo y nº de serie), si trae algo. Si se le ve en una IP que no
  se registra (abajo), se queda sin IP: la de antes ya no es la suya.
- **Las MACs aleatorias no cuentan**: las que los móviles se inventan en cada red (las «administradas localmente»: su
  segunda cifra es 2, 6, A o E) no crean fila, salvo las de las máquinas virtuales QEMU/KVM (52:54:00). Tampoco las de
  multidifusión ni la de todo ceros. Un móvil así con una IP fija se apunta por su IP.
- **Las IPs que no estaban registradas** se dan de alta como lo hace el escáner (ver [El escáner](escaner.md)): en
  «Revisar» o, si su MAC es de una sola máquina que no está excluida del descubrimiento, Asignada y enlazada a ella.
  Las de un rango DHCP, la
  de red y la de difusión de su segmento, y las que no caen en ningún segmento (uno que agrupa a otros no cuenta, como
  en el escáner), no: el equipo se apunta solo por su MAC y, si no trae una que cuente, no se apunta.
- **Lo que ya está en el inventario no entra**: una MAC que es de una máquina o, sin MAC, una IP que es de una. La IP
  con la que se ve esa MAC, si no está registrada, sí se da de alta, como hace el escáner: Asignada y enlazada a esa
  máquina o, si está excluida del descubrimiento, en «Revisar» (puede ser otra IP suya).
- **Uno ya revisado vuelve a pendiente** la próxima vez que se ve si su máquina ya no lo tiene: si se borró, si se le
  quitó esa MAC o, si no tiene MAC, si su IP ya no es de esa máquina. Su ficha dice con qué máquina se revisó. Los
  ignorados siguen ignorados.

## Importar un resultado de escaneo

Lo que encuentra una herramienta de escaneo de la red (en las redes que el servidor no ve, por ejemplo) se carga con
la plantilla **Resultado de escaneo**, desde el botón **Importar** de la lista (ver
[Importar y exportar](importar-y-exportar.md)). Una fila por equipo, con su **IP**, su **MAC** o las dos, y lo que dé
la herramienta: **Nombre**, **Sistema operativo**, **Fabricante**, **Modelo** y **Nº de serie**. Con **VRF** (solo
está con «Usa VRF» en [Ajustes](ajustes.md)), la IP se busca en esa VRF; vacía, o sin la columna, en la tabla global.
**Comentarios** va en los que entran nuevos. Las columnas de detrás (la
fuente, quién lo vio, la primera y la última vez visto, el estado, el motivo, la máquina, quién lo revisó y cuándo) son
lo que ponen el descubrimiento y los botones de la ficha: salen al exportar y aquí no se leen (si traen algo, lo dice).

Cada fila entra en la cola como si la hubiera visto el descubrimiento, con la fuente «Resultado de escaneo», y con
las mismas reglas de arriba. Antes de importar, la revisión dice qué va a pasar con cada una:

- **Nueva**: entra en la cola. Si su IP no estaba registrada, se da de alta como arriba (lo dice).
- **Ya está**, con el enlace a su fila: ya está en la cola, por su MAC o, si no la trae, por su IP. Al importar se
  pone al día como visto ahora (la última vez visto, la fuente, la IP y lo detectado), en «Solo altas» y en «Altas y
  cambios» (nunca sale «Cambia»: lo detectado no se cambia celda a celda); uno revisado cuya máquina ya no lo tiene
  vuelve a pendiente (lo dice). Ponerlo al día pide poder cambiar los equipos descubiertos: sin ese permiso, lo dice y
  no se toca. Una fila con el ID de esta instalación (lo exportado de la lista o del Excel de todo el inventario, que
  vuelve) es **Ya está** y no se pone al día: no es un equipo que se ha vuelto a ver.
- **Nueva** también, sin entrar en la cola: su MAC ya es de una máquina, pero su IP no estaba registrada y se da de
  alta, Asignada a esa máquina (en «Revisar» si está excluida del descubrimiento); sin permiso para dar de alta IPs,
  sale **Ya está** y no se registra.
- **Ya está**, sin enlace: no entra en la cola, y el aviso dice por qué. Su MAC (o, sin MAC, su IP) ya es de una
  máquina, también de una que da de alta otra hoja del mismo fichero. O no lleva nada que identifique al equipo: una
  MAC aleatoria sin IP, o una IP de un rango DHCP, la de red o la de difusión de su segmento sin una MAC que cuente.
  No es un error: el escaneo de una red con DHCP da muchas.
- **Error**: sin IP ni MAC, una IP o una MAC mal escritas, una VRF que no existe, o el mismo equipo (la misma MAC o,
  sin MAC, la misma IP) dos veces en el fichero.

Al **exportar** la lista sale en la hoja de esta plantilla, con sus columnas (la VRF, la de su IP; la fuente, quién lo
vio, cuándo y la revisión) y, detrás, lo que solo se exporta: el fabricante, el sistema operativo y el segmento que se
calculan. Volver a importar lo exportado, con su columna ID, no cambia nada (cada fila es **Ya está**); sin ella, cada
fila cuenta como vista otra vez en ese momento. Para corregir lo detectado de uno, **Editar** en su ficha.

## Cómo se revisa

En la ficha de cada pendiente hay tres botones. Solo ellos cambian el estado, el motivo, la máquina y quién lo revisó
y cuándo; **Editar** solo corrige lo detectado (con la ayuda «Lo rellena el descubrimiento»), y su IP solo puede ser
una que no es de ninguna máquina.

- **Dar de alta**: abre el formulario de máquina nueva relleno con lo detectado: el nombre, el nº de serie (no los de
  relleno), el sistema operativo y el modelo. Si el modelo no está en el catálogo, salen su fabricante y su modelo
  escritos y se crean al guardar (lo dice; hace falta poder crear modelos y, si el fabricante tampoco está,
  fabricantes). Si lo vio un hipervisor, sale como máquina virtual alojada en él. Al guardar, su MAC y su IP pasan a la
  máquina (la IP, en Asignada y como su IP principal) y la máquina queda con «Origen del alta: Descubrimiento». Es todo
  o nada: si algo falla, no se crea nada.
- **Asociar**: a una máquina que ya está en el inventario. Se propone la que ya tiene su MAC (solo se puede asociar a
  ella); si no, la de su mismo nº de serie; y si no, la que se llama como él (con o sin el dominio). Su MAC pasa a la
  máquina (también si estaba registrada sin máquina) y su IP es de la máquina, en Asignada; pasa a ser su IP principal
  solo si no tenía ninguna. Una IP en «Conflicto de IP» se queda así mientras el escáner lo vea y, al acabar el
  conflicto, pasa a Asignada.
- **Ignorar**: pide el motivo (lo verá quien lo revise después). Los ignorados tienen **Volver a pendientes**, y
  también se pueden dar de alta o asociar directamente.

Si su MAC o su IP ya son de otra máquina, ni se da de alta ni se asocia: no se cambia nada y se dice de cuál es (si es
la suya, asócialo a ella). Uno dado de alta o asociado no se vuelve a revisar: si su máquina deja de tenerlo, vuelve
solo a pendiente la próxima vez que se ve.

## Lo que se calcula

Solo propone: se ve en la lista y en la ficha, y se puede corregir lo detectado (Editar).

- **Fabricante**: el del catálogo que se llama como lo detectado, sin mirar mayúsculas, tildes, signos ni la forma
  jurídica («Inc.», «S.L.»); si no hay ninguno igual, el nombre más largo del catálogo con el que empieza («Acme» para
  «Acme Labs», pero no para «Acmenet», que es otra empresa); si tampoco, el de los primeros dígitos de su MAC.
- **Sistema operativo**: «Sin clasificar» mientras no haya catálogo de sistemas operativos.
- **Segmento**: el de su IP.
- **Se propone asociarlo a**: la máquina que ya tiene su MAC; si no, la que tiene su mismo nº de serie, si solo hay
  una (los de relleno, «To be filled by O.E.M.», «Default string», «0», los de menos de 4 caracteres..., no cuentan);
  y si no, la que se llama como él, sin mirar mayúsculas y con o sin el dominio (un nombre que es una IP no se corta).

## Cuándo desaparece

La limpieza diaria borra los pendientes que no se ven desde hace 30 días y los ignorados que no se ven desde hace 180.
Los dados de alta y los asociados no se borran nunca: dicen de dónde salió cada máquina. Al borrar una dirección IP,
los que se apuntaron solo por ella (sin MAC) se borran con ella; los que tienen MAC se quedan sin IP.

La comprobación de datos lista los pendientes cuya MAC ya es de una máquina (se la pusieron después): hay que
asociarlos a ella.

## Quién puede

Los ven los dos grupos. «Uso diario» los revisa, corrige lo detectado e importa resultados de escaneo (sin la marca
«Es staff»: importar pide poder cambiar los equipos descubiertos, no añadirlos), pero no los borra; la administración,
también.
Dar de alta pide además poder crear máquinas, y asociar, cambiarlas; y lo que se hace con su MAC y su IP, poder
añadir o cambiar MACs y cambiar direcciones IP (los dos, en «Uso diario»). Crear de pasada un fabricante o un modelo
que no están en el catálogo es de la administración.
No hay «Añadir»: la cola la llenan el descubrimiento y los resultados de escaneo, y un equipo que ya conoces se da de
alta directamente como máquina.

## En el Excel de todo el inventario

Van en el Excel de todo el inventario (exporta_global), en la hoja «Resultado de escaneo», con lo que pusieron el
descubrimiento y la revisión, e importa_global los carga tal cual, también los asociados a una máquina que ya tiene
su MAC: una instalación nueva no pierde de dónde salió cada máquina ni por qué se ignoró cada equipo. Quien lo revisó
se busca por su cuenta; si no la hay en la nueva (las cuentas no pasan: créalas antes de importar si quieres
conservarlo), su nombre queda en los comentarios del equipo.
