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
  | Dispositivo | Dispositivos |

  Las opciones van por orden alfabético y cada una lleva a la lista de las máquinas de esa categoría. «Añadir», desde
  esa lista, abre el formulario con la categoría ya puesta.
- **Tiene su plantilla de importación**: una hoja de Excel con su nombre y las columnas de su tipo (las de usuario
  traen la persona que la usa; las de servidor, el software y la URL de la aplicación; las de dispositivo, la versión
  del firmware y la URL de gestión). La plantilla pone sola la categoría: quien rellena «Portátil» no tiene que
  escribir que es un portátil. Ver [Importar y exportar](importar-y-exportar.md).
- **Da el icono** a sus máquinas, en las listas, las fichas, la búsqueda y el menú.
- **Dice si sus máquinas son equipos de red**: las de una categoría con el icono de un switch, un punto de acceso wifi,
  un router, un firewall, una VPN o un WAF (el que conoce por su nombre o el que le pongas). Su ficha lleva las
  pestañas «Puertos», «MACs vistas» (las de su tabla de MACs) y «Enlaces» (Conexiones); cada una la lleva también
  cualquier máquina que ya tenga algo de eso (un hipervisor con sus puertos apuntados, un PC con su cable). Un puerto
  **es enlace** (uplink o troncal) si se marca a mano o si está en un enlace cuyos dos extremos son equipos de red: el
  enlace de un switch con un hipervisor, un teléfono IP o una impresora no lo marca. Y la ficha de cada máquina dice
  dónde está **conectada**: el switch y el puerto (que no sea enlace) en los que se ha visto más hace poco alguna de sus
  MACs; una máquina virtual cuyas MACs no se han visto, el de su anfitrión. Lo de los equipos sin SNMP se apunta a
  mano o con las plantillas «Puertos», «Tabla de MACs de switch» y «Enlaces» ([Importar y
  exportar](importar-y-exportar.md)). Lo que lee el SNMP se borra solo si no se ve en 30 días: un puerto que el SNMP
  ha visto (también uno apuntado a mano o por plantilla en el que ha visto MACs), como si se borrara a mano (su enlace
  se queda sin él y sus MACs vistas, sin puerto); un enlace, solo si es de LLDP/CDP. Un puerto que el SNMP no ha visto
  nunca y un enlace apuntado a mano o por plantilla no se borran solos.
- **Puede tener campos personalizados propios**: «Modelo de tóner», solo en las impresoras. Ver
  [Campos personalizados](campos-personalizados.md).

## Las que trae la instalación

| Tipo | Categorías |
|---|---|
| De usuario | Sobremesa, Portátil, Tablet, VDI, SharedPC, Surface |
| Servidor | Servidor, Hipervisor |
| Dispositivo | Switch, Router, Firewall, Punto de acceso wifi, Impresora, NAS, SAI, Cámara IP, Teléfono IP |

Borra las que no uses y añade las tuyas antes de cargar las máquinas: así el menú y las plantillas salen ya como los
necesitas.

## Crear o cambiar una categoría

- **Categoría**: el nombre. Como es también el nombre de su hoja de Excel, tiene 31 caracteres como mucho y no puede
  llevar `[ ] : * ? / \`. Si coincide con el de otra plantilla (por ejemplo «Monitores» o «Accesos») o con el de la
  hoja de otra categoría, su hoja se llama «Monitores (máquinas)» y, si ese también está, «Monitores (máquinas 2)»:
  dos hojas con el mismo nombre no caben en un Excel.
- **Tipo**: de usuario, servidor o dispositivo. Decide la sección del menú y las columnas de la plantilla.
- **Icono**: opcional, el nombre de un icono de [Tabler Icons](https://tabler.io/icons), como `ti-device-laptop`.
  Vacío, la aplicación usa el que ya conoce por el nombre de la categoría (Portátil, Switch, Impresora, NAS, SAI...) o,
  si no lo conoce, el de su tipo. Las máquinas virtuales de una categoría con el icono de su tipo llevan una caja.
  Las de la categoría «Hipervisor» llevan el logo de la plataforma de su clúster, si es VMware o Proxmox.
- **Descripción**: sale también en la plantilla.

Al cambiar el nombre, el menú y la plantilla cambian con él. Los Excel que ya se habían descargado con el nombre de
antes no se reconocen: descarga la plantilla otra vez.

Una categoría que tiene máquinas no se puede borrar: la página dice cuáles la usan. Cámbiales antes la categoría.
Al borrar una categoría se borran también sus campos personalizados.

## Máquinas sin categoría

Una máquina puede no tener categoría (por ejemplo, una que alguien da de alta a mano sin elegirla). No sale en
ninguna opción de categoría, pero sí en Todo el inventario → Equipos físicos o Máquinas virtuales. Las físicas llevan
el icono de «equipo desconocido», que deja ver que falta clasificarlas.

## El resto del menú

Las secciones IPs, Conexiones, Periféricos, Usuarios, Aplicaciones, Licencias, Certificados, Todo el inventario,
Catálogos y Administración son fijas. Cada persona ve solo las opciones que le dejan sus permisos (ver
[Permisos y cuentas](permisos-y-cuentas.md)), y la de VRF solo sale si se activan en [Ajustes](ajustes.md).

Bajo IPs → Segmentos se despliegan los segmentos marcados «En el menú». Al darlos de alta, «En el menú» viene en
**Automático**: Sí, salvo que el segmento agrupe otros (un /16 con sus /24), que se queda fuera; también puedes elegir
Sí o No. Al importar, una celda vacía hace lo mismo, contando los segmentos que ya hay y los del mismo fichero (da
igual que el /16 vaya antes o después de sus /24); un Sí o un No escritos se respetan. Después, al editar, es una
casilla. Con cientos de segmentos, deja marcados solo los que se usan a diario. La flecha pliega la lista y el
navegador recuerda si la plegaste.
