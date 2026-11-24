# Importar y exportar

Cada página de lista se puede cargar desde un Excel o un CSV, con su plantilla, y se puede exportar tal como se ve,
con sus filtros. Lo exportado tiene las mismas columnas que la plantilla, así que se puede retocar y volver a
importar.

- **Importar** lo puede hacer quien puede dar de alta algo del inventario (ver
  [Permisos y cuentas](permisos-y-cuentas.md)); el botón **Importar** de cada lista sale a quien puede dar de alta lo
  de esa lista. Además, cada fila pide los permisos de lo que hace, igual que en la web: dar de alta lo nuevo, cambiar
  lo que cambia y crear lo que crea aparte (un fabricante, un acceso...).
- **Exportar** lo puede hacer cualquiera que vea la lista.

## Las plantillas

Están en Administración → Importar CSV o Excel y en el botón **Importar** de cada lista (la de esa página).

![La página de importar, con la plantilla «Sobremesa» elegida](img/importar.png)

- **Una por página**. Las de máquinas, una por cada [categoría](categorias-y-menu.md), con la categoría ya puesta (y
  «Máquinas sin categoría», para las que no tienen) y las columnas en el orden de su tipo. También hay plantillas
  propias para monitores, cámaras, micrófonos, otros periféricos, personas, aplicaciones, despliegues, licencias,
  asignaciones de licencias, certificados, direcciones IP, el resultado de un escaneo de la red (entra en la cola de
  [equipos descubiertos](equipos-descubiertos.md#importar-un-resultado-de-escaneo)), el catálogo del software y el
  software de cada máquina (Máquina, Software y Versión: lo que no está en el catálogo, se crea, con aviso). Las demás
  páginas (sedes, ubicaciones, segmentos, rangos, fabricantes, MACs, accesos, asignaciones...) tienen la suya, sacada
  de su formulario de alta.
- **En Excel**: cada plantilla es una hoja con su nombre. Las cabeceras obligatorias van en azul oscuro y con `*`. Al
  pinchar en una celda sale qué va en ella, su formato y un ejemplo. Las columnas con lista desplegable solo admiten
  esos valores, salvo estas: Fabricante (si no existe, se crea, también en la plantilla de Modelos de equipo), el
  proveedor (Proveedor o soporte, la Empresa de una persona: un proveedor que no existe también se crea), Alojada en
  (el hipervisor puede venir en otra hoja del mismo fichero), en las licencias, Departamento y Para la aplicación
  (pueden venir en la hoja de grupos de personas o en la de aplicaciones) y, en los despliegues, Aplicación y Sobre
  (pueden venir en la hoja de aplicaciones o en la del catálogo del software). Las celdas de texto no convierten nada:
  un nº de inventario `004512` conserva sus ceros. La hoja «Léeme» explica todas las columnas.
- **En CSV**: solo la fila de cabeceras, separada por `;` y en UTF-8, como lo abre y lo guarda Excel en español. Las
  explicaciones de cada columna están en la plantilla Excel y en la página de importar (despliega «Columnas»).
- **Plantilla global** (el botón de arriba de la página de importar) baja un solo Excel con todas las plantillas, una
  hoja por página, **en el orden en que se importan** (ver [el orden de las
  hojas](#la-importación-global-y-el-orden-de-las-hojas)), cada una con su columna ID delante, la hoja oculta con los
  valores de las listas desplegables y un Léeme que explica, además de lo de siempre (los dos modos, el ID, `(borrar)`,
  el nombre del campo como cabecera y las cabeceras desconocidas), la importación global: todo o nada, el orden de las
  hojas y lo que el propio fichero crea para las hojas de después (categorías de máquina y campos personalizados).
  Rellenas las hojas que quieras y las subes juntas, en una importación global; las que no uses, bórralas o déjalas
  vacías (con dos o más hojas de plantilla, aunque alguna esté vacía, es todo o nada).
- Las listas desplegables (ubicaciones, clústeres, fabricantes, departamentos...) salen del inventario: si añades
  valores, descarga la plantilla otra vez.
- Los [campos personalizados](campos-personalizados.md) salen como columnas al final de su plantilla.

## Cómo se rellena

- **Una fila por cada cosa**: una máquina, un monitor, una licencia...
- **No cambies el nombre de las hojas**: así sabe la aplicación de qué plantilla es cada una. Las hojas con otro
  nombre no se leen.
- **El orden de las columnas da igual**, y las mayúsculas, las tildes y el `*` de las cabeceras también. También se
  lee el nombre del campo de una columna (`memoria_mb`), y la revisión dice qué cabecera se ha leído así.
  Una columna que no es de la plantilla **bloquea su hoja**: la revisión la enseña y la hoja no se importa hasta que
  la marques «Ignorar» (sus datos no se leen) o la corrijas en el fichero; así no se pierde nada sin que lo sepas. Si
  a la hoja le falta una columna obligatoria, sus filas nuevas dan error; las que ya están se pueden cambiar sin ella
  (en «Altas y cambios»).
- **La columna ID**, la primera, la pone la exportación: la tabla, el número de la fila y la instalación
  (`sede-3@…`). Con ella se reconoce cada fila aunque cambie lo demás: así se renombra en «Altas y cambios». En lo
  nuevo, déjala vacía. Un ID de otra tabla o de una fila que ya se borró es un error de la fila; uno de otra
  instalación no vale aquí y la fila se busca por lo demás (su nombre, su nº de serie...).
- **VRF**: sin «Usa VRF» en [Ajustes](ajustes.md), ninguna plantilla ni exportación lleva la columna VRF (todo va en
  la tabla global) y no sale la plantilla de los VRF.
- **Fechas**: dd/mm/aaaa (también vale una fecha de Excel, dd-mm-aaaa o aaaa-mm-dd).
- **Sí / No**: vale sí, s, x o 1, y no, n o 0. Vacía es No, salvo que su columna diga otra cosa: en Segmentos,
  «En el menú» vacía es Sí, o No si el segmento contiene otros (de los que ya hay o del mismo fichero); en un
  segmento que ya está, vacía no lo cambia.
- **Números**: sin unidades. Los decimales, con el separador decimal de [Ajustes](ajustes.md#formato): con la coma
  (la de siempre), `1250,50` o `1.250,50`; con el punto, `1250.50` o `1,250.50`. Un importe puede llevar la moneda
  delante o detrás (`1.250,50 €`), como sale en los CSV que se descargan.
- **MAC**: escrita de cualquier forma, con sus 12 cifras: `02-AA-BB-CC-DD-01`, `02:aa:bb:cc:dd:01`...
- **IP**: con o sin máscara. Sin máscara, se toma la de su segmento.
- **Listas de nombres o de logins** (etiquetas, departamentos, «Asignada a personas»...): separados por comas.
- **Los grupos de personas** (los departamentos), por su ruta, desde el de más arriba: «Informática / Sistemas»; o
  solo por su nombre, que no se repite en toda la base aunque estén dentro de grupos distintos. Así los escribe la
  exportación, y así se pone su «Dentro de» en la plantilla «Grupos de personas», el Departamento de una licencia y
  «Usada por» de una aplicación: un grupo que crea una fila de más arriba del mismo fichero se cita igual, por su
  ruta o por su nombre.
- **Lo que apunta a otra tabla**, por su nombre: la ubicación, el clúster, el login del usuario (sin login, su
  nombre), la máquina. Si dos sedes tienen una ubicación con el mismo nombre, escribe «Sede · Ubicación»; si dos
  licencias son del mismo producto, «Producto · Nº de contrato» (así salen en la exportación y en la lista
  desplegable). Con el producto solo se usa la que no tiene contrato, con el aviso «Hay más licencias «...»: se usa la
  que no tiene contrato»; si todas tienen contrato, la fila da error y dice cómo escribir cada una. Vale también para
  las licencias que crea la hoja de licencias del mismo fichero. En la plantilla de ubicaciones, «Dentro de» va con
  su ruta dentro de la sede de la fila, «Edificio B / Planta 1» (o «Sede central · Edificio B / Planta 1»), y así la
  exporta.
- **Nunca pongas contraseñas ni claves**: solo dónde están guardadas.

Como mucho, 500 filas con datos por fichero y 5 MB. Si tienes más, divídelas en varios ficheros. Un `.xls` antiguo,
ábrelo en Excel y guárdalo como `.xlsx`.

### Lo que tiene que existir antes

Las plantillas de máquinas, periféricos, usuarios, aplicaciones, licencias, certificados e IPs buscan las
ubicaciones, los departamentos, los clústeres y las etiquetas en lo que ya hay en el inventario: impórtalos antes, en
otro fichero, o en otra hoja del mismo Excel (en una [importación
global](#la-importación-global-y-el-orden-de-las-hojas), lo de antes de las máquinas ya está guardado cuando se revisan
las demás hojas). Dentro de un mismo fichero también se encuentra:

- lo que crea otra hoja de usuarios, máquinas o aplicaciones: el usuario de un PC nuevo, el hipervisor de una máquina
  virtual, la aplicación de la que depende otra o para la que es una licencia, las personas y máquinas a las que se
  asigna una licencia, la máquina de una IP de la hoja Direcciones IP (que se lee después de todas las de máquinas);
- lo que crea la hoja de licencias o la del catálogo del software: la licencia que cubre un software, el software
  de cada máquina y el software sobre el que corre un despliegue (aunque las dos hojas lo escriban con otras tildes o
  mayúsculas);
- en la hoja de despliegues, la aplicación y la máquina que crean sus hojas;
- en la de asignaciones de licencias, la licencia, la persona y la máquina que crean sus hojas;
- en la de certificados, el certificado que renueva otra fila de la misma hoja («Sustituye a»), esté más arriba o más
  abajo;
- en la de puertos abiertos, la IP que da de alta la hoja Direcciones IP o la columna IP de una hoja de máquinas, y
  la aplicación que crea la hoja Aplicaciones;
- lo que crea otra hoja de las plantillas sacadas de un formulario: la sede de una ubicación nueva, la máquina de un
  acceso, el fabricante de un modelo, el proveedor de lo que se le compra (también el de una aplicación, una
  licencia o un certificado), el grupo de personas de una licencia o el que usa una aplicación, el servidor DHCP de
  un rango (la hoja Rangos de IPs se lee después de todas las de máquinas);
- lo que crea la hoja «Puertos»: el puerto de una MAC vista o de un enlace (también el puerto nuevo de uno que
  ya está, en «Altas y cambios»).

El fabricante de una licencia o de un equipo, el proveedor de una licencia o de un certificado y el proveedor o
soporte de una aplicación se crean si no existen (la revisión lo avisa: «Se creará el proveedor «...».»), y para eso
hace falta poder añadirlos en su catálogo.

En las aplicaciones, «Desplegada en» solo añade: en cada máquina de la celda en la que la aplicación no está, crea un
despliegue en Producción y sin función (si la hoja de despliegues del mismo fichero ya la pone en esa máquina, con su
entorno y su función, no se repite). Nunca quita ninguno, y en «Altas y cambios» la revisión enseña las máquinas que
añade; «(borrar)» no vale en ella.

En las licencias, «Asignada a personas» (los logins; sin login, el nombre) y «Asignada a máquinas» (los nombres) solo
añaden: a cada persona o máquina de la celda que no la tiene ahora se le asigna desde hoy (si la hoja de asignaciones
del mismo fichero ya se la da, con su periodo, no se repite). Nunca quitan ninguna: para eso, «Liberar» en la ficha de
la licencia; «(borrar)» no vale en ellas. En «Altas y cambios», la revisión enseña a quién se le asigna y avisa si así
pasa de sus puestos. Al exportar, llevan solo a quien la tiene ahora; las terminadas salen en la hoja de asignaciones.
Una máquina en «Asignada a personas» es un error: va en «Asignada a máquinas». El departamento (un grupo de personas) va
por su ruta o por su nombre y «Para la aplicación», por el de la aplicación. «Periodicidad del pago» vacía es Anual
(Único si la licencia es perpetua); el coste anual no se importa: se calcula con el importe y la periodicidad.

En las asignaciones de licencias, la licencia va en dos columnas: «Licencia (producto)» y, solo si hay varias de ese
producto, «Licencia (nº de contrato o referencia)». Con el contrato vacío y varias licencias del producto se usa la que
no tiene contrato, con el aviso «Hay más licencias «...»: se usa la que no tiene contrato»; si todas tienen contrato,
la fila da error y dice cuáles hay. Cada fila es de una persona o de una máquina (una sola de las dos). «Hasta» vacía
es que la sigue teniendo; con fecha, la asignación ya terminó ese día (o terminará) y queda como histórico: la misma
persona o máquina puede tener la misma licencia en varios periodos, pero no solapados. Si con la fila la licencia
pasa de sus puestos, se avisa (saldrá en rojo).

En los certificados, el nº de serie (en hexadecimal) y la huella SHA-256 (64 cifras hexadecimales) se escriben como
vengan, con «:», espacios o guiones o sin ellos: se guardan en mayúsculas y sin separadores. Lo que no es
hexadecimal da error en su fila. El Origen no se importa: lo que se importa es «A mano». «Sustituye a» es el
certificado que renueva, por su nombre y su caducidad: «intranet.example.org (caduca 01/03/2026)» (así lo escribe la
exportación), «intranet.example.org (2026)», con el año, o solo el nombre si no hay otro que se llame igual. Puede
ser otra fila de la misma hoja. Si encajan varios, la fila da error y dice cuáles hay. Al importar la renovación, el
anterior pasa a Retirado (también en «Altas y cambios», si se le cambia a uno que ya está: la revisión lo avisa). Si
la fila del anterior tiene errores, la renovación se crea igual, sin «Sustituye a»: la revisión lo avisa y el
resultado lo dice.

**Lo creado en el mismo fichero se completa siempre**, también en «Solo altas»: si una hoja de después tiene una fila
que es lo mismo que una fila nueva de una hoja de antes (la misma máquina en «Sobremesa» y en «Máquinas sin
categoría», por su nombre, su MAC o su nº de serie), sale **Completa**: pone lo que la primera dejó vacío, añade sus
etiquetas y su MAC, y se guarda con ella. Si dice otra cosa que la primera en una columna que traen las dos (otro nº
de serie, otra categoría, otro tipo de periférico), es un error: serían dos cosas distintas con la misma clave. Dentro
de una misma hoja, dos filas de lo mismo siguen siendo un error.

### La importación global y el orden de las hojas

Un Excel con más de una hoja de plantilla (la plantilla global, rellena, o el de `exporta_global`) es una
**importación global**: se sube igual, en la página de importar, y se revisan todas las hojas juntas. Es **todo o
nada**: si alguna fila tiene errores no se importa nada (la revisión dice cuántas fallan en cada hoja, con un enlace a
cada una, y deja descargarlas con el motivo), y si algo falla al guardarse se deshace todo. Un CSV o un Excel de una
sola hoja no: sus filas con errores no se importan y las demás sí.

Las hojas se revisan y se importan en el orden en que dependen unas de otras, sea cual sea su orden en el fichero
(la página de importar lo enseña en «Orden en que se importan las hojas», y la plantilla global trae sus hojas en ese
orden y lo explica en su Léeme):

1. las categorías de máquina;
2. los campos personalizados (nombran categorías);
3. los demás catálogos: fabricantes, modelos de equipo, etiquetas, proveedores (llevan etiquetas), tipos de
   ubicación, roles y VRF;
4. las sedes, las ubicaciones, los grupos y las personas;
5. los clústeres y los segmentos;
6. las máquinas (primero las de la sección de servidores: los hipervisores, antes que sus máquinas virtuales) y los
   periféricos;
7. los rangos de IPs y las direcciones IP;
8. las aplicaciones, las licencias, los certificados, el software, los despliegues, las asignaciones de licencias y
   el software instalado;
9. los puertos abiertos, las MACs y los accesos.

Una fila puede nombrar lo que crea una hoja anterior del mismo fichero. **Lo que crea una hoja de después no se
encuentra**: es un error de su fila (por ejemplo, una máquina virtual de «Servidor» alojada en un equipo nuevo de la
hoja «Switch», que va detrás): pon el equipo en una hoja de servidores o impórtalo antes.

**El responsable de una sede, de una ubicación o de un grupo de personas** (una persona) no cambia ese orden: las
personas van detrás. Si es una persona que crea la hoja «Personas» del mismo fichero, en la página de importar es un
error de su fila: importa antes las personas (o pon el responsable después, en su ficha). `importa_global` y
«Sobrescribir» lo ponen al acabar todas las hojas, así que lo exportado vuelve entero.

**Las categorías de máquina y los campos personalizados que crea el propio fichero** valen ya en las hojas de
después: la hoja de una categoría nueva se reconoce por su nombre y la columna de un campo personalizado nuevo se lee
como las demás (no es una cabecera desconocida), también en los catálogos, que van detrás. Para eso, en una
importación global las hojas de antes de las máquinas (de las categorías a los segmentos) se guardan una a una al
revisarlas, y las de las máquinas y lo de después se revisan todas antes de guardar nada. Al comprobar, lo guardado
se deshace al acabar: no queda nada hasta que importas. La hoja de las categorías va delante de la de los campos
personalizados: si trae la columna de un campo personalizado de las categorías que crea el mismo fichero, se lee
primero sin ella y, después de los campos personalizados, otra vez con ella (en la revisión sale una sola vez, con
lo que dicen las dos).

**«Usa VRF»**: sin él (en [Ajustes](ajustes.md)), los VRF no tienen plantilla y ninguna lleva la columna VRF. Si el
fichero trae VRFs (filas en la hoja «VRF», como el de `exporta_global` de una instalación con VRFs) y «Usa VRF» está
sin marcar, la revisión lo avisa y lee la hoja de los VRF y las columnas VRF como si estuviera marcado; **al importar,
se marca** (si no, los VRF importados no se verían) y el resultado lo dice. Lo puede hacer quien puede cambiar los
Ajustes o dar de alta VRF; si no, la revisión lo dice, la hoja «VRF» no se lee y la columna VRF bloquea su hoja como
cualquier otra que no es de la plantilla. Una hoja «VRF» sin filas no cuenta.

### El Excel entero en una instalación con datos: fusionar o sobrescribir

Si subes un Excel de varias hojas y la instalación ya tiene datos, la revisión empieza preguntando qué hacer con lo
que ya está («La instalación ya tiene datos: ¿fusionar o sobrescribir?»):

- **Fusionar** añade lo nuevo y cambia lo que ya está con los valores del Excel: es el modo **Altas y cambios** (ver
  [Cambiar lo que ya está](#cambiar-lo-que-ya-está)), con la revisión de cada cambio, con antes y después, antes de
  guardar, y todo o nada. Lo que no viene en el Excel no se toca. Con lo exportado de esta instalación, cada fila se
  reconoce por su columna ID aunque le hayas cambiado el nombre; si no cambias nada, no cambia nada. Si al subirlo
  marcaste «Altas y cambios», ya está elegido.

  **Un Excel sin los ID de esta instalación** (el de otra instalación, que lleva los suyos) se reconoce fila a fila
  por lo que distingue a cada una: su nombre, su login, su nº de serie... Lo que no tiene nada que lo distinga **se
  crea otra vez**: las personas sin login, código ni correo y los periféricos sin nº de serie ni de inventario. Y si
  una de esas personas sale en otra hoja por su nombre (en «Asignaciones»), su fila da error: habría dos que se llaman
  igual. Mira las altas en la revisión (o con `importa_global --fusionar --simular`) antes de importar; para volver a
  cargar el Excel de otra instalación en una que ya lo tiene, usa **Sobrescribir**.
- **Sobrescribir** (solo un administrador, un superusuario) borra todo el inventario y carga el del Excel, como en
  una instalación nueva y vacía (la columna ID no se mira y lo que trae entra tal cual, como con
  `importa_global`). La revisión dice cuántas filas de cada tabla se borrarán, qué se quedará vacío porque el Excel no
  trae su hoja (también las máquinas de una categoría sin hoja) y enseña las filas del Excel como nuevas; no borra
  nada: lo deshace al acabar. Para hacerlo, escribe **SOBRESCRIBIR** en la casilla de la confirmación. El borrado y la
  importación van en un solo paso: si el Excel tiene un error, o algo falla al guardarse, **no se borra nada**. Antes
  de guardar se hace una **copia cifrada** de toda la base, como las copias diarias (se abre con la clave de las
  copias y su contraseña y se restaura igual: [Copias de seguridad](copias.md)); si en el servidor no se puede hacer,
  la revisión lo avisa, el botón no deja seguir y no se borra nada. Se quedan las cuentas de la aplicación, los Ajustes
  (si el Excel trae la hoja «VRF», se marca «Usa VRF»), el historial (lo borrado queda en él como baja, con el motivo
  «Sobrescribir (fichero)»), las notas (en el [registro de cambios](historial.md), junto a la baja de su objeto), las
  importaciones, las categorías de máquina y los tipos de ubicación (el Excel los pone al día) y lo que no va en el
  Excel y no depende del inventario (los avisos del escáner). El resultado dice lo borrado y dónde está la copia.
- También puedes quedarte en **Solo altas**: solo se añade lo nuevo y lo que ya está no se toca, aunque el Excel diga
  otra cosa.

Un CSV o un Excel de una sola hoja no pregunta nada (no se puede sobrescribir con él). Siguen valiendo los límites de
la página (5 MB y 500 filas con datos): con más, desde el servidor, con `importa_global --fusionar` o
`--sobrescribir` ([El Excel de inventario](#el-excel-de-inventario-todo-de-una-vez)).

**La copia que hace la aplicación** necesita, en el servidor de la aplicación, `pg_dump` y `gpg`, el fichero con la
clave pública de las copias (con ella solo se cifra) y una carpeta en la que pueda escribir, donde la deja
(`inventario_antes_de_sobrescribir_<fecha>.dump.gpg`). En Docker ya está: la imagen lleva `pg_dump` y `gpg`,
`actualizar.sh` prepara `clave-copias/` y `copias/` en la carpeta de la instalación y `compose.yaml` se las da al
contenedor web ([Copias de seguridad](copias.md)). Fuera de Docker van en el `.env`:
`INVENTARIO_COPIAS_CLAVE_PUBLICA`, el fichero de la clave pública
(`gpg --homedir /root/.inventario-copias --armor --export 'Copias del inventario'`), e `INVENTARIO_COPIAS_CARPETA`,
la carpeta. Si falta algo no se puede sobrescribir, y la revisión dice qué falta.

### Las IPs: su estado y su última respuesta

La hoja **Direcciones IP** lleva, con el **Estado**, la **Última respuesta**: cuándo respondió la IP por última vez,
en la hora de aquí (`dd/mm/aaaa hh:mm`, como sale al exportar). La pone al día el escáner cada vez que la IP responde;
al importar entra tal cual, así que una IP **«Candidata a liberar»** llega con desde cuándo no responde, y lo
exportado vuelve igual (al minuto: la exportación no lleva los segundos). Vacía: no se sabe, como si nunca hubiera
respondido. Con solo el día, a las 00:00; una fecha en el futuro es un error. También se lee con su desfase o con Z
(`2026-09-15T10:30:00+02:00`, `2026-09-15T08:30:00Z` o con `z`, también con fracción de segundo, y las demás formas
con el desfase detrás, como `15-09-2026 10:30 +02:00`): es el momento exacto, sin pasar por la hora de aquí. Así
sale al exportar la hora que se repite cuando vuelve el horario de invierno (dos veces las 02:30):
`25/10/2026 02:30 +01:00` es la segunda; sin desfase, se toma la primera. La hora que se salta al pasar al
horario de verano (`29/03/2026 02:30`) no existe y es un error. En «Altas y cambios», la celda cambia la de una IP que
ya está.

El escáner no cambia el estado de una IP por llegar importada: una candidata sigue siéndolo mientras no responda (y,
si responde, pasa a Asignada o a Revisar, como siempre). Una Asignada que no responde pasa a candidata cuando lleva
los días de [Ajustes](ajustes.md) sin responder con el escáner viendo su segmento: se cuentan desde su última
respuesta o, si es de antes de que el escáner viera el segmento, desde entonces. «Conflicto de IP» lo pone y lo quita
el escáner: en la página de importar se ignora (ver [El escáner](escaner.md#conflictos-de-ip)).

### Puertos, tabla de MACs y enlaces

Para los equipos que no tienen SNMP (los que lo tienen los rellena él):

- **Puertos**: los de cada máquina, por su nombre. «Es enlace (a mano)» es la marca a mano; un puerto que está en un
  enlace entre dos equipos de red ya es enlace sin marcarlo (y eso no se exporta). Las VLANs permitidas, sueltas o en
  rangos: `1-3,10`. En «Altas y cambios», un puerto con un enlace o con MACs vistas no se pasa a otra máquina (como en
  su formulario): se da de alta en la otra.
- **Tabla de MACs de switch**: la que da el switch, pegada. El puerto, si va, tiene que ser uno de ese switch (dado de
  alta antes, o en la hoja «Puertos» del mismo fichero); vacío, el switch la da en un puerto interno. La **Fecha** es
  cuándo se vio, en la hora de aquí: vacía, al importar; con solo el día (o una fecha de Excel sin hora), a las 12:00,
  y si es hoy, la hora de la importación; nunca en el futuro (es un error). Si la MAC ya estaba vista en ese switch,
  puerto y VLAN, sale «Ya está» y se pone al día cuándo se vio (la última vez, si la fecha es más reciente; la primera,
  si es más antigua), en «Solo altas» y en «Altas y cambios»: la Fecha nunca hace retroceder la última vez, y lo demás
  de la fila (su puerto, su VLAN, sus comentarios) cambia en «Altas y cambios» como en las demás hojas. Solo la
  administración la importa, como en la web.
- **Enlaces**: los dos equipos y, si se saben, sus puertos (cada uno, de su equipo, y cada puerto en un solo enlace).
  En «Altas y cambios», la fila de un enlace que ya está con A y B al revés se lee al revés: no cambia de lado.
- Lo nuevo queda con origen «Plantilla». Cuándo vio el SNMP un puerto o LLDP/CDP un enlace, y de dónde llegaron, no
  se importan.

## Subir y revisar

Sube el fichero en la página de importar y pulsa **Comprobar**. Comprobar no guarda nada: enseña qué pasaría con cada
fila.

- **El modo**, con la casilla **Altas y cambios** al subirlo:
  - sin marcar, **Solo altas** (lo normal): solo se añade lo nuevo; lo que ya está en el inventario no se toca;
  - marcada, **Altas y cambios**: además, lo que ya está se cambia con lo que diga el fichero (ver
    [Cambiar lo que ya está](#cambiar-lo-que-ya-está)).

- Un Excel dice solo de qué plantilla es cada hoja.
- Un CSV es una sola hoja: elige su plantilla en «Si es un CSV, ¿de qué plantilla?». Si conserva el nombre con el
  que se descargó, el de la plantilla (por ejemplo `plantilla_categoria-sobremesa.csv`) o el de una exportación
  (`categoria-sobremesa_20261122.csv`), se reconoce solo. Desde el botón Importar de una lista, la plantilla ya va
  elegida. El separador (`;`, `,` o tabulador) y la codificación (UTF-8 o la de Windows) se averiguan solos.

### Desde una lista filtrada

El botón **Importar** de una lista lleva sus filtros. Los que son una columna de su plantilla (la máquina en las MACs
o en los accesos de una máquina, la aplicación en sus despliegues, la licencia en sus asignaciones...) **se ponen en
todas las filas** de la hoja de esa plantilla, y la página de importar lo dice antes de subir nada («Importar sin
valores fijos» los quita):

- en una celda vacía (o si la hoja no trae esa columna), se pone lo de la lista;
- también en las filas que ya están: en «Altas y cambios» sale como cambio y se guarda (una MAC que era de otra
  máquina pasa a esta: «Máquina: srv-web → OFICINAPC042»), igual que si se escribiera en su celda;
- una celda que dice otra cosa es un error de esa fila.

Desde una lista filtrada, **un CSV tiene que ser de su plantilla** (otro no se admite: súbelo desde la página de
importar). En un Excel de varias hojas, lo de la lista solo va a la hoja de su plantilla; las demás se importan como
siempre.

![La revisión de un CSV: una fila ya está, dos son nuevas y dos tienen errores](img/importar-revision.png)

Cada fila sale con uno de estos resultados:

| Resultado | Qué significa | Qué pasa al importar |
|---|---|---|
| **Nueva** | No está en el inventario y no tiene errores | Se crea |
| **Ya está** | Ya está en el inventario. Sale con un enlace a lo que ya hay y por qué se sabe («el mismo nº de serie»). En «Altas y cambios», además, el fichero no dice nada distinto | No se toca: ni se cambia ni se borra |
| **Cambia** | Solo en «Altas y cambios»: ya está y el fichero dice algo distinto. Sale cada cambio: «Campo: antes → después» | Se cambia |
| **Completa** | En los dos modos: es lo que crea una fila nueva de una hoja de antes del mismo fichero, y pone lo que aquella dejó vacío | Se pone en lo que crea aquella |
| **Error** | Algo no vale. Sale qué columna y por qué | No se importa |

### Cómo se sabe que ya está

| Plantilla | Se busca, en este orden |
|---|---|
| Máquinas | La MAC (si es de una máquina), el nº de serie, el nº de inventario y el nombre |
| Periféricos | El nº de serie y el nº de inventario (sin ninguno de los dos, se avisa de que no se puede saber) |
| Grupos de personas | Su «Dentro de» y su nombre. Otro que se llama igual en otro sitio es un error de la fila, que dice dónde está y propone un nombre compuesto con el del grupo que lo contiene («Informática - Secretaría»): el nombre no se repite en toda la base |
| Personas | Lo primero que tenga la fila de login, nº de empleado o código y correo: la persona que se reconoce por lo mismo o, si no hay, la única que lo tiene (con varias, es un error). Una fila con login es otra persona si ese login no está, aunque comparta el código o el correo. Sin ninguno de los tres (ni su ID) se crea, con un aviso: al volver a importarla solo se reconocerá por el ID que le pone la exportación |
| Aplicaciones | El nombre |
| Despliegues | La aplicación, la máquina, el entorno y la función |
| Licencias | El producto con el nº de contrato o referencia, sin mirar mayúsculas (vacío cuenta como uno más: no puede haber dos del mismo producto sin él) |
| Asignaciones de licencias | La licencia, la persona o la máquina y el Desde (la de ahora y otra que empieza más adelante son dos); y una que ya ha empezado y sigue (sin Hasta, o con Hasta más adelante), también si esa persona o máquina la tiene ahora aunque desde otro día. Dos de la misma licencia y la misma persona o máquina no empiezan el mismo día |
| Certificados | La huella SHA-256 o, sin ella, el nombre (CN) con la fecha de caducidad y el nº de serie (vacío cuenta como uno más), escritos como sea |
| Direcciones IP | La dirección, en su VRF |
| Puertos abiertos | La IP (en su VRF), el puerto y el protocolo. Lo que ya está no se toca, tampoco en «Altas y cambios», salvo en un resultado de escaneo (sin la columna Estado), que lo da por visto otra vez: ver [Puertos abiertos](escaner.md#puertos-abiertos) |
| Puertos | La máquina y el puerto. En «Altas y cambios», uno con un enlace o con MACs vistas no se pasa a otra máquina: se da de alta en la otra |
| Tabla de MACs de switch | El switch, el puerto, la MAC y la VLAN (también sin puerto o sin VLAN). La que ya está pone al día cuándo se vio, en los dos modos; su Fecha no se cambia celda a celda (ver [Puertos, tabla de MACs y enlaces](#puertos-tabla-de-macs-y-enlaces)) |
| Enlaces | Los dos equipos con sus puertos, en cualquier orden (A y B al revés es el mismo, también en «Altas y cambios»: no cambia de lado) |
| Resultado de escaneo | En la cola de equipos descubiertos: la MAC o, sin MAC, la IP (en su VRF). El que ya está se pone al día al importar, como visto otra vez |
| Las sacadas de un formulario | Lo que no se puede repetir en esa tabla: la red de un segmento (en su VRF), la primera dirección de un rango, la dirección de una MAC, el nombre de una sede, el de una ubicación en su sede y su «Dentro de»... |

No importan las mayúsculas ni la forma de escribir una MAC o una IP.

### Los errores más comunes

- **Falta (es obligatoria)**: una columna con `*` vacía.
- **«...» no es una fecha (dd/mm/aaaa)**, **no es un número**, **no es una MAC**, **no es Sí ni No**: el valor no
  tiene el formato de su columna.
- **No hay ningún usuario con el login...**, **no existe la ubicación...**, **no existe el clúster...**, **no existe
  la etiqueta...**: lo que nombra tiene que existir en el inventario (o crearse en otra hoja del mismo fichero, ver
  arriba).
- **... está retirada...**: una sede o una ubicación retiradas (o una ubicación de una sede retirada) no se pueden
  poner en lo nuevo; tampoco salen en las listas de la plantilla, como en el formulario. Lo que ya está en ellas sale
  como «Ya está».
- **La IP ... ya es de ...**: esa IP está registrada con otra máquina.
- **Repetida en el fichero**: el mismo nombre de máquina, MAC, nº de serie, nº de inventario, login, correo o IP en
  dos filas (o el mismo puerto, MAC vista o enlace, o un puerto en dos enlaces). La segunda es un error, para no
  crearlo dos veces (salvo si está en una hoja de después y lo completa: ver arriba).
- **Dice «…», y la lista filtrada desde la que se importa pone «…»**: la celda no es lo que fija la lista (ver
  [Desde una lista filtrada](#desde-una-lista-filtrada)).
- **No tienes permiso para...**: quien importa no puede dar de alta eso (ver
  [Permisos y cuentas](permisos-y-cuentas.md)).
- Además, cada fila pasa las mismas comprobaciones que el formulario de la web.

### Los avisos

En naranja, junto a una fila nueva, lo que se hará además de crearla. Por ejemplo:

- **Se creará el fabricante (el modelo o el proveedor)**: si no existen, se crean (con su permiso: sin él, es un
  error de la fila). El que crea una hoja de antes del mismo fichero no se avisa.
- **Se creará el proveedor**: también la empresa de una persona que no está en Catálogos → Proveedores (hace falta
  poder crear proveedores).
- **La IP (o la MAC) ya estaba registrada sin equipo: se le asigna**.
- **Ya estaba vista: se pone al día cuándo se vio** (en la tabla de MACs de un switch, junto a una fila que ya está).
  Con estos y con el de un equipo que ya está en la cola de equipos descubiertos (se pone al día como visto otra vez:
  ver [Equipos descubiertos](equipos-descubiertos.md#importar-un-resultado-de-escaneo)), en «Solo altas», son los
  únicos casos en que importar cambia algo que ya existía.
- **«Fabricante» sin modelo: el fabricante no se guarda**: en el inventario, el fabricante va con el modelo.
- **Ya tiene IP principal: no se cambia**.
- **La IP principal de X pasa a ser Y (la hoja de máquinas decía Z)**: en un mismo Excel, si la hoja de una máquina
  nueva le pone una IP y la hoja Direcciones IP marca otra como Principal, gana Direcciones IP.
- **«Conflicto de IP» lo pone y lo quita el escáner: se ignora**: ese estado no se importa. La IP nueva entra como
  Asignada y la que ya está no cambia, así que una lista de IPs exportada se vuelve a importar tal cual.

### Cambiar lo que ya está

En **Altas y cambios**, cada fila que ya está se compara celda a celda con lo que hay en el inventario, solo en las
columnas que trae la hoja:

- **Una celda vacía deja el dato como está**, también en las columnas obligatorias: se puede subir un fichero con
  solo las columnas que se quieren cambiar.
- **Para vaciar un dato, escribe `(borrar)`** en su celda. En una columna obligatoria (o en una que no puede quedarse
  vacía, como el estado), `(borrar)` es un error.
- **Lo que identifica la fila** (el nombre, el nº de serie, el nº de inventario...) se reconoce sin mirar las
  mayúsculas; si llega con otras, se guarda como viene y sale como cambio.
- **Una columna de nombres** (etiquetas, depende de...) es la lista entera: la fila se queda con esos, y `(borrar)`
  los quita todos.
- **Las columnas que solo añaden** nunca quitan nada: la **MAC** de una máquina se le añade a las que ya tiene (si es
  de otra máquina, es un error: muévela desde su ficha o desde la lista de MACs) y `(borrar)` no vale.
- Cada fila que cambia pasa las mismas comprobaciones que al editarla en la web, y pide el permiso de cambiar esa
  tabla. Una fila que no cambia nada sale «Ya está», aunque algo de lo que tiene hoy no se dejaría escribir así (lo
  que entró tal cual con el Excel de inventario: una VLAN 0, un color de tres cifras, una máquina en una sede
  retirada); si la fila cambia otra cosa, eso sí es un error, como en la web. Lo que la web solo corrige al guardar (un
  color en mayúsculas, el gris de uno vacío) tampoco cuenta como cambio si la celda dice lo mismo que ya tiene. Lo demás que una plantilla lleva a otras tablas (la IP, el usuario o el acceso de una máquina) no se cambia
  así: si dice otra cosa, se avisa; cámbialo en su ficha.
- Importar no borra filas del inventario, salvo [«Sobrescribir»](#el-excel-entero-en-una-instalación-con-datos-fusionar-o-sobrescribir).

### Importar, descargar los errores o descartar

- **Importar N filas nuevas (y M cambios)** crea las nuevas y, en «Altas y cambios», cambia las que cambian. Al
  sobrescribir, el botón es **Sobrescribir: borrar el inventario e importar…**, con su casilla de confirmación. Cada una
  va por separado: si una falla al guardarse, las demás siguen. Si el inventario ha cambiado desde que comprobaste el
  fichero y ya no sale lo mismo, no se importa nada y hay que volver a revisarlo.
- **Un Excel con más de una hoja de plantilla es todo o nada** ([importación
  global](#la-importación-global-y-el-orden-de-las-hojas)): si alguna fila tiene errores, no se deja importar (el
  botón lo dice y la revisión resume las filas con errores de cada hoja), y si una falla al crearse o al cambiarse, no
  se guarda ninguna.
- **Descargar las filas con errores** baja un Excel con esas filas tal como estaban y una columna «Errores» que dice
  por qué. Corrígelas allí y súbelo otra vez (la columna «Errores» no se lee). Si era todo o nada, no se ha importado
  ninguna: corrígelas en tu fichero y súbelo entero.
- **Descartar** olvida el fichero sin importar nada.

Después de importar, la página enseña cada alta y cada cambio (con lo que cambió) con su enlace, y cada error con su
motivo. Cada alta y cada cambio quedan en el [registro de cambios](historial.md) con tu usuario y el motivo
«Importación (nombre del fichero)». «Últimas importaciones», en la página de importar, dice quién subió qué y qué
pasó (todas, en [la lista de importaciones](#las-importaciones)). El fichero subido lleva datos personales: se borra al
importarlo o descartarlo, y el que nadie importa se descarta solo a los 30 días (lo hace la
[limpieza diaria](comprobacion-de-datos.md#la-limpieza-diaria)).

## Las importaciones

**Importaciones** (el botón de la página de importar, o «Todas» en «Últimas importaciones») es la lista de los
ficheros subidos: **cada uno ve los suyos; un superusuario, los de todos**. De cada uno, cuándo se subió y quién, su
**entidad** (la plantilla de sus hojas, por ejemplo «Sedes» o «Sobremesa», o «Varias» si son de más de una; las que
se subieron antes de que se apuntara, «Varias»), su modo, si fue **global** (todo o nada), su estado (sin importar,
importada o descartada) y, de las importadas, su resultado: cuántas altas, cambios, filas que completan lo nuevo, ya
estaban y con errores. Cada fichero enlaza a su revisión o a su resultado, con lo que cambió en cada fila.

- Se filtra por estado, modo, entidad, si fue global y, un superusuario, por quién la subió; «Buscar», por el nombre
  del fichero.
- **Exportar** baja en Excel o en CSV lo que se ve, con los filtros puestos: su número, el fichero, cuándo se subió y
  se importó (en la hora local), quién, la entidad y las hojas, el modo, si fue global, el estado, los números del
  resultado y si marcó «Usa VRF». Como mucho, las 100.000 más recientes (si hay más, el fichero y la página lo dicen:
  filtra para descargar el resto).

## Exportar

En cada lista, **Exportar** baja en Excel o en CSV lo que se ve, con los filtros puestos (todas las páginas, no solo la
primera).

![El botón Exportar de la lista de una categoría](img/exportar.png)

- **Las columnas y la hoja son las de su plantilla**: se puede retocar y volver a importar.
- **El CSV va separado por `;` y en UTF-8**, como lo abre Excel en español. El texto que empieza por `=`, `+`, `-` o
  `@` lleva un apóstrofo delante, para que Excel no lo tome por una fórmula; al importarlo se quita.
- **Los decimales del CSV, con el separador decimal de [Ajustes](ajustes.md#formato)**, y los importes como en la
  ficha, con la moneda: `1.250,50 €` (al importarlo se lee igual). El Excel lleva números.
- **Las fechas con hora, en la hora local**, la que se ve en la web; la hora que se repite al volver el horario de
  invierno, con su desfase detrás (`25/10/2026 02:30 +01:00`), para que vuelva igual al importarla.
- **Lo que no cabe en un Excel** (los caracteres de control, como el salto de línea manual de Word, pegado en unos
  comentarios) no va en el Excel: ese salto sale como un salto de línea y los demás se quitan. En el CSV va tal cual.
- Una máquina sale en una fila, con su primera MAC, su IP principal, su primer usuario y su primer acceso. Las demás
  están en sus páginas: MACs, Direcciones IP, Asignaciones a máquinas y Accesos.
- Lo que guarda el escáner (el histórico de respuestas, los avisos, los conflictos y la cobertura) no tiene plantilla:
  se baja desde sus páginas (ver [Descargar lo del escáner](escaner.md#descargar-lo-del-escáner)).

### Volver a importar lo exportado

Al importar lo exportado tal cual, **todo sale «Ya está»** (en los dos modos) y **las filas que añadas se crean**.
Sirve para añadir filas a una lista exportada o para llevar datos de una instalación a otra. Para cambiar en bloque lo
que ya está, retoca lo exportado y súbelo en **Altas y cambios**.

- Un Excel exportado se sube tal cual: su hoja dice la plantilla.
- Un CSV exportado se llama `<plantilla>_<fecha>.csv`: se reconoce solo por su nombre (si se lo cambias, elige su
  plantilla al subirlo, o súbelo desde el botón Importar de la misma lista, que ya la trae elegida).
- **Las máquinas, desde la opción de su categoría**. Lo que se exporta desde Todo el inventario → Equipos físicos o
  Máquinas virtuales, y desde Todos los periféricos, sale en una hoja que no es de ninguna plantilla («Máquinas»,
  «Periféricos») y no se puede volver a importar. Exporta cada categoría (o cada tipo de periférico) desde su opción
  del menú.

## El Excel de inventario: todo de una vez

El **Excel de inventario** lleva todo el inventario en un solo fichero: una hoja por lista, con las hojas y las columnas
de la [plantilla global](#las-plantillas), en el orden en que se importan. Lo saca `exporta_global` de una instalación,
o lo rellenas tú a partir de la plantilla global. Lo que se cambió al hacerlo va en los Comentarios de cada fila, con
una nota que acaba en «(migración)» (la lista la [Comprobación de datos](comprobacion-de-datos.md)). Es como se cargan
los datos en una instalación nueva y vacía: de una vez y **todo o nada**. Se carga por la línea de órdenes, en el
servidor, porque la página de importar admite como mucho 500 filas con datos y 5 MB por fichero; `importa_global` no
tiene ese límite de filas (sí el de 50 MB).

En la carpeta de la instalación (`/srv/inventario`), con el Excel al lado, primero sin guardar nada y luego de verdad:

```sh
sudo docker compose exec -T web python manage.py importa_global --simular /dev/stdin < inventario.xlsx
sudo docker compose exec -T web python manage.py importa_global /dev/stdin < inventario.xlsx
```

Con `--simular` lo comprueba y lo carga todo, y lo deshace al acabar. Si una fila no vale, dice la hoja, la fila y el
motivo («Hoja «Sedes», fila 7: ...») y no guarda nada: corrígela en el Excel y vuelve a probar. Cuando ya no da
errores, lánzalo sin `--simular`. Al acabar dice cuántas filas ha cargado de cada hoja: compáralas con las del Excel.
El Excel lleva datos personales: bórralo cuando ya no haga falta (`shred -u inventario.xlsx`).

Para sacarlo de una instalación (y llevar su inventario a otra nueva y vacía, o a una que ya tiene datos: abajo,
`--fusionar` y `--sobrescribir`), en su servidor:

```sh
sudo docker compose exec -T web sh -c 'python manage.py exporta_global /tmp/inventario.xlsx >&2 && cat /tmp/inventario.xlsx' > inventario.xlsx
```

- **exporta_global** escribe un Excel con las hojas y las columnas de la plantilla global, en su orden, cada una con
  todas sus filas; lo que está dentro de otra fila de su tabla (una ubicación, un departamento, una máquina virtual) va
  después de ella, y la renovación de un certificado, después del que sustituye. Lo que tiene su propia hoja (las
  MACs, las IPs, los usuarios y los accesos de las máquinas, los despliegues,
  las asignaciones de las licencias) va solo en ella. No van el historial, las notas, los ajustes, las cuentas de la
  aplicación, lo que guarda el escáner (los puertos abiertos sí, sin cuándo los vio) ni los perfiles de acceso (sus
  claves no salen de la instalación: en la nueva se crean a mano, también antes de importar, y exporta_global dice
  cuántos había). Los [equipos descubiertos](equipos-descubiertos.md#en-el-excel-de-todo-el-inventario) sí, con su
  revisión. Cada hoja lleva delante la columna ID y, si hay VRFs, van su hoja y sus columnas aunque «Usa VRF» esté sin
  marcar. Antes de escribirlo apaña, sin cambiar nada en la base, lo que la importación no podría distinguir, y lo
  dice (ver abajo). Si un texto no cabe en una celda de Excel (más de 32.767 caracteres, como unos comentarios
  enormes pegados de otro sitio), no exporta nada y dice dónde está: acórtalo en la aplicación (o pásalo a una nota)
  y vuelve a exportar; cortado, no volvería entero.
- **importa_global** comprueba cada fila como la página de importar, sin su límite de filas (sí con el de 50 MB), y
  es **todo o nada**: si alguna fila tiene errores, o falla al crearse, dice la hoja, la fila y el motivo, y no guarda
  nada. Crea cada fila nada más revisarla, así que las siguientes, también las de su hoja, encuentran lo que crean las
  anteriores (la ubicación de una máquina, la de dentro de otra, el segmento de un rango...); primero, las categorías
  de máquina y los campos personalizados, y al final, el host de una máquina virtual que va en una hoja de después. Lo
  que trae el Excel entra igual, aunque la web no lo deje escribir (una VLAN 0, un login con espacios, una
  persona sin login, lo retirado...): corrígelo luego en su ficha. Sin más, solo carga en una
  instalación sin datos (las categorías de máquina y los tipos de ubicación que trae toman lo del fichero), y no deja
  dos importaciones a la vez. La columna ID no la mira (en una instalación vacía, ningún ID es de una fila suya) y, si el Excel trae la
  hoja de los VRF, marca «Usa VRF» en Ajustes. Con `--simular` lo hace todo y lo deshace: no guarda nada.
- **En una instalación con datos** hay que elegir, como en la página de importar ([fusionar o
  sobrescribir](#el-excel-entero-en-una-instalación-con-datos-fusionar-o-sobrescribir)):
  - `--fusionar`: «Altas y cambios», todo o nada y sin los límites de la página; dice cada alta y cada cambio, con
    antes y después. Pruébalo antes con `--simular`, que lo dice todo sin guardar nada. Con un Excel sin los ID de
    esta instalación (el de otra), las personas sin login, código ni correo y los periféricos sin nº de serie ni de
    inventario se crean otra vez, y si otra hoja nombra a una de esas personas por su nombre (en «Asignaciones»), su
    fila da error y no se fusiona nada ([ver arriba](#el-excel-entero-en-una-instalación-con-datos-fusionar-o-sobrescribir)):
    para volver a cargar el de otra instalación, mejor `--sobrescribir`.
  - `--sobrescribir`: borra el inventario y carga el Excel en un solo paso (si algo falla, no borra nada), con la
    copia cifrada antes de guardar (si no se puede hacer, no sigue) y una confirmación: la pregunta, en un terminal,
    o `--confirmacion SOBRESCRIBIR` cuando el Excel llega por la entrada (`/dev/stdin`). Dice lo borrado y dónde
    está la copia. Con `--simular`, ni pregunta ni hace copia.

  ```sh
  sudo docker compose exec -T web python manage.py importa_global --fusionar --simular /dev/stdin < inventario.xlsx
  sudo docker compose exec -T web python manage.py importa_global --sobrescribir --confirmacion SOBRESCRIBIR /dev/stdin < inventario.xlsx
  ```
- **Lo que no vuelve igual**:
  - cuándo se dio de alta y se cambió cada fila; las máquinas quedan con origen «Importación»;
  - lo que vio el escáner en las IPs (cómo la vio y la MAC que respondió: su Última respuesta sí vuelve, al minuto) y
    los puertos abiertos, cuándo vio el SNMP cada puerto de red y cada enlace, la
    primera vez que se vio cada MAC vista (vuelve la última, de su Fecha, sin los segundos), de dónde llegaron (a
    mano, por plantilla, por SNMP o por LLDP/CDP) las MACs vistas y los enlaces (llegan como «Plantilla»), el origen
    del software de cada máquina y el de los certificados (vuelven «A mano»: los da de alta quien importa); una IP en
    «Conflicto de IP» entra igual, y el escáner la pasa a Revisar si no ve el conflicto (ver [Conflictos de
    IP](escaner.md#conflictos-de-ip));
  - de un equipo descubierto, los segundos de cuándo se vio y se revisó (van al minuto) y, si su cuenta no está en la
    nueva, quién lo revisó (queda en sus comentarios);
  - los espacios al principio y al final de un texto, y lo vacío o repetido en una lista (conexiones, otros nombres);
  - la clave de un campo personalizado al que se cambió el nombre: sale del nombre de ahora (sus valores siguen con
    él, pero cambian los enlaces que la llevan, como los de un filtro);
  - lo que apaña exporta_global, con lo de antes en los comentarios de cada fila: lo que solo cambia en mayúsculas,
    tildes o espacios (también el nombre de dos personas sin login, o la función de dos despliegues de la misma
    aplicación en la misma máquina y el mismo entorno), o lleva comas o puntos y comas donde las listas separan nombres
    (departamentos, máquinas, aplicaciones), la « / » de los niveles de la ruta de una ubicación o de un grupo de
    personas, o el « · » que separa la sede de la ruta en el nombre de una sede, lleva « (2)» detrás o « - » en vez
    del separador; un login o un nº de serie o de inventario repetidos se quedan en la fila más antigua (un correo
    puede repetirse cuando la persona tiene login: se reconoce por él); una IP principal que no es de su máquina no
    va; de dos certificados con el mismo nombre y la misma caducidad (solo cambia el nº de serie), si uno lo renueva
    otro, el más nuevo lleva « (2)»: «Sustituye a» no los distinguiría; y los caracteres de control, que no caben en
    un Excel (el salto de línea manual de Word, pegado en unos comentarios), se quitan: ese salto, como un salto de
    línea (en un texto de una línea, como un espacio).
