# Categorías y menú

Las máquinas (físicas y virtuales, todas en una tabla) se clasifican por **categorías**, y cada organización tiene las
suyas: Portátil, VDI, Hipervisor, Switch, Cámara IP... Se cambian en Catálogos → Categorías de máquina, sin tocar el
código.

![Las categorías de máquina, con la sección «Máquinas de usuario» del menú desplegada](img/categorias.png)

## Qué hace cada categoría

- **Sale en el menú**, como una opción, bajo la sección de su tipo:

  | Tipo | Sección del menú |
  |---|---|
  | De usuario | Máquinas de usuario |
  | Servidor | Servidores |
  | Comunicaciones y seguridad | Comunicaciones y seguridad |
  | Dispositivo | Dispositivos |

  Comunicaciones y seguridad es la de los equipos de red y de seguridad (switches, routers, firewalls, puntos de
  acceso wifi, WAF...); Dispositivos, la del resto (impresoras, NAS, SAI, cámaras IP, teléfonos IP...).

  Las opciones van por orden alfabético y cada una lleva a la lista de las máquinas de esa categoría. «Añadir», desde
  esa lista, abre el formulario con la categoría (y su tipo) ya puesta.
- **Va en la columna Categoría de la hoja «Máquinas»**: ya no hay una hoja de Excel por categoría (todas las máquinas
  van en la misma, con las mismas columnas). Desde la opción del menú de una categoría, el botón Importar la pone sola
  en todas las filas: quien rellena «Portátil» no tiene que escribir que es un portátil. Las hojas de antes, una por
  categoría, se siguen leyendo con su categoría puesta. Ver [Importar y exportar](importar-y-exportar.md#la-hoja-máquinas).
- **Da el icono** a sus máquinas físicas, en las listas, las fichas, la búsqueda y el menú. Las máquinas virtuales
  llevan siempre el de máquina virtual (una caja), sea cual sea su categoría.
- **Dice si sus máquinas se prestan** («Se presta»).
- **Dice si sus máquinas son equipos de red**: las de una categoría de tipo Comunicaciones y seguridad y, sea del tipo
  que sea, las de una con el icono de un switch, un punto de acceso wifi, un router, un firewall, una VPN o un WAF. Su
  ficha lleva las
  pestañas «Puertos», «MACs vistas» (las de su tabla de MACs y, en un router o un cortafuegos, las de su tabla ARP) y
  «Enlaces» (Conexiones); cada una la lleva también
  cualquier máquina que ya tenga algo de eso (un hipervisor con sus puertos apuntados, un PC con su cable). Un puerto
  **es enlace** (uplink o troncal) si se marca a mano o si está en un enlace cuyos dos extremos son equipos de red: el
  enlace de un switch con un hipervisor, un teléfono IP o una impresora no lo marca. Y la ficha de cada máquina dice
  dónde está **conectada**: el switch y el puerto (que no sea enlace) en los que se ha visto más hace poco alguna de sus
  MACs; una máquina virtual cuyas MACs no se han visto, el de su anfitrión. Si ningún switch la ve, el puerto del router
  o del cortafuegos que la tiene en su tabla ARP («por su tabla ARP»:
  [SNMP](snmp.md#lo-que-guarda-de-cada-equipo-de-red)). Lo de los equipos sin SNMP se apunta a mano o con las
  plantillas «Puertos», «Tabla de MACs de switch» y «Enlaces» ([Importar y exportar](importar-y-exportar.md)).
  Lo que lee el SNMP se borra solo si no se ve en 30 días: un puerto que el SNMP
  ha visto (también uno apuntado a mano o por plantilla en el que ha visto MACs), como si se borrara a mano (su enlace
  se queda sin él y sus MACs vistas, sin puerto); un enlace, solo si es de LLDP/CDP. Un puerto que el SNMP no ha visto
  nunca y un enlace apuntado a mano o por plantilla no se borran solos. Con los enlaces se dibujan el [mapa de
  red](mapa-de-red.md) (Conexiones → Mapa de red, de cerca) y la [vista de cables](diagrama-de-red.md) (Conexiones →
  Vista de cables), y la ficha de cada máquina con algún enlace lleva la pestaña «Cables».
- **Puede tener campos personalizados propios**: «Modelo de tóner», solo en las impresoras. Ver
  [Campos personalizados](campos-personalizados.md).

## Las que trae la instalación

| Tipo | Categorías |
|---|---|
| De usuario | Sobremesa, Portátil, Tablet, VDI, SharedPC, Surface, Móvil |
| Servidor | Servidor, Hipervisor |
| Comunicaciones y seguridad | Switch, Router, Firewall, Punto de acceso wifi, WAF (cortafuegos de aplicaciones web) |
| Dispositivo | Impresora, NAS, SAI, Cámara IP, Teléfono IP |

Cada una trae su icono puesto (el de un portátil, el de un switch...): las de Comunicaciones y seguridad son de
equipos de red. Los teléfonos móviles de la organización son máquinas de la categoría Móvil.

Borra las que no uses y añade las tuyas antes de cargar las máquinas: así el menú y las plantillas salen ya como los
necesitas.

## Crear o cambiar una categoría

- **Categoría**: el nombre, en singular, de hasta 100 caracteres. No se repite, aunque cambien las mayúsculas o las
  tildes («portatil» sería la misma que «Portátil»). En la columna Categoría de la hoja «Máquinas» se escribe tal
  cual, con cualquier carácter.
- **Tipo**: de usuario, servidor, comunicaciones y seguridad o dispositivo. Decide la sección del menú. Una máquina virtual solo se puede alojar
  en un equipo físico de una categoría de tipo Servidor.
- **Se presta**: si sus máquinas se pueden prestar. Al elegir el tipo se marca sola la de ese tipo (Sí en las de
  usuario; No en las demás), y puedes cambiarla.
- **Icono**: el de sus máquinas físicas, de [Tabler Icons](https://tabler.io/icons): escribe en inglés (laptop,
  router, printer...) y elige uno de los que salen debajo. Vacío, el de su tipo (un ordenador, un servidor o un chip),
  sin mirar el nombre de la categoría (en las de Comunicaciones y seguridad, el de una red). Las máquinas virtuales llevan siempre el de máquina virtual (una caja), y las
  físicas que están en un clúster (los hipervisores), el logo de la plataforma de su clúster si es VMware o Proxmox.
  Para que una categoría nueva sea de equipos de red, ponla en Comunicaciones y seguridad (o, en otro tipo, ponle el
  icono de un switch, un punto de acceso wifi, un router, un firewall, una VPN o un WAF).
- **Descripción**: sale en su ficha.

Al cambiar el nombre, el menú cambia con él y la lista desplegable de la columna Categoría también: en los Excel ya
descargados, escribe el nombre nuevo (con el de antes, la fila da error).

Una categoría que tiene máquinas no se puede borrar: la página dice cuáles la usan. Cámbiales antes la categoría.
Al borrar una categoría se borran también sus campos personalizados.

En la plantilla «Categorías de máquina», una fila cuyo nombre ya está con otras mayúsculas o tildes es esa categoría
(«Ya está»), y «Se presta» vacía es la de su tipo; en «Altas y cambios», la celda vacía de una que ya está no la
cambia.

Al actualizar, cada categoría sin icono que se llamaba como una de las que trae la instalación (Portátil, Switch,
Router...) pasa a llevar ese icono como suyo, así que ninguna máquina cambia de icono; si dos categorías solo se
distinguían en mayúsculas, tildes o espacios a los lados («Servidor» y «servidor»), la más antigua se queda su nombre
y la otra pasa a llamarse «servidor (2)», con el nombre de antes en sus comentarios: júntalas tú si eran la misma.
«Se presta» queda como la de su tipo, y se crea la categoría Móvil si no había ninguna que se llamara así.

Al actualizar a la versión con Comunicaciones y seguridad, las categorías que se llaman Switch, Router, Firewall,
Punto de acceso wifi o WAF (sin mirar mayúsculas ni tildes) y eran de tipo Dispositivo pasan a Comunicaciones y
seguridad, con sus máquinas (el cambio sale en su historial, de la mano de «Migración»), y se crea la categoría WAF si
no había ninguna que se llamara así. Las demás se quedan donde estaban: si tienes otras de equipos de red en
Dispositivos (una VPN, un balanceador...), cámbiales el tipo tú; mientras, las que llevan el icono de un equipo de red
siguen siéndolo. En la plantilla «Categorías de máquina», un Excel de antes que dice «Dispositivo» en una que ya es de
Comunicaciones y seguridad no la devuelve a Dispositivos: se queda, con un aviso.

## Máquinas sin categoría

Una máquina puede no tener categoría (por ejemplo, una que alguien da de alta a mano sin elegirla). No sale en
ninguna opción de categoría, pero sí en Todo el inventario → Equipos físicos o Máquinas virtuales. Las físicas llevan
el icono de «equipo desconocido», que deja ver que falta clasificarlas.

## Fabricantes y modelos

En Catálogos → Fabricantes está quién fabrica los equipos y el software (quién los vende o da soporte es otra cosa:
Proveedores). Cada uno tiene:

- **Nombre**: no se repite, aunque cambien las mayúsculas («HP» y «hp» serían el mismo).
- **Textos que lo identifican**: cómo lo escriben el SNMP, la MAC o los scripts, separados por comas («Hewlett Packard
  Enterprise, HPE»), para que todo acabe en él. Se guardan limpios («a, b»). Un texto no puede identificar a dos
  fabricantes: si ya es el nombre o un texto de otro, el formulario lo dice.
- **Web de soporte**.
- **URL de garantía**: la página del fabricante que consulta la garantía de un equipo, con `{serie}` donde va su nº
  de serie (`https://soporte.example.org/garantia?serie={serie}`). Tiene que empezar por `http://` o `https://`. El
  nº de serie va codificado para la dirección (una «/» o un espacio no la rompen).

Lo que se escribe o se detecta («Nimbo Redes, S.L.», «NIMBO Inc.») se casa con el catálogo sin mirar mayúsculas,
tildes, signos ni la forma jurídica; si no hay uno igual, vale el nombre (o texto) más largo con el que empieza,
palabra a palabra: «Dell» para «Dell EMC», pero «HP» no vale para «HPE», que es otra empresa (ver [Equipos
descubiertos](equipos-descubiertos.md#lo-que-se-calcula)).

En Catálogos → Modelos de equipo, cada modelo es de un fabricante, con su **Part number** (la referencia del
fabricante para ese modelo: la misma en todas las unidades; el nº de serie de cada unidad va en la máquina o en el
periférico). Un fabricante no puede tener dos modelos que solo cambian en mayúsculas.

Los fabricantes y los modelos que faltan se crean de pasada, con aviso, al importar máquinas o periféricos y al dar
de alta un equipo descubierto. Lo puede hacer «Uso diario», que no los cambia ni los borra (ver [Permisos y
cuentas](permisos-y-cuentas.md)). También los da de alta la lectura SNMP o la API de un cortafuegos, firmados «SNMP» o
«API» (ver [Lo que no está en el catálogo](snmp.md#lo-que-no-está-en-el-catálogo)), si no están ya con otro nombre: un
FortiGate 61F leído es el «61F» o el «FortiGate 61F (FG-61F)» de Fortinet, y un PA-3220, el «Palo Alto PA-3220» de
Palo Alto Networks (su código como palabra entera, nunca «161F», «60F», el de otro producto de Fortinet como
«FortiAnalyzer 61F» o «FAZ-61F», ni «PA-VM-300» para una PA-VM; y solo si es uno).

Al actualizar, si ya había dos fabricantes que solo cambiaban en mayúsculas o en espacios a los lados («HP» y
«hp »), o dos modelos así del mismo fabricante, el más antiguo se queda su nombre y el otro pasa a llamarse «hp (2)»,
con el nombre de antes en sus comentarios: nada se pierde. Júntalos tú si eran el mismo.

## Sistemas operativos

En Catálogos → Sistemas operativos (y desde [Ajustes](ajustes.md)) está el catálogo de sistemas operativos y
firmwares. Cada uno tiene:

- **Nombre**: como sale en el desplegable. No se repite, aunque cambien las mayúsculas.
- **Familia**: Windows, Linux, macOS, Unix, Android, iOS / iPadOS, Hipervisor (ESXi, Proxmox VE…), Firmware (de red,
  impresoras, cámaras…) u Otro. Es obligatoria.
- **Fabricante**, **Versión** y **Fin de soporte** (cuando el fabricante deja de darle soporte: la lista lo pone en
  rojo cuando ya ha pasado).
- **Textos que lo identifican**: lo que devuelve el descubrimiento para él (nmap, el SNMP, el hipervisor...),
  separados por comas: «Microsoft Windows 11 Pro, Win11». Se casa sin mirar mayúsculas, tildes ni signos; si no hay
  uno igual, vale el nombre o el texto más largo con el que empieza lo detectado. Lo que no casa con ninguno sale
  «Sin clasificar»: añade ese texto al sistema que corresponda. Se casa palabra a palabra, también cada número de una
  versión: «FortiOS 7.4.1» no vale para «FortiOS 7.4.12».

Los FortiGate, FortiWeb y Palo Alto que lee la lectura SNMP o la API de un cortafuegos van con el de su **versión
exacta**, sin el build («FortiOS 7.4.11», «PAN-OS 10.2.4-h3»: un hotfix de PAN-OS es otra versión), escrito como sea
(«FortiOS v7.4.11», «Fortinet FortiOS 7.4.11», «Fortinet 7.4.11», «FortiOS 7.4.11 GA», «PANOS 10.2.4», «PAN-OS
10.2.4 Hotfix 3»), o con el que ya tiene la máquina si lleva esa versión, y si no está se da de alta, firmado «SNMP» o
«API», con la versión exacta y el **fin de soporte de su rama** («FortiOS 7.4», «FortiOS 7.0 LTS»), si la rama está
en el catálogo. La máquina nunca va con la rama: una entrada como «FortiOS 7.4» sirve para guardar el fin de soporte
de todas sus versiones, que cada una copia al darse de alta, y la columna «Sistema operativo» de la lista de máquinas
dice la versión exacta de cada equipo. Ver [Lo que no está en el catálogo](snmp.md#lo-que-no-está-en-el-catálogo).

Su icono es el logo de su marca, si se reconoce en el nombre (Windows, Debian, Ubuntu...); si no, el de su familia.
Lo cambia la administración; los dos grupos lo ven. En la plantilla, el fabricante que no existe se crea, con aviso.

Es el desplegable «Sistema operativo» de las máquinas: la tabla dice cuántas tiene cada uno, y su ficha las enlaza en
«Relacionado». Uno que usa alguna máquina no se puede borrar (ver [Máquinas](maquinas.md#el-sistema-operativo)).

## El resto del menú

La sección Periféricos sale, como las de máquinas, de un catálogo: el de los
[tipos de periférico](perifericos.md#el-menú-periféricos), con una opción por cada tipo que va «En el menú» y, detrás,
Todos los periféricos. Las secciones IPs, Conexiones, Usuarios, Aplicaciones, Licencias, Certificados, Todo el
inventario, Catálogos y Administración son fijas. Cada persona ve solo las opciones que le dejan sus permisos (ver
[Permisos y cuentas](permisos-y-cuentas.md)), y la de VRF solo sale si se activan en [Ajustes](ajustes.md).

Bajo IPs → Segmentos se despliegan los segmentos marcados «En el menú». Al darlos de alta, «En el menú» viene en
**Automático**: Sí, salvo que el segmento agrupe otros (un /16 con sus /24), que se queda fuera; también puedes elegir
Sí o No. Al importar, una celda vacía hace lo mismo, contando los segmentos que ya hay y los del mismo fichero (da
igual que el /16 vaya antes o después de sus /24); un Sí o un No escritos se respetan. Después, al editar, es una
casilla. Con cientos de segmentos, deja marcados solo los que se usan a diario. La flecha pliega la lista y el
navegador recuerda si la plegaste.
