# Periféricos

Los periféricos de los puestos de trabajo (monitores, cámaras, micrófonos, dockings...): de qué modelo son, quién los
tiene, dónde están, a quién se compraron y cuándo se vieron por última vez. Están todos en una tabla, cada uno con su
**tipo**, y cada organización tiene los suyos.

## Nº de inventario, pantalla y conexiones

- **Nº de inventario**: el de la etiqueta de inventario. No se repite, sin mirar mayúsculas ni los espacios de los
  lados (con «MON-0001», «mon-0001» es el mismo), y **tampoco puede ser el de una máquina**: el formulario dice «Ese nº
  de inventario es el de la máquina «X».». Vacío, en todos los que haga falta. Al guardar se le quitan los espacios de
  los lados, también al nº de serie.
- **Pulgadas, Resolución y Conexiones** son [campos personalizados](campos-personalizados.md) de Periféricos:
  Pulgadas (un número) y Resolución (texto) solo de los monitores (tipo Monitor) y con «Columna en la lista», y
  Conexiones (texto, «HDMI, DisplayPort»), de todos. Se cambian, se quitan o se añaden otros como cualquier campo
  personalizado.

En una instalación que ya tenía periféricos, al ponerla al día:

- si dos tenían el mismo nº de inventario (o uno tenía el de una máquina), se lo queda el que se dio de alta antes,
  contando periféricos y máquinas; si una máquina y un periférico se dieron de alta a la vez, la máquina. Al otro
  periférico se le vacía y sus comentarios lo dicen: «Nº de inventario «X» quitado: lo tiene también «Y»
  (migración).». La [comprobación de datos](comprobacion-de-datos.md) los lista hasta que se borra esa nota;
- las pulgadas, la resolución y las conexiones de cada uno (y de su historial) pasan a esos tres campos, que solo se
  crean si alguno tenía algo. Si ya había un campo de Periféricos con ese nombre, del mismo tipo de dato, se usa; si
  no, se crea «Pulgadas (de antes)». Las pulgadas o la resolución de un periférico que no es un monitor van a sus
  comentarios: «Resolución «X» (solo se guarda en los monitores) (migración).».

## Quién lo tiene

| Campo | Qué es |
|---|---|
| **Responsable** | La persona responsable, normalmente quien lo usa. Su departamento sale de la persona. Para lo nuevo no se ofrecen las personas que ya no están; el que ya tiene una la sigue teniendo, con un aviso |
| **Departamento** | El grupo de personas (Personas → Grupos de personas) responsable, si es de uso compartido (el proyector de un aula, la cámara de una sala): además de la persona o en vez de ella. Si se borra el grupo, el periférico se queda sin departamento (el historial guarda el de antes) |
| **Conectado a** | La máquina a la que está conectado: el puesto, el carro o la sala. Para lo nuevo no se ofrecen las máquinas retiradas. Si se borra la máquina, se queda vacío (el historial guarda la de antes) |
| **Proveedor** | Quién lo vendió o lo mantiene (para la garantía), del catálogo de proveedores. Un proveedor que tiene periféricos no se puede borrar |

La ficha de la persona (su pestaña Periféricos), la del grupo, la de la máquina y la del proveedor enlazan a la lista de
sus periféricos: «a su cargo», «del departamento», «conectados a ella». Los enlaces y marcadores de antes con
`?usuario=` llevan a la misma lista con `?responsable=`.

## Fecha de baja y última verificación

- **Fecha de baja**: se pone sola (hoy) al pasar a Retirado un periférico que ya estaba dado de alta, si está vacía; si
  se escribe otra, se queda esa. Al sacarlo de Retirado se vacía, y el historial guarda la de antes (como con las
  personas). Uno que se da de alta ya retirado entra como viene: con la fecha que traiga o sin ninguna. En los que ya
  estaban retirados al llegar este campo, es la del día en que pasaron a Retirado la última vez, según su historial;
  sin historial, vacía.
- **Última verificación**: el día del último recuento físico en que se vio.

Los periféricos retirados siguen en la lista de periféricos (se filtran por su estado), pero ya no se ofrecen en los
desplegables ni en las listas de las plantillas que apuntan a un periférico.

## El formulario

Los datos van en cinco bloques: **Periférico** (tipo, modelo, nº de inventario, nº de serie y estado), **Quién lo
tiene** (responsable, departamento y conectado a), **Dónde está** (sede y ubicación), **Compra y garantía**
(proveedor, fecha de compra, fin de garantía, última verificación y fecha de baja) y **Etiquetas y comentarios**.
Detrás, los campos personalizados de Periféricos y los de su tipo.

- **Sede**: solo ayuda a elegir la ubicación; **no se guarda** (la sede de un periférico es la de su ubicación). Sale
  con la de su ubicación y sin las sedes retiradas. Al cambiarla, el desplegable de la ubicación se vuelve a llenar
  solo, sin recargar la página, con las ubicaciones de esa sede por su ruta («Edificio B / Planta 1»). Sin sede salen
  todas, con la sede delante («Sede central · Edificio B / Planta 1»). Si la ubicación elegida no es de la sede
  elegida, el formulario lo dice y no guarda.
- **Departamento**, con su ruta («Informática / Sistemas»); **Conectado a**, las máquinas por su nombre;
  **Proveedor**, el catálogo de proveedores.
- Junto a los desplegables, el botón **+** crea lo que falta (un modelo, una ubicación en la sede elegida) sin salir
  del formulario: ver [Crear lo que falta](maquinas.md#crear-lo-que-falta-sin-salir-del-formulario).

## La lista y sus filtros

Columnas: el periférico (con el icono de su tipo), su estado, el responsable, el departamento, la máquina a la que está
conectado, el nº de serie, la ubicación (con su sede delante), la última verificación (marcada si no se ha verificado
nunca o hace más de un año) y el fin de la garantía. En Columnas se pueden elegir también el **fabricante** y el
**modelo** (con su fabricante delante, salvo si se ve la columna Fabricante, como en las máquinas), el nº de inventario,
el proveedor y la fecha de compra. Con un tipo elegido (una opción del menú), las columnas de los campos personalizados
de los demás tipos no salen (las Pulgadas, en la lista de cámaras). Lo que elijas en
[Columnas](maquinas.md#las-columnas) vale para la lista de ese tipo: cada tipo (y la de todos los periféricos) tiene lo
suyo.

| Filtro | Qué enseña |
|---|---|
| **Buscar** | Por el nº de inventario o de serie, el modelo (su nombre o su part number) y su fabricante, el tipo (su nombre o su plural), el nombre, el login, el código o el correo del responsable, los comentarios, el proveedor, la máquina a la que está conectado, el departamento, la ubicación (su ruta o su sede) y las etiquetas. Lo mismo encuentra el buscador de arriba (ver [Buscar](buscar.md)) |
| **Tipo**, **Estado**, **Etiquetas** | Los de ese tipo del catálogo, ese estado o esa etiqueta. Los retirados salen en la lista; se quitan con el estado |
| **Sin responsable** | Los que no tienen persona responsable (los de uso compartido) |
| **Departamento**, **Proveedor** | Los de ese grupo de personas o ese proveedor |
| **Sede** | Los que están en una ubicación de esa sede |
| **Sede del responsable** | Los de las personas de esa sede (la sede de la persona responsable, como en Máquinas) |
| **Sin verificar en más de 1 año** | Los que no tienen última verificación o la tienen de hace más de 365 días |
| **Garantía** | **Caduca pronto**: la garantía acaba entre hoy y dentro de los días de aviso de Ajustes (90 si no se cambian); **Vencida**: ya acabó; **En garantía**: acaba después; **Sin fecha**: sin fin de garantía. Es la misma regla que en Máquinas |

Las fichas de una persona, un grupo, una máquina, una ubicación, un modelo, un proveedor y un tipo de periférico
enlazan a la lista con ese filtro puesto («Relacionado»). Con los filtros puestos, «Añadir» empieza el periférico con
ellos (la sede, el departamento, el responsable...).

## Marcar verificados

Después de un recuento, el botón **Marcar verificados** de la lista pone la fecha de hoy en la **Última verificación**
de todos los periféricos que se ven con los filtros de la lista, en todas sus páginas (no solo en la que se ve). Antes
pregunta, diciendo cuántos son. Al acabar dice «N periféricos verificados hoy.». En la ficha, **Verificado hoy** marca
solo ese. Lo puede hacer quien puede cambiar periféricos (el grupo «Uso diario»), y queda en el historial de cada uno
con el motivo «Marcar verificados».

Para ver lo que lleva tiempo sin verse: el filtro **Sin verificar en más de 1 año** (y, con la sede, el de un
edificio).

## La ficha

Los datos van en el orden del formulario. Junto al responsable salen sus grupos: el departamento de la persona sale de
ella. La ubicación lleva su sede delante.

## Tipos de periférico

Catálogos → Tipos de periférico (también desde [Ajustes](ajustes.md#catálogos)). Es la lista de las clases de
periférico de la organización, cada una con su icono. Una instalación nueva trae cuatro:

| Tipo | En plural | Icono | Orden |
|---|---|---|---|
| Monitor | Monitores | `ti-device-desktop` | 1 |
| Cámara | Cámaras | `ti-device-computer-camera` | 2 |
| Micrófono | Micrófonos | `ti-microphone` | 3 |
| Otro | Otros periféricos | `ti-device-usb` | 4 |

Los cuatro salen en el menú y se prestan. Cámbialos, añade los tuyos o borra los que no uses.

| Campo | Qué es |
|---|---|
| **Nombre** | En singular: Monitor, Docking, Auriculares... No se repite, sin mirar mayúsculas ni tildes: con «Cámara» en el catálogo, «camara» o «CAMARA» son el mismo tipo y no se pueden dar de alta |
| **Nombre en plural** | El del menú «Periféricos» y el título de su lista. Vacío: el nombre |
| **Icono** | Cualquier icono de [Tabler Icons](https://tabler.io/icons), con buscador: escribe en inglés (monitor, camera, headphones...) y elige uno. Se puede escribir sin el `ti-` delante (`usb` es `ti-usb`). Vacío: el de un dispositivo USB (`ti-device-usb`) |
| **Orden** | Su posición en el menú, de menor a mayor (con el mismo orden, por nombre) |
| **En el menú** | Si sale como opción del menú «Periféricos». Vacío al crear: Sí |
| **Se presta** | Si los periféricos de este tipo se pueden prestar (micrófonos, cámaras, monitores...). Por defecto, Sí |
| **Comentarios** | Notas libres |

Lo cambia la administración. «Uso diario» y «Solo lectura» lo ven, pero no lo cambian (ver
[Permisos y cuentas](permisos-y-cuentas.md)), como los demás catálogos. Cada cambio queda en su historial.

Un tipo que tiene periféricos no se puede borrar: la página dice cuáles lo usan (cámbiales antes el tipo). Uno sin
periféricos sí, y con él se borran sus [campos personalizados](campos-personalizados.md).

### El menú «Periféricos»

El menú sale del catálogo: una opción por cada tipo con «En el menú», en su orden, con su plural y su icono, y detrás
«Todos los periféricos». Cada opción lleva a la lista de los periféricos de ese tipo, con su plural de título;
«Añadir», desde esa lista, abre el formulario con el tipo ya puesto. La ficha de un periférico marca la opción de su
tipo. Al cambiar el plural o el icono de un tipo, cambian con él el menú, el título de su lista y el icono de sus
periféricos.

Los marcadores y enlaces de antes del catálogo (los que terminan en `?tipo=monitor`) siguen valiendo: llevan a la
lista del tipo que se llama así o tiene ese plural, sin mirar mayúsculas ni tildes, con los demás filtros que
tuvieran. Si ya no hay ninguno, a la lista de todos.

### Campos de un tipo

Un [campo personalizado](campos-personalizados.md) de Periféricos puede ser «Solo para el tipo de periférico» uno del
catálogo (el Brillo de los monitores, el Ángulo de las cámaras): sale en el formulario y en la ficha de los periféricos
de ese tipo y, al importar y exportar, en su columna de la hoja «Periféricos» (ver [Importar y
exportar](#importar-y-exportar)).

### Importar y exportar los tipos

La plantilla «Tipos de periférico» (sección Catálogos) tiene las columnas Nombre (obligatoria), Nombre en plural,
Icono, Orden, En el menú (vacía = Sí), Se presta (vacía = Sí) y Comentarios. Un tipo se reconoce por su ID (si la
fila lo trae) o por su nombre sin mayúsculas: lo exportado vuelve como «Ya está» y, en «Altas y cambios», se le
pueden cambiar el plural, el icono, el orden o las mayúsculas del nombre. Un nombre que solo cambia en las tildes del
de otro tipo es un error de su fila.

Los tipos vienen con la instalación: en el Excel entero (`manage.py exporta_global` e `importa_global`) van en su hoja
y lo que traiga el Excel los pone al día, pero no cuentan como datos de la instalación nueva y sobrescribir no los
borra (ver [Importar y exportar](importar-y-exportar.md)).

## Importar y exportar

Todos los periféricos van en **una sola hoja, «Periféricos»** (la plantilla de Administración → Importar CSV o Excel,
y la que sale al exportar cualquier lista de periféricos), con su tipo en una columna. Ver también [Importar y
exportar](importar-y-exportar.md).

| Columna | Qué va |
|---|---|
| **Tipo** (obligatoria) | El nombre de un tipo del catálogo, sin mirar mayúsculas ni tildes («camara» es Cámara). Si no está, la celda da el error «no existe el tipo de periférico «X» (Catálogos → Tipos de periférico)». En «Altas y cambios», cambiarlo cambia el tipo; vacía, no lo cambia |
| Fabricante y Modelo | Si no existen, se crean (con aviso). El modelo va con su fabricante |
| Nº de inventario y Nº de serie | Dicen si ya está (abajo) |
| Estado | Vacía: En uso |
| Fecha de baja | Vacía, en una fila que pasa a Retirado uno que ya está, la de hoy; si lo saca de Retirado, se vacía |
| **Responsable** (antes «Usuario», que se sigue leyendo) | La persona, como en cualquier plantilla: su login (sin login, su nombre). Tiene que estar en Personas o venir en la hoja Personas del mismo fichero |
| Departamento | El grupo de personas, por su ruta («Informática / Sistemas») o su nombre. Tiene que existir o venir en la hoja Grupos de personas del mismo fichero. Si el nombre es de dos grupos, la celda da error y pide la ruta |
| Conectado a | El nombre de la máquina. Si no hay ninguna que se llame así, o hay varias, es un error de la celda |
| **Sede** | No se guarda (la sede de un periférico es la de su ubicación): dice en qué sede está la ubicación de la columna de al lado. La exportación pone la de su ubicación. Una sede sin ubicación se avisa: «La sede sola no se guarda: es auxiliar de la ubicación.» |
| **Ubicación** | Su ruta dentro de esa sede, «Edificio B / Planta 1» o, sin la columna Sede, con la sede delante: «Sede central · Edificio B / Planta 1». Una ruta que está en dos sedes, sin la sede, es un error que dice cuáles hay; una «Sede · ruta» de otra sede que la de la columna Sede, también. Para lo nuevo no vale una retirada (o de una sede retirada); lo que ya está en una sigue saliendo «Ya está» |
| Proveedor | Su nombre. Si no está en el catálogo, se crea (con aviso), si puedes crear proveedores |
| Fecha de compra, Fin de garantía, Última verificación, Etiquetas, Comentarios | Como en el formulario |
| Los campos personalizados | Uno por columna: los generales y los de cada tipo (abajo), entre ellos Pulgadas, Resolución y Conexiones. Un fichero de antes con esas columnas las lee como esos campos; si se han borrado, son columnas que hay que marcar «ignorar» |

**Cómo se sabe que ya está.** Por la columna ID, si la fila la trae (la pone la exportación); si no, por el **nº de
inventario**, sin mirar mayúsculas. Si la fila no trae nº de inventario, o trae uno que no está, por el **nº de serie**,
entre los periféricos que no tienen nº de inventario: así, en «Altas y cambios», a uno que se dio de alta sin él se le
pone el que traiga la fila. Si el nº de serie es el de un periférico que tiene otro nº de inventario, la fila se da de
alta como otro periférico, con el aviso «El nº de serie «S» es también el de «X» (nº de inventario Y)». Dos filas con
el mismo nº de inventario son un error («Repetida en el fichero»), y también una con el de una máquina del inventario
o de una fila de una hoja de máquinas del mismo fichero; con el mismo nº de serie, solo si ninguna de las dos
trae nº de inventario. Sin ninguno de los dos (ni ID), se avisa de que no se podrá saber si ya está.

**Los campos de un tipo.** La hoja lleva la columna de cada campo personalizado de Periféricos, también los «Solo para
el tipo de periférico». La cabecera de uno de un tipo nunca es obligatoria: si es obligatorio, lo es en las filas
nuevas de su tipo («Marco: falta (es obligatoria)»). Un valor en un campo de otro tipo es un error de esa celda: «solo
es de los de tipo «Monitor»». Si dos tipos tienen un campo que se llama igual (lo que llega de una base de antes: hoy
no se puede repetir el nombre en una tabla), la cabecera de cada uno lleva su tipo detrás: «Marco (Monitor)». El Excel
entero (`importa_global`) los carga tal cual, también un valor en un campo de otro tipo: es lo que la base ya tenía.

**Desde la lista de un tipo** (Periféricos → Monitores...), el botón Importar fija el tipo en todas las filas (como
cualquier lista filtrada): la columna Tipo puede ir vacía o no venir, y una celda con otro tipo es un error. Desde la
lista de una ubicación, igual con la ubicación y su sede.

**Las hojas de antes, una por tipo.** Las hojas Monitores, Cámaras, Micrófonos y Otros periféricos de los Excel
descargados antes se siguen leyendo como la hoja «Periféricos», con su tipo puesto en todas sus filas: Monitor, Cámara,
Micrófono u Otro (el del catálogo que se llama así, sin mirar mayúsculas ni tildes). Pueden ir varias en el mismo
libro. La revisión lo dice en cada una: «Hoja con el nombre de antes: se lee como «Periféricos», con Tipo «Monitor».».
Una celda Tipo con otro tipo es un error («dice «Cámara» y la hoja «Monitores» es la de los de tipo «Monitor»»), y si
ese tipo ya no está en el catálogo (se le cambió el nombre o se borró), cada fila de su hoja da el error «no existe el
tipo de periférico «Monitor»». Un **CSV de antes** (de monitores, por ejemplo) se importa desde la lista de su tipo,
que lo fija, o añadiéndole la columna Tipo.

Las importaciones que se hicieron con una de esas hojas como plantilla siguen en la lista de importaciones, con la
clave de su plantilla de entonces («monitores»).

Lo exportado se vuelve a importar tal cual: todo sale «Ya está», en los dos modos.
