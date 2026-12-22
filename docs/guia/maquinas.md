# Máquinas

Los equipos físicos y las máquinas virtuales del inventario, en una sola tabla: Todo el inventario → Equipos físicos
o Máquinas virtuales, y cada categoría en su sección del menú (ver [Categorías y menú](categorias-y-menu.md)).

## El formulario

Al dar de alta o editar una máquina, lo primero es el **Tipo** de su categoría (De usuario, Servidor, Comunicaciones y
seguridad o Dispositivo: la sección del menú en la que sale): el desplegable **Categoría** enseña solo las de ese tipo, y cambia al cambiarlo
sin recargar la página; debajo, «Ver todas las categorías» las enseña todas. Vacío, salen todas, agrupadas por
sección. Al editar, y al pulsar «Añadir» en la lista de una categoría o con el filtro Tipo puesto, llega ya elegido. Al
guardar, una categoría de otro tipo no vale (salvo la que la máquina ya tenía). Si todas las demás máquinas de su
categoría (al menos tres) son del otro tipo (físicas o virtuales: una VDI física), se guarda igual, con un aviso.

Los datos van en estos bloques:

| Bloque | Qué lleva |
|---|---|
| Datos generales | Tipo, Categoría, Nombre, Física o virtual, Estado, Fecha de baja, Descripción, Criticidad, IP principal y Etiquetas |
| Quién | Responsable y Departamento |
| Dónde | Sede y Ubicación |
| Equipo | Modelo, nº de serie, nº de inventario, IMEI, IMEI 2, Proveedor, Fecha de compra y Fin de garantía (solo en las físicas) |
| Recursos | CPU, Memoria (GB), Disco (GB), Almacenamiento y Sistema operativo |
| Virtualización | Clúster y Alojada en (esta, solo en las virtuales) |
| Software | El software instalado, del catálogo |
| Administración | Usuario admin, Entrada en el gestor de contraseñas, Perfil de acceso y Excluir del descubrimiento |
| Comentarios | Lo que haga falta, y los campos personalizados detrás |

Lo que rellena el descubrimiento (el sistema operativo, el modelo, la CPU, la memoria...) se puede cambiar a mano.
Lo único que no se elige es el clúster de una virtual alojada: es el de su anfitrión.

### Crear lo que falta sin salir del formulario

Si lo que hay que elegir en un desplegable aún no existe (la ubicación, el responsable, el modelo...), el botón **+**
que tiene a su derecha lo crea sin salir de la página, al dar de alta o al editar: abre una ventana con el formulario de
alta de siempre y, al guardar, la ventana se cierra y lo nuevo queda elegido en el desplegable (en uno de varios, como
las etiquetas o el software, se suma a lo que ya estaba marcado). Debajo dice, en verde, «Se ha guardado «...».» y, si
hay algún aviso, en naranja. Lo que ya estaba escrito en el formulario no se pierde.

- La ventana llega rellena con lo que ya se sabe: la ubicación nueva, en la sede elegida; la categoría nueva, del tipo
  elegido; el anfitrión nuevo de «Alojada en», como equipo físico y de servidor.
- Lo nuevo tiene que poderse elegir en ese desplegable. Si no (un anfitrión sin una categoría de tipo Servidor, la
  máquina de un préstamo de una categoría que no se presta, la IP de un acceso sin máquina, algo retirado), la ventana
  lo dice arriba y no lo guarda: se corrige ahí mismo o se cancela.
- Si en la ventana se cambia lo que venía de la página (otra sede para la ubicación nueva, otro equipo para el puerto
  nuevo), lo nuevo no se elige, porque no casaría, y debajo dice por qué. Si en la página aún no había nada elegido
  (la sede), se pone lo de la ventana.
- Lo nuevo también se añade, sin elegir, a los demás desplegables del formulario que crean lo mismo: la persona creada
  desde «Responsable técnico» de una aplicación sale también en «Responsable funcional».
- Es igual en todos los formularios: una máquina desde el de una IP, una persona desde el de una licencia, un modelo
  desde el de un periférico...
- Solo sale a quien puede crear eso (ver [Los grupos](permisos-y-cuentas.md#los-grupos)): con «Uso diario», el de
  una persona o el de un modelo, pero no el de una ubicación o el de una categoría.
- Si falta algo o algo no vale, la ventana lo dice como el formulario de la página y no se cierra. «Cancelar», la X o
  Esc la cierran sin crear nada, y el desplegable se queda como estaba. Al pinchar fuera no se cierra.
- Dentro de la ventana no hay botones **+**: se crea una cosa cada vez. Si a lo nuevo le falta algo que tampoco existe
  (la sede de una ubicación nueva), se crea antes eso, con el **+** de su desplegable (el de la Sede) o en su página.
- No sale en la IP principal (son las IPs de la propia máquina, que se añaden desde su ficha), en «Sustituye a» de un
  certificado (es uno que ya existe) ni, al dar de alta un equipo descubierto, en el modelo (ahí ya están «Fabricante
  nuevo» y «Modelo nuevo»).

## La lista y sus filtros

La lista de máquinas no enseña las retiradas (ver [Las retiradas](#las-retiradas)). Arriba, en una línea, «Buscar»,
el botón **Búsqueda avanzada** (en el móvil, «Avanzada»: despliega los demás filtros; se abre solo si hay alguno puesto
y dice cuántos), **Columnas** (las que se ven, abajo) y **Exportar** lo que se ve, con la búsqueda y los filtros (ver
[Exportar](importar-y-exportar.md#exportar)). Debajo, la tabla compacta, una línea por máquina: lo que no cabe en su
columna acaba en «…» y se lee entero dejando el ratón encima; si no caben todas las columnas, la tabla se desplaza de
lado dentro de su tarjeta. Lo mismo en todas las listas y en las de las pestañas de las fichas.

Los filtros de opciones (Estado, Categoría, Modelo, Sede, Etiquetas...) dejan **marcar varias a la vez**: su
desplegable tiene una casilla por opción y no se cierra al marcar, y su botón dice lo marcado («Todos» sin ninguna, la
opción si es una, «Activa y 2 más» si son más). Salen las que tienen cualquiera de las marcadas, y «Sin modelo» (como
los demás «Sin …») se puede marcar junto con otras. Con muchas opciones, arriba hay una caja para buscar entre ellas:
solo enseña las que llevan lo escrito, no filtra la lista. Los de dos opciones («Física o virtual») y los de sí o no
siguen siendo de una: marcar las dos sería lo mismo que no marcar ninguna. Igual en todas las listas.

### Las columnas

**Columnas** abre un panel con una casilla por cada columna de la lista, en su orden: se marca o se desmarca y la tabla
cambia en el momento, sin perder la búsqueda, los filtros, el orden ni la página. La que lleva a su ficha (el nombre,
con su enlace; en las listas sin nombre, «Ver») sale siempre. **Restablecer** vuelve a las de la lista. Lo elegido se
guarda en el servidor para tu cuenta y para esa lista (en las máquinas y en los periféricos, cada opción del menú es una
lista: cada categoría, los equipos físicos, las virtuales y todas las máquinas; cada tipo de periférico y todos los
periféricos): lo ves igual en otro navegador y no cambia lo que ven los demás. La pestaña de una ficha con la lista de
otra tabla (las IPs de una máquina o de un segmento) usa lo elegido en esa lista. Lo mismo en todas las listas. Al
volver atrás con el navegador, la lista se vuelve a pedir entera: sale con las columnas que tienes guardadas, no con las
de antes.

La tabla solo pinta y lee lo que se ve: con pocas columnas, la página pide menos a la base de datos.

En las máquinas, además de las de siempre, se pueden elegir **Nº de serie**, **Nº de inventario**, **IMEI**,
**Fabricante** (el de su modelo), **Modelo** (con su fabricante delante, salvo si se ve la columna Fabricante),
**Sistema operativo / firmware** (con su versión: «FortiOS 7.4.11»), **MAC** (la primera, como en su ficha, y «+N»
si tiene más: todas al dejar el ratón encima), **Memoria**, **Disco**, **Visto por última vez**, **Perfil de acceso**
(su nombre), **Proveedor**, **Fecha de compra**, **Criticidad**, **Descripción**, **Origen del alta** y los campos
personalizados marcados «Columna en la lista». Las que no tienen sentido en una lista no se ofrecen (el anfitrión en
los equipos físicos, el modelo o la garantía en las virtuales, la fecha de baja si no salen las retiradas, los campos
personalizados de otra categoría en la de una categoría). Por defecto:

- todas las máquinas: las de siempre y la MAC;
- equipos físicos: también el modelo y el sistema operativo; máquinas virtuales: también el usuario admin y el
  sistema operativo;
- las categorías de **Comunicaciones y seguridad** (switches, routers, firewalls, wifi...): el inventario de
  firmware. El nombre, la IP principal, la MAC, el **fabricante**, el **modelo** (sin repetir el fabricante:
  «FortiGate 60F»), el **nº de serie**, el **firmware** con su versión exacta («FortiOS 7.4.11»), la **ubicación** y
  **Visto por última vez**, en ese orden (y detrás, los campos personalizados marcados «Columna en la lista»: los
  generales y los de esa categoría). Sin lo que no suele tener un equipo de red (responsable, departamento, clúster,
  anfitrión, CPU, memoria), la sede (va delante de su ubicación), la categoría (es la de la lista), el estado (sin
  filtros no salen los retirados) ni la garantía: el estado y la garantía se marcan en Columnas si hacen falta.
  Así, **Exportar → Lo que ves** en la lista de firewalls (o de switches...) es el inventario de firmware en un clic
  (ver [Exportar](importar-y-exportar.md#exportar)).

Los demás filtros no cambian de lista ni sus columnas: en todas las máquinas, con el filtro Tipo en «Comunicaciones y
seguridad», siguen las de todas las máquinas (y lo que elijas ahí vale para todas las máquinas).

El orden es el mismo en todas las listas de máquinas: primero el **nombre**, la **IP principal** y la **MAC** (en la
pantalla de un portátil se ven sin desplazar la tabla de lado) y detrás las demás. En las de **Comunicaciones y
seguridad**, justo detrás de la MAC, el fabricante, el modelo, el nº de serie y el firmware. Lo elegido
en Columnas dice qué columnas se ven, no en qué orden: salen siempre en el de la lista, el mismo para todas las
cuentas, y en ese orden van también en «Lo que ves» al exportar.

En los periféricos se pueden elegir también el modelo, su fabricante, el nº de inventario, el proveedor y la fecha de
compra, y cada tipo tiene lo suyo: en los monitores puedes ver el modelo y en las cámaras no, y elegir el tipo en
los filtros es ir a su lista (con sus columnas). En las IPs, la MAC vista sale por defecto.

«Buscar» mira el nombre, la descripción, los números de serie y de inventario, los IMEI, el usuario admin, el sistema
operativo (y su versión), el responsable, el modelo (y su part number), el fabricante del modelo, la categoría, el
proveedor, el departamento, la sede, la ubicación (su ruta y su sede), el clúster, el anfitrión, las etiquetas, sus IPs
(por el principio: «192.0.2») y sus MACs (un trozo, escrito como sea: «02:00:5e», «02-00-5E»; sin separadores, al menos
6 cifras). Con varias palabras, cada una tiene que estar en alguno de esos sitios: «globex 7010» encuentra las del modelo
GX-7010 del fabricante Globex. Da igual cómo se separe: «zentro gate», «zentro-gate» y «zentrogate» encuentran el
modelo «Zentro Gate 200F» (ver [Buscar](buscar.md)). Los comentarios no se miran.

También el **fabricante de sus MACs**: una palabra de al menos 4 letras que está en el nombre de un fabricante de la
lista de prefijos del IEEE (la del escáner, la misma que da el fabricante de la tarjeta; sin tildes ni mayúsculas, vale
un trozo) encuentra las máquinas con una MAC de cualquiera de sus prefijos, sin escribirlos uno a uno: «initech»
encuentra todas las que tienen una tarjeta de Initech, y «initech 40», las de esas con «40» en algún sitio. Vale con
los tres tamaños de prefijo de la lista (MA-L, MA-M y MA-S): una MAC es del fabricante de su prefijo más largo, como el
que enseña su ficha. Si la palabra sale en los nombres de demasiados fabricantes (más de 300 prefijos entre todos:
«systems», «technology»), no se busca por fabricante: solo en lo demás. Lo mismo en la lista de cada categoría, en el
buscador de arriba (las máquinas), en las listas de MACs, de MACs vistas y de equipos descubiertos (por su MAC) y en la
de IPs (por la MAC vista). El buscador de arriba encuentra las máquinas por todo lo que mira «Buscar» de la lista y,
además, por parecido en el nombre.

Sus filtros:

- **Tipo** (el de su categoría), **Física o virtual**, **Estado** (vacío: sin las retiradas; «Todas»: también ellas)
  y **Categoría**.
- **Fabricante** (el de su modelo: en el desplegable, los fabricantes que tienen algún modelo), **Modelo** y
  **Sistema operativo / firmware** (con su versión: «FortiOS 7.4.11»; en orden por ella, la 7.4.8 antes que la
  7.4.11, como al ordenar la lista por esa columna). En estos dos salen los que tiene alguna máquina, el modelo con su
  fabricante delante, y con fabricantes marcados, solo los de sus máquinas: al desmarcar un fabricante, los modelos y
  los sistemas marcados que no son de ninguno de los que quedan se desmarcan. En la lista de una categoría, los tres
  solo con lo de sus máquinas (en la de firewalls, los fabricantes, los modelos y el firmware de los firewalls). **Sin
  modelo** y **Sin sistema operativo** (en las listas de Comunicaciones y seguridad, **Sin firmware**) dan las que no
  lo tienen: con un Fabricante, las suyas a las que les falta el firmware.
- **Sede**: la suya o, si está vacía, la de su ubicación o la de su anfitrión (ver [Virtuales, clústeres y
  sede](#virtuales-clústeres-y-sede)). **Sede del usuario**: donde trabaja su responsable, aunque la máquina esté en
  otra.
- **Sin responsable**, **Departamento** (con su ruta), **Proveedor**, **Criticidad**, **Garantía** (caduca pronto,
  vencida, vigente o sin fecha), **Clúster**, **Etiquetas**, **Sin IP principal** y **Ubicación**.

Todos se combinan entre sí y con «Buscar», cuentan en el número de «Búsqueda avanzada» y van en «Exportar» (las dos
formas). Desde otras fichas se llega a la lista con un filtro ya puesto: las máquinas de una persona, de un perfil de
acceso o alojadas en un anfitrión salen con una etiqueta arriba, con una X para quitarlo; las de un grupo, un
proveedor, un modelo o un sistema operativo, con él marcado en su desplegable. Con uno de esos filtros puestos,
«Añadir» abre el alta con ese dato ya rellenado (con «Sin modelo» o «Sin firmware», no, ni con varias opciones
marcadas en ese filtro: no hay una que poner). Un enlace guardado a algo que ya se borró no enseña ninguna, y lo dice
arriba, con su X para quitarlo: «Modelo: 74 (no existe)» (en cualquier lista, igual).

## La ficha

- **Arriba**, debajo del nombre: si es física o virtual, su categoría, su IP principal, dónde está alojada y, en
  los equipos que se ven en la red, a qué switch y puerto está conectada. A la derecha, junto a Editar, el botón
  **Conectar** (ver [Conectar con la máquina](#conectar-con-la-máquina)).
- **A la izquierda**: la tarjeta **Responsable** (la persona, con su departamento y su sede, el departamento de la
  máquina, el usuario admin y la entrada del gestor de contraseñas); **Datos** (con el tipo de su categoría, la sede
  y de dónde sale, el visto por última vez y el fin de garantía con su aviso y el botón «Comprobar garantía»); los
  Comentarios, y el **Software** instalado, con el aviso de lo que ya no tiene soporte para quien ve el catálogo de
  software.
- **A la derecha**: arriba, los avisos del escáner sin revisar de sus IPs y sus MACs; después, sus Accesos, las
  Aplicaciones desplegadas en ella (con si responde), sus IPs, sus MACs, las máquinas alojadas en ella y lo
  Relacionado.
- **Pestañas**: IPs, MACs, Puertos abiertos, Licencias, Certificados (si tiene alguno) y, en los equipos de red,
  Puertos, MACs vistas y Enlaces; al final, el Historial.

Cada tarjeta enseña sus botones (añadir un acceso, una IP, una MAC, software...) solo a quien puede hacerlo.

## El nombre, el nº de inventario y el nº de serie

- **El nombre** no se repite entre las máquinas que no están retiradas, aunque cambien las mayúsculas («PC-1» y
  «pc-1» son la misma), y se guarda sin espacios a los lados. El de una retirada se puede volver a usar: una máquina
  nueva puede llamarse como una retirada, y dos retiradas pueden llamarse igual. Lo que no se puede es volver a
  activar una retirada si otra que no lo está ya tiene su nombre: el formulario dice cuál, para cambiar el de una de
  las dos.
- **El nº de inventario**, cuando tiene valor, tampoco se repite, aunque cambien las mayúsculas: ni en otra máquina
  ni en un periférico. El formulario y la importación dicen de quién es.
- **El nº de serie**, cuando tiene valor, no se repite entre los equipos físicos, aunque cambien las mayúsculas;
  tampoco con uno retirado, porque es el mismo equipo: si vuelve a usarse, se cambia esa máquina en vez de dar de
  alta otra. El formulario y la importación dicen de cuál es. En las máquinas virtuales se puede repetir (hay
  sistemas de virtualización que ponen a todas el de su anfitrión). Se guarda sin espacios a los lados, y uno de
  relleno («N/A», «-», «S/N», «Sin serie», «To be filled by O.E.M.», «0000000», los de menos de 4 letras o
  cifras...) se guarda vacío.

Estas reglas están en la propia base de datos (índices únicos), no solo en el formulario: valen también si dos
personas guardan a la vez, para la importación y para el escáner.

Al actualizar el inventario, lo que ya repetía alguna de estas cosas se arregla solo, con lo de antes en los
Comentarios y el cambio en el historial, de la mano de «Migración» (salen en la [comprobación de
datos](comprobacion-de-datos.md) hasta que se borra la nota):

- la máquina sin retirar que se llamaba como otra más antigua (la dada de alta antes) lleva « (2)», « (3)»...
  detrás («Se llamaba «pc-1»: otra máquina sin retirar tenía el mismo nombre, aunque fuera con otras mayúsculas
  (migración).»); las retiradas se quedan como estaban;
- un nº de inventario repetido entre máquinas se lo queda la más antigua, y a las demás se les quita («Nº de
  inventario «INV-0042» quitado: lo tiene también «pc-1» (migración).»);
- uno que tiene también un periférico se lo queda el que se dio de alta antes (si fue a la vez, la máquina), y se le
  quita al otro, con la misma nota;
- un nº de serie repetido entre equipos físicos se lo queda el que no está retirado y, entre ellos, el más antiguo, y
  a los demás se les quita («Tenía nº de serie «SN-0042», el de «pc-1» (migración).»). Los de relleno se vacían, sin
  nota (lo de antes queda en el historial).

## Responsable y departamento

- **Responsable**: la persona que responde de la máquina, normalmente quien la usa. Su departamento (sus grupos) y su
  sede salen de la persona, en la tarjeta «Responsable» de la ficha, junto al usuario admin. En el formulario no se
  ofrecen las personas que ya no están. Los cambios de responsable quedan en el historial.
- **Departamento**: el grupo de personas responsable si es de uso compartido (los PCs de un aula, una impresora de
  planta), además de la persona o en vez de ella. Sale con su ruta («Informática / Sistemas»).
- En la lista, la columna Responsable enseña su login (con su nombre al pasar por encima) y la de Departamento, su
  ruta. Filtros: **Sin responsable** y **Sede del usuario** (dónde trabaja su responsable, aunque la máquina esté en
  otra sede). «Buscar» mira también el login, el código, el correo y el nombre del responsable. La tarjeta
  «Relacionado» de la ficha de una persona («Máquinas (a su cargo)») y de un grupo («Máquinas (del departamento)»)
  abre la lista con las suyas, también las retiradas.

Al actualizar el inventario, el responsable de cada máquina sale de sus asignaciones de rol «Usuario» (sin mirar
mayúsculas): la Principal y, si hay varias, la más antigua; sin Principal, la más antigua que no sea Inactiva. Una
Inactiva nunca pasa a responsable. Las demás personas con ese rol quedan dichas en sus Comentarios («Otras personas
con el rol Usuario: ana.lopez (Secundaria).»), de la mano de «Migración». Su historial no enseña el cambio: todas
sus fotos llevan ya ese responsable. El departamento queda vacío.

Después ya no hay asignaciones de personas a máquinas ni roles de contacto: las de los demás roles (Administrador,
Técnico de soporte…) se borran, y las personas y las máquinas se quedan. Lo que se escribió en cada asignación pasa a
su máquina, con «(De la asignación de «login» como «Rol») » delante: sus comentarios, al final de los de la máquina
(de la mano de «Migración»), y sus notas, a la pestaña Historial de la máquina, con su autor y su fecha. Las notas
de un rol se quedan sin objeto: las trae la descarga de notas del [Registro de cambios](historial.md) a la
administración, con la tabla («personas.rolcontacto») y el ID que tenían.

La ficha de una persona enseña, en la tarjeta **Máquinas**, las que tiene a su cargo (sin las retiradas), con
**Añadir máquina**, que abre el alta con ella de responsable; su pestaña Máquinas abre la lista con todas las suyas,
también las retiradas.

## Compra, garantía, proveedor e IMEI

- **Proveedor**: quién la vendió o la mantiene (para la garantía), del catálogo de proveedores. Su ficha la cuenta en
  «Relacionado» («Máquinas»), y la lista tiene el filtro **Proveedor**. Mientras alguna máquina lo use, el proveedor
  no se puede borrar.
- **Fin de garantía**: en la ficha y en la lista avisa con «caduca pronto» cuando le quedan los [días de
  aviso](ajustes.md) de Ajustes o menos, y con «vencida» cuando ya pasó. No puede ser anterior a la fecha de compra.
  El filtro **Garantía** separa las que caducan pronto, las vencidas, las que están en garantía y las que no tienen
  fecha de fin.
- **Comprobar garantía**: si su fabricante tiene «URL de garantía» (Catálogos → Fabricantes) y la máquina tiene nº de
  serie, la ficha trae este botón junto al fin de garantía: abre en otra pestaña la página del fabricante con su nº
  de serie.
- **IMEI** e **IMEI 2** (móviles y tablets, el segundo en los de dos SIM): 15 cifras con su dígito de control; se
  pueden escribir con espacios, guiones o puntos, y se guardan sin ellos. Ninguno puede ser el IMEI ni el IMEI 2 de
  otra máquina. «Buscar» y el buscador de arriba los encuentran, también escritos a trozos.
- **Criticidad**: lo importante que es para la organización; la lista tiene su filtro.

## Credenciales

- **Usuario admin**: la cuenta de administrador local, nunca la contraseña.
- **Entrada en el gestor de contraseñas**: dónde están sus credenciales (la ruta o el título de la entrada), nunca la
  contraseña. Sale al pie de la tarjeta «Responsable» de la ficha.

La casilla «Credenciales admin OK» ya no existe. Al actualizar el inventario, las máquinas que la tenían marcada lo
dicen en sus Comentarios («Credenciales de administrador comprobadas: tenía marcada la casilla «Credenciales admin
OK», que ya no existe.»), de la mano de «Migración»; las demás no cambian.

## Origen del alta

Cómo entró en el inventario: Manual, Importación o Descubrimiento (aprobada). No se cambia a mano. Al exportar sale
como columna gris; la página de importar no la lee (lo que da de alta queda como Importación), y `importa_global` sí:
al pasar el inventario a otra instalación, cada máquina conserva el suyo.

## CPU, memoria y disco

Los mismos para físicas y virtuales, en el bloque **Recursos** del formulario:

- **CPU**: núcleos o vCPU, con decimales si hace falta (2,5).
- **Memoria (GB)** y **Disco (GB)**: en GB, con decimales. Se guardan en MB: los GB se multiplican por 1024 y se
  redondean al MB. La ficha y la lista los enseñan en GB («12,5 GB»), con el separador decimal de
  [Ajustes](ajustes.md#formato). Lo que hay en el disco (volúmenes, RAID) va en Almacenamiento.

Al actualizar el inventario, la RAM y el disco que tenían en GB las físicas y la memoria y el disco en MB de las
virtuales pasan a esta sola forma, sin perder nada: cada máquina se queda con el del campo de su tipo (en una física,
la RAM y el disco en GB; en una virtual, la memoria y el disco en MB) y, si solo tenía el otro, con ese. Si tenía los
dos y no coincidían, el que no se queda va a sus Comentarios («Memoria: tenía también Memoria (MB) 8192, que no
coincidía con su RAM (GB) 16; se queda RAM (GB) (migración).»), con el cambio en su historial, de la mano de
«Migración». Salen en la [comprobación de datos](comprobacion-de-datos.md) hasta que se borra la nota. Las vCPU
pasan a la CPU tal cual.

## El sistema operativo

El sistema operativo (o el firmware de un equipo de red) se elige del catálogo de Catálogos → Sistemas operativos (ver
[Categorías y menú](categorias-y-menu.md#sistemas-operativos)), y se puede cambiar a mano también cuando lo propuso el
descubrimiento. La lista y la ficha lo enseñan con el logo de su marca (Windows, Debian, Ubuntu...) o, si no, el de su
familia; **Buscar** encuentra las máquinas por su nombre, y la ficha del sistema dice en «Relacionado» cuántas lo
tienen (también las retiradas), con el enlace a la lista. Un sistema que tiene máquinas no se puede borrar.

- **Al importar**, la columna «Sistema operativo» (la antigua «Versión (firmware)») se lee por su nombre o por uno de
  sus «Textos que lo identifican», sin mirar mayúsculas, tildes ni signos («debian gnu/linux 13» es «Debian 13» si
  tiene ese texto). Tiene que existir: no se crea de pasada, porque su familia es obligatoria. Créalo antes en el
  catálogo, añade ese texto a uno o ponlo en la hoja «Sistemas operativos» del mismo fichero, que va antes. Al
  exportar sale su nombre.
- **Al dar de alta un equipo descubierto**, el formulario lleva el del catálogo que casa con lo detectado; si no casa
  con ninguno, va vacío y se elige a mano (y conviene añadir ese texto al sistema que corresponda).

Al actualizar el inventario, el sistema operativo que cada máquina tenía escrito pasa al catálogo sin perder ninguno:

- se crea un sistema por cada texto distinto de las máquinas y de su historial (para que el historial siga diciendo
  cuál era); los que solo cambian en mayúsculas, tildes, espacios o signos («Windows 10 Pro», «windows 10 pro» y
  «Wíndows 10 Pro») se juntan en uno, con la forma más usada como nombre y las demás en sus textos;
- si ya había uno en el catálogo con ese nombre o ese texto, se aprovecha;
- su familia sale de sus palabras (windows; esxi, vmware, proxmox o xcp; android; ios o ipados; macos; freebsd o
  solaris; debian, ubuntu, linux, red hat, rocky, centos, suse, alma o fedora; firmware) y, si no hay ninguna, Otro:
  revísala en el catálogo. No lleva fabricante;
- los crea «Migración» (sale en su historial), y la máquina y su historial apuntan al suyo sin que salga un cambio
  que nadie hizo.

## El software

El software de una máquina es el del catálogo de Aplicaciones → Software («Tomcat 9.0.85»: su nombre y su versión). En
el formulario se marca lo que apunta una persona, entre lo del catálogo escrito a mano: lo que se marca queda «A
mano», desde hoy, y lo que se desmarca se quita de su software instalado; lo que ya tenía se queda como estaba. Lo que
apuntó la [lectura SNMP](snmp.md#el-software-instalado-de-los-servidores) («Automático») o una
[auditoría](importar-y-exportar.md#el-software-de-una-auditoría) («Auditoría») ni sale marcado ni se quita al
guardar: en un servidor son cientos. Para apuntar a mano uno que dio de alta la lectura o una auditoría, ábrelo en el
catálogo y usa **+ Máquina** en «Instalado en». Cada alta y cada baja salen en el historial de su software instalado.
Marcar y desmarcar piden los permisos de añadir y de quitar software instalado (como su lista y la importación): en
un grupo hecho a mano sin ninguno de los dos, el campo sale sin poder tocarlo; con uno solo, al guardar solo se hace
eso.

El software de un servidor llega solo de dos sitios: la lectura SNMP, si tiene agente SNMP, y el fichero de una
auditoría, si no lo tiene (ver [SNMP o auditoría](snmp.md#snmp-o-auditoría)). La auditoría se importa en
**Administración → Software de la auditoría**: en cada máquina que trae, lo de la auditoría anterior que ya no está se
quita y lo nuevo se apunta desde el día de la auditoría; lo apuntado a mano, importado o por la lectura SNMP no se
toca.

La ficha lleva la tarjeta **Software**, con cuántos tiene, el origen de cada uno y desde cuándo está, primero lo que ya
no tiene soporte del fabricante (lo que lleva más tiempo sin él). Enseña como mucho 20: con más, solo los del catálogo
escritos a mano, el pie dice cuáles salen y **Ver la lista** abre la de su software instalado, con todos. Quien puede
ver el catálogo de software ve además, dentro de la tarjeta, el aviso «Software sin soporte del fabricante» y los
enlaces a su ficha. La ficha de cada software dice en «Relacionado» cuántas máquinas lo tienen, con el enlace a la
lista.

- **Al importar**, la columna «Software» de la hoja «Máquinas» lleva los suyos separados por comas, escritos como se
  ven en la web («Tomcat 9.0.85, PostgreSQL 17»), o solo por su nombre si no hay dos versiones de él. Tienen que
  estar en el catálogo: uno que no está, o un nombre que puede ser varios, es un error de la celda, con las opciones.
  **Solo añade**: en una máquina que ya está, se le añade lo que no tiene (con origen «Importación») y nunca se quita
  nada («(borrar)» no vale: se quita en su ficha o en Software instalado). Para dar de alta software que aún no está
  en el catálogo, la hoja «Software instalado» (Máquina, Software y Versión) lo crea.
- **Al exportar** sale igual, sin lo que dio de alta la lectura SNMP o una auditoría (está entero en la hoja «Software
  instalado»), y
  vuelve como «Ya está». En el Excel global va vacía: el software de cada máquina viaja en la hoja «Software
  instalado», con su origen y desde cuándo.

Al actualizar el inventario, el software que cada máquina tenía apuntado como texto no se puede partir con seguridad
en entradas del catálogo: va entero a sus Comentarios («Software apuntado como texto, que ya no existe (pásalo al
catálogo de software): IIS 10, .NET Framework 4.8 (migración).»), con el cambio en su historial, de la mano de
«Migración». Si su historial decía antes otro texto, también va («Antes, ese texto había dicho: «…» (migración).»).
No se crea nada en el catálogo. Salen en la [comprobación de datos](comprobacion-de-datos.md) hasta que se pasan al
catálogo y se borra la nota.

## Virtuales, clústeres y sede

- **Alojada en**: una máquina virtual se aloja en un equipo físico de una categoría de tipo Servidor (normalmente un
  hipervisor). El desplegable solo ofrece esos, y la importación no deja otro. Una que ya estaba alojada en otra cosa
  se puede seguir editando, y sale en la [comprobación de datos](comprobacion-de-datos.md).
- **El clúster de una virtual alojada es el de su anfitrión**: se pone solo al guardarla, el formulario no lo ofrece, y
  cambia con el del anfitrión (cada una, con su historial). Una virtual sin anfitrión (en la nube) lo elige. Si la hoja
  «Máquinas» trae otro, avisa y pone el del anfitrión.
- **La sede**: la suya o, si está vacía, la de su ubicación, la de su anfitrión o la de la ubicación de su anfitrión.
  No se guarda: se calcula. La columna y el filtro «Sede» de la lista usan la calculada (las virtuales salen en la sede
  de su anfitrión), y la ficha dice de dónde sale («Sede central (la de su anfitrión)»). Las virtuales también tienen
  Sede en el formulario, por si no tienen anfitrión.
- **El tipo** (de usuario, servidor, comunicaciones y seguridad o dispositivo) es el de su categoría: sale en la ficha, en la lista (columna y
  filtro «Tipo») y, al exportar, en la columna «Tipo de categoría», que no se importa.
- **El perfil de acceso** dice con qué se lee la máquina por SNMP (o por API): sus claves están en el perfil (ver
  [SNMP](snmp.md#perfiles-de-acceso)). Los clústeres también llevan el suyo, y sus etiquetas. Solo lo pone, lo cambia
  o lo quita la administración (a los demás les sale sin poder tocarlo), y si su IP principal o su nombre cambian sin
  ella, no se le manda nada hasta que lo confirma ([Quién decide adónde van las
  claves](snmp.md#quién-decide-adónde-van-las-claves)).

Al actualizar el inventario, la virtual alojada cuyo clúster no era el de su anfitrión pasa al de su anfitrión, con lo
de antes en sus Comentarios («Su clúster era «Proxmox Planta»: ahora es el de su anfitrión «esx-cpd», «VMware CPD»
(migración).») y el cambio en su historial, de la mano de «Migración». La que no tenía clúster toma el de su anfitrión.
Lo demás que lista la comprobación de datos (una virtual alojada en otra virtual, un equipo físico con clúster que no
es un servidor, una ubicación de otra sede) no se cambia: no se sabe cuál de las dos cosas está mal.

## MACs, IP principal y accesos

- **Las MACs**: una máquina puede tener varias (cada tarjeta, la del iLO...). En la lista de MACs, en su ficha y en la
  de la máquina sale el **fabricante de la tarjeta**, que se saca de los primeros dígitos de la MAC (la lista de
  fabricantes del escáner) y, si casa con uno del catálogo (por su nombre o sus «Textos que lo identifican»), enlaza a
  él. Se calcula: no se escribe ni se importa. Una MAC se mueve a otra máquina desde su ficha o desde la lista de MACs
  (en la plantilla de MACs, la columna Máquina la mueve; `(borrar)` la deja suelta).
- **La IP principal** es la que sale en la lista y en la ficha. En la hoja «Máquinas» se cambia con su columna (ver
  [La hoja «Máquinas»](importar-y-exportar.md#la-hoja-máquinas)).
- **Los accesos** (su web, su SSH, su iDRAC...): en el formulario de un acceso, el desplegable IP solo enseña las IPs
  de la máquina elegida, y cambia al cambiarla.

## Conectar con la máquina

El botón **Conectar**, arriba a la derecha de la ficha, abre una sesión con la máquina con un clic: el escritorio
remoto, SSH o su página web. La flecha de al lado enseña todas las formas que tiene, y los comandos para copiar y
pegar. **La contraseña nunca va en el botón**: la pide el programa al conectar (las credenciales, en el gestor de
contraseñas).

- **Escritorio remoto (RDP)**: el navegador baja un fichero `.rdp` con el nombre de la máquina. Ábrelo (en las
  descargas del navegador) y Windows abre «Conexión a Escritorio remoto», que pide el usuario y la contraseña. El
  fichero solo lleva el equipo (y el usuario, si el acceso lo dice), así que Windows avisa de que no está firmado:
  es normal, dale a Conectar. También vale copiar `mstsc /v:192.0.2.10` y pegarlo en Windows + R.
- **SSH**: un enlace `ssh://` que abre el programa de SSH que el equipo tenga para esos enlaces. Si no abre nada,
  copia el comando (`ssh admin@192.0.2.10`) y pégalo en una terminal.
- **Su web**: la de un acceso web o de gestión (iDRAC / iLO / IPMI), en otra pestaña.

**De dónde sale.** Primero, de sus **accesos** (la tarjeta Accesos): un acceso RDP o SSH cuya dirección sea solo el
equipo, con su puerto y su usuario si hace falta (`192.0.2.10`, `rdp://192.0.2.10:3390`, `DOMINIO\usuario@srv-web`,
`ssh://admin@srv-web:2222`), y los accesos con una dirección web. En la tarjeta Accesos, la dirección de un acceso
RDP o SSH es un enlace que conecta. Una dirección con espacios, rutas u otro protocolo no se ofrece: se queda como
texto para copiar.

Si no tiene un acceso de ese tipo, sale de su **IP principal**:

- escritorio remoto si su sistema operativo es un Windows o el escáner ve abierto el puerto 3389;
- SSH si es un Linux, un Unix o un hipervisor, si es de comunicaciones y seguridad, o si el escáner ve abierto el
  puerto 22;
- su web si el escáner ve abierto el puerto 443 (`https://`) o el 80 (`http://`);
- sin sistema operativo ni puertos abiertos, por su categoría: a un equipo de usuario, escritorio remoto; a un
  servidor, las dos. Si ya tiene un acceso de escritorio remoto o SSH apuntado, esto no se adivina: el acceso dice
  cómo se entra.

El botón es el escritorio remoto si lo hay; si no, SSH; si no, la web. Sin IP principal ni accesos (una impresora sin
puertos abiertos, por ejemplo), o si está retirada, no sale: de una retirada, ni con sus accesos ni con su IP
principal (pueden ser ya de otro equipo), y su `.rdp` tampoco se descarga. Lo ve quien ve la máquina; el `.rdp` de
un acceso, quien ve los accesos.

## Los estados

Cada máquina está en uno de estos cuatro estados. Vacío al crearla: **Activa**.

| Estado | Quién lo pone |
|---|---|
| **Activa** | Al crearla. El escáner la vuelve a poner cuando una Apagada responde otra vez, aunque la apagara una persona |
| **Apagada** | El escáner, sola, cuando deja de responder; también una persona |
| **Averiada** | Solo una persona: el escáner no la toca |
| **Retirada** | Solo una persona: el escáner no la toca |

El escáner solo pasa de Activa a Apagada y de vuelta las máquinas que están en uno de esos dos estados y no tienen
marcado «Excluir del descubrimiento»; las averiadas y las retiradas se quedan como estén.

## Las retiradas

Una máquina que ya no está en servicio no se borra: se pasa a **Retirada**, y su historial, sus notas y lo que la
nombra (sus licencias, sus despliegues...) se quedan.

- **No sale en la lista** de máquinas, ni en las de cada categoría del menú, salvo con el filtro **Estado**: con
  «Retirada» marcada salen ellas (y las de los demás estados marcados), y con «Todas», todas. La tarjeta
  «Relacionado» de otra ficha (una sede, un modelo, un clúster...) las cuenta todas, y su enlace abre la lista con
  «Todas».
- **No se ofrece en los desplegables de lo nuevo**: «Alojada en», la máquina de una MAC, de un acceso, de una IP o de
  un despliegue, el servidor DHCP de un rango, los equipos de un puerto o de un enlace... Tampoco sale en las listas
  de las plantillas de importar. Lo que ya apunta a una retirada la sigue teniendo: su formulario la ofrece, con un
  aviso, para que se pueda cambiar.
- El buscador de arriba también la encuentra.

## Fecha de baja

- Se pone sola (hoy) al pasar a Retirada una máquina que ya estaba en el inventario, si está vacía; si ya tenía una,
  se respeta.
- Al salir de Retirada se vacía: el historial guarda la de antes.
- Lo que se da de alta ya retirado (a mano o al importar) entra con la fecha que traiga, o sin ella.
- Está en el formulario, en la ficha y en las plantillas («Fecha de baja»), y en la lista sale como columna cuando en
  el filtro Estado está marcada «Retirada» o «Todas».

## Visto por última vez

La última vez que el descubrimiento vio viva la máquina: por cualquiera de sus IPs o MACs, el SNMP o el hipervisor.
Lo pone el escáner; no se cambia a mano, no se importa y no sale en el historial (cambia cada pocos minutos). Mientras
el escáner no lo ha apuntado, se ve la última respuesta de sus IPs.

- En la lista es una columna que se ordena: las vistas hace menos, primero, y las que nunca se han visto, al final.
- En la ficha va en Datos, con la fecha y la hora y «hace…».
- Al exportar sale como la columna gris «Visto por última vez», en la hora de aquí; la importación no la lee.

## Los estados que ya no existen

Planificada, En preparación, En almacén, Pausada y Retirándose ya no existen. Al actualizar el inventario, las
máquinas que estaban en uno de ellos pasan a **Activa**, con el que tenían en sus Comentarios («Su estado era «En
almacén», que ya no existe: pasa a Activa (migración).») y el cambio en su historial, de la mano de «Migración».
Ninguna pasa a Retirada sola: esa la decide una persona. Salen en la [comprobación de
datos](comprobacion-de-datos.md) hasta que se borra la nota: revísalas (una que estaba en el almacén o retirándose
quizá deba pasar a Retirada o a Apagada) y borra la nota.

## Lo que cambia al actualizar

Al actualizar la aplicación sobre un inventario que ya está en marcha, las máquinas se ponen al
día solas, sin perder nada. Lo que cambia queda en sus Comentarios (lo que lleva «(migración)» sale en la
[comprobación de datos](comprobacion-de-datos.md) hasta que se borra la nota) y en su historial, de la mano de
«Migración»:

- **Estados**: los que ya no existen pasan a Activa (ver [Los estados que ya no existen](#los-estados-que-ya-no-existen)).
- **Nombres e inventarios repetidos**: « (2)» en el nombre o el nº de inventario quitado, con lo que tenía (ver [El
  nombre, el nº de inventario y el nº de serie](#el-nombre-el-nº-de-inventario-y-el-nº-de-serie)). Lo mismo en
  fabricantes, modelos y categorías que solo cambiaban en mayúsculas.
- **Memoria y disco**: en una sola forma, en MB; si había dos valores distintos, el otro va a Comentarios (ver [CPU,
  memoria y disco](#cpu-memoria-y-disco)).
- **Sistema operativo**: el texto pasa a una entrada del catálogo, una por cada sistema distinto (ver [El sistema
  operativo](#el-sistema-operativo)). Revisa las de familia «Otro».
- **Responsable**: la persona que tenía la máquina como usuaria (la principal o, si no, la más antigua que no estaba
  inactiva); las demás usuarias quedan dichas en Comentarios. Las asignaciones de otros papeles (administrador,
  técnico...) se borran: lo que tenían escrito pasa a la máquina (ver [Responsable y
  departamento](#responsable-y-departamento)).
- **Software** apuntado como texto y **credenciales comprobadas**: a Comentarios (ver [El software](#el-software) y
  [Credenciales](#credenciales)). El software no se pasa solo al catálogo: hazlo a mano con la lista de la
  comprobación de datos.
- **Clúster de las virtuales**: el de su anfitrión (ver [Virtuales, clústeres y sede](#virtuales-clústeres-y-sede)).
  Las virtuales alojadas en algo que no es un servidor físico, las físicas con clúster que no son de tipo Servidor y
  las máquinas con una ubicación de otra sede no se cambian: salen en la comprobación de datos para revisarlas.
