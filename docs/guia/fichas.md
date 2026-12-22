# Las fichas

Cada cosa del inventario (una sede, una máquina, una persona, una licencia...) tiene su ficha: se abre pinchando en su
nombre en cualquier lista, en el buscador o en otra ficha. Esta página cuenta qué reúne cada ficha y, en detalle, las
de la sede, la ubicación, el grupo de personas y el proveedor, lo que enseñan la aplicación y la máquina de lo que
pasaría si fallan o se paran, y la de la persona, que es su página de usuario.

## Qué hay en una ficha

Arriba, el nombre con su icono y su estado, y los botones **Editar** y **Borrar** (si tus permisos te dejan). Debajo,
las pestañas: **General**, las propias de cada tabla (las IPs, las MACs o los puertos de una máquina, las licencias de
una persona...), cada una con su número, y **Historial**, con los cambios y las notas
([Historial y registro de cambios](historial.md)).

La pestaña General tiene:

- **Datos**: sus campos, también los [campos personalizados](campos-personalizados.md) de su tabla. Los vacíos no
  salen; «Mostrar campos vacíos» los enseña todos.
- **Comentarios**, si tiene.
- **Tarjetas**: lo que se sabe de ella en otras tablas, reunido en la ficha. La sede enseña lo que hay en ella, la
  ubicación dónde está y lo que tiene dentro, el grupo sus personas y lo que usa, el proveedor lo que le compramos, la
  aplicación a quién afecta si falla, la máquina los avisos del escáner sin revisar y lo que se para con ella... Una
  lista larga enseña las 10 primeras y un enlace «Ver las N» a la lista entera, ya filtrada.
- **Relacionado**: lo que apunta a ella en otras tablas (las ubicaciones de una sede, las máquinas de una categoría,
  las sedes a cargo de una persona...), cada una con su número y enlazada a su lista filtrada. Cuenta todo, también lo
  retirado y las personas que ya no están, y la lista se abre con todo. Las que están a cero no salen;
  «Mostrar vacíos» las enseña.

Cada cuenta ve solo lo que le dejan sus permisos: una tarjeta, o una parte de ella, de una tabla que no puedes ver no
sale. Tampoco una pestaña de otra tabla (con su número), ni una fila de Datos que pone otra (el «Móvil» de una
persona sale de las líneas móviles), ni, en la lista de personas, la columna Máquinas a quien no ve las máquinas. Con
«Solo lectura» se ve todo ([Permisos y cuentas](permisos-y-cuentas.md)).

En las tarjetas, lo retirado no cuenta: ni las máquinas ni los periféricos retirados, ni las personas que ya no están
(Activo quitado).

## Sede

- **Qué hay en la sede**: las máquinas, contadas por categoría (en el orden del menú: de usuario, servidores,
  comunicaciones y seguridad y dispositivos), y los periféricos de sus ubicaciones. Cada número abre la lista de máquinas de esa sede y esa
  categoría.
  - Una máquina cuenta en su sede o, si no tiene, en la de su ubicación, en la de la máquina en la que está alojada
    (una máquina virtual, en la de su anfitrión) o en la de la ubicación de esa. Así, las virtuales cuentan donde está
    el servidor que las aloja.
  - El periférico no guarda la sede: cuenta en la de su ubicación. Los que no tienen ubicación no cuentan en ninguna.
- **Ubicaciones**: el árbol de la sede, cada ubicación debajo de la que la contiene y un poco más adentro, con el icono
  de su tipo y su estado si no está activa. Al lado, cuántas máquinas, periféricos y personas hay directamente en cada
  una (lo de las de dentro se cuenta en ellas); cada número abre su lista filtrada por esa ubicación. Salen las 200
  primeras; las demás, en la lista de ubicaciones de la sede. El botón **Ubicación** añade una en la sede.

Los números de «Qué hay en la sede» son los de sus listas: el filtro Sede de la lista de máquinas usa la misma sede
(la suya o la que toman de su ubicación o de su anfitrión), y el de la de periféricos, la de su ubicación (esa lista
enseña también los retirados).

Las personas que trabajan en la sede, sus segmentos y sus clústeres están en «Relacionado», con su número. Su
«Máquinas» cuenta solo las que tienen la sede puesta; las que la toman de su ubicación o de su anfitrión salen en «Qué
hay en la sede».

## Ubicación

- **Dónde está**: la sede y cada ubicación de arriba hasta ella («Sede central», «Edificio B», «Planta 1»...), cada
  una enlazada a su ficha.
- **Qué hay aquí**: las máquinas, los periféricos y las personas que están directamente en ella, las 10 primeras de
  cada uno con «Ver las N» a su lista filtrada por la ubicación. Si dentro de ella hay más, lo dice: «12 contando lo de
  dentro» (lo de todas las que tiene dentro, a cualquier nivel).
- **Dentro**: las ubicaciones que tiene directamente dentro, cada una con lo que hay en ella y en las de dentro de
  ella. No sale si no tiene ninguna. El botón **Ubicación** añade una dentro de esta.

## Grupo de personas

Un departamento, un servicio o un equipo de personas; uno puede estar dentro de otro («Informática / Sistemas»). Su
ficha enseña lo que es del grupo y lo que usa; lo de cada persona (sus máquinas, sus licencias...) está en la ficha
de la persona, no se suma aquí.

- **Personas**: las que siguen en el grupo, por su nombre y con su cargo; «Ver las N» abre la lista de personas del
  grupo. Debajo, cuántas ya no están (Activo quitado), enlazadas a la lista de las que ya no están, y cuántas más hay
  en los grupos de dentro, a cualquier nivel: cada persona cuenta una vez, aunque esté en varios, y la que ya está en
  este grupo no se cuenta otra vez.
- **Grupos de dentro**: los que tiene directamente dentro, cada uno con su responsable, cuántas personas que siguen
  hay en él (las de sus grupos de dentro, en su ficha) y cuántos grupos tiene dentro. El número de personas abre su
  lista. No sale si no tiene ninguno. El botón **Grupo** añade uno dentro de este.
- **Lo que usa**: las aplicaciones en cuyo «Usada por» está el grupo, sin las retiradas, con su criticidad y su
  estado; las más críticas primero. Si una falla, le afecta. El enlace abre la lista de aplicaciones que usa (ahí
  salen también las retiradas).
- **A nombre del grupo**: lo de uso compartido cuyo departamento responsable es el grupo, sin lo retirado: sus
  licencias, con su estado (en vigor, caduca pronto, caducada) y lo que les falta para caducar, sus máquinas, con su
  categoría, y sus periféricos. Cada «Ver las N» abre su lista filtrada por el departamento (la de periféricos enseña
  también los retirados). No sale si no tiene nada a su nombre.

## Proveedor

Quién vende, mantiene o da soporte. Además de **Contactos** (las personas cuya empresa es este proveedor), su ficha
enseña:

- **Lo que le compramos o nos soporta**: las aplicaciones de las que es el proveedor o el soporte, sus licencias, sus
  certificados, sus máquinas y sus periféricos. Sin lo retirado.
  - Cada licencia, con su estado y su coste anual (el importe de cada pago pasado a un año). Debajo, **Coste anual en
    total**, con la moneda y el separador decimal de [Ajustes](ajustes.md). Las de pago único (las perpetuas) y las
    que no tienen importe no suman.
  - Cada certificado, con su caducidad y lo que le falta.
  - «Ver las N» abre cada lista filtrada por el proveedor (ahí salen también las retiradas).
- **Por renovar con este proveedor**: sus licencias y certificados caducados o que caducan en los días de aviso de
  Ajustes, por fecha, los caducados en rojo. Como en Inicio, no salen los que se renuevan solos (licencia con «Se
  renueva sola», certificado con renovación automática) mientras no caducan; si llegan a caducar, salen como
  cualquiera. Los enlaces abren la lista de licencias o de certificados por renovar del proveedor, donde los que se
  renuevan solos salen también, con su marca. No sale si no hay nada que renovar.

Lo demás que apunta a él (sus etiquetas, las líneas móviles de las que es el operador...) está en «Relacionado», con
su número.

## Aplicación: «Si falla»

La tarjeta **Si falla** dice qué deja de funcionar si la aplicación falla y a quién le afecta. Sale siempre; si no hay
nada que contar, lo dice («No consta que nada dependa de ella», «Nadie ha apuntado quién la usa (Usada por)»).

- **Dejan de funcionar**: las aplicaciones que la necesitan, directa o indirectamente (las que la tienen en su
  «Depende de», las que tienen a esas, y así), las más críticas primero. Cada una dice cómo le llega el fallo: «la
  necesita» si depende de ella directamente, o «a través de NÓMINAS», la primera de la cadena entre las dos. Las que
  forman un círculo salen una vez. Como en el diagrama, se cuentan como mucho 150, las más cercanas; si hay más, lo
  dice.
- **Afecta a**: los grupos de personas de su «Usada por» y del de todas las que dejan de funcionar, por su ruta
  («Informática / Sistemas») y enlazados a su ficha. Debajo, cuántas personas siguen en esos grupos o en los que
  tienen dentro (un departamento incluye sus subgrupos): cada una cuenta una vez, aunque esté en varios, y las que ya
  no están no cuentan. Si es un solo grupo, el número abre la lista de sus personas.
- Las que dejan de funcionar y no dicen quién las usa llevan la nota sin «Usada por», y se cuentan debajo: sus
  usuarios no salen en «Afecta a» hasta que alguien rellene su «Usada por».

Las aplicaciones retiradas no cuentan: ni salen ni llevan el fallo a las que dicen necesitarlas, porque no están en
marcha. La tarjeta «Dependencias» y el diagrama, en cambio, enseñan lo que dice cada «Depende de», también lo retirado.

## Máquina: «Si se para»

La tarjeta **Si se para** sale en las máquinas que tienen máquinas alojadas en ellas («Alojada en») o aplicaciones
desplegadas en ellas o en sus alojadas: un hipervisor, un servidor con aplicaciones... Un PC sin nada de eso no la
lleva.

- Cuántas máquinas alojadas en ella se paran con ella, sin las retiradas. «Ver las N» abre su lista; ya salen también
  en la tarjeta «Máquinas alojadas».
- **Dejan de funcionar**: las aplicaciones desplegadas en Producción en ella o en sus alojadas («desplegada aquí», «en
  srv-web») y las que las necesitan, como en «Si falla» de la aplicación («necesita WIKI», «a través de PORTAL»).
- **Afecta a**: los grupos de su «Usada por» y sus personas, contadas igual que en la aplicación.
- **En otros entornos**: lo desplegado en ella o en sus alojadas en Preproducción, Pruebas, Desarrollo o Formación, con
  su entorno. Se para también, pero no deja sin servicio a nadie: no cuenta para los grupos ni para las personas. Si
  una aplicación está aquí en Producción y en otro entorno, cuenta por la de Producción.

No se calcula lo que se queda sin red cuando se para un switch o un router: eso lo dicen sus pestañas **Puertos** y
**MACs vistas**.

## Persona: la página de usuario

La ficha de una persona reúne lo que tiene, de lo que es responsable y lo que tuvo: es su página de usuario.

Arriba, su login y su nombre, «Ya no está desde el…» si ya no está, y debajo su cargo, su empresa, su correo, su
teléfono y su móvil. El móvil es el de sus líneas móviles (la fila **Móvil** de Datos, detrás de Teléfono), no se
escribe a mano. Las pestañas son las de siempre, también **Préstamos**, con los que tiene por devolver.

A la izquierda, **Datos** (los grupos por su ruta, «Informática / Sistemas»; la sede y la ubicación) y
**Comentarios**. A la derecha:

- **Lo que tiene**: una tarjeta por cada cosa, con sus 10 primeras y «Ver las N» a su lista filtrada por ella.
  - **Máquinas** de las que es responsable, sin las retiradas, con su categoría, su IP principal y su estado.
  - **Periféricos** sin retirar de los que es responsable. Su «Ver las N» abre la lista de periféricos, que enseña
    también los retirados.
  - **Préstamos** sin devolver, con lo prestado, desde cuándo, la devolución prevista y su estado (**Vencido** en rojo
    si ya pasó), y el botón **Devolver**.
  - **Líneas móviles** que usa y no están de baja, con su número y el dispositivo en el que van.
  - **Licencias** vigentes, con su periodo (Desde y Hasta) y el botón **Liberar** de cada una.
  - Cada tarjeta lleva su botón de añadir (una máquina o un periférico con ella de responsable, un préstamo o una
    línea para ella, una asignación de licencia), que vuelve a su ficha al guardar. Una tarjeta sin nada solo sale a
    quien puede añadir.
- **De lo que es responsable**: aplicaciones (como responsable técnico o funcional), licencias, certificados, sedes,
  ubicaciones y grupos de personas, sin lo retirado, cada uno con sus 10 primeras y «Ver todo» a su lista filtrada.
- **Lo que tuvo**: cuántos préstamos ha devuelto y cuántas licencias ya terminaron, cada número enlazado a su lista.
- Las tarjetas que pongan otras partes del inventario y **Relacionado**.

Cada tarjeta sale solo a quien puede ver su tabla, y los botones solo a quien puede usarlos: con «Solo lectura» se ve
todo sin botones; con «Uso diario», con **Devolver**, **Liberar** y los de añadir
([Permisos y cuentas](permisos-y-cuentas.md)).

### Cuando alguien se va

Cuando una persona ya no está (Activo quitado) o tiene **Fecha de baja**, arriba de todo sale la tarjeta **Se va**:
«Ya no está desde el…», «Se va el…» o «Su fecha de baja fue el…, pero sigue como activa», y debajo:

- **Lo que todavía tiene y hay que recoger**: cuántas máquinas y periféricos sin retirar tiene a su cargo, cuántos
  préstamos sin devolver (en curso o vencidos), cuántas líneas móviles que no están de baja (activas o suspendidas) y
  cuántas licencias sigue teniendo después de su fecha de baja. Cada número abre su lista filtrada (la de préstamos,
  con «Por devolver»); el detalle de cada cosa está debajo, en «Lo que tiene».
  - Un préstamo deja de contar con **Devolver**, y una línea al pasarla a **Baja** o a otra persona.
- **De lo que sigue siendo responsable**: no hay que recogerlo, pero sí cambiar el responsable. El detalle está en
  «De lo que es responsable».

Las mismas personas salen en Inicio, en **Personas que se van con cosas**
([Primeros pasos](primeros-pasos.md#lo-que-enseña-inicio)).

#### Liberar sus licencias

El botón **Liberar sus licencias (N)** de la tarjeta «Se va» termina de una vez las licencias que sigue teniendo, como el
**Liberar** de cada asignación. Antes enseña cada una con el Hasta que va a recibir y pide confirmarlo:

- **Hasta** es su fecha de baja si la tiene (aunque sea más adelante) y, si no, hoy.
- Nunca antes del **Desde** de la asignación: una que empieza después de esa fecha recibe su Desde y queda como un
  periodo vacío, como al liberar una que aún no ha empezado.
- Solo cambia las vigentes que terminarían después: una que ya acababa antes de esa fecha se queda como estaba.
- Cada cambio queda en el historial de su asignación, con el motivo «Liberar sus licencias: se va …».

Las liberadas con una fecha de baja que aún no ha llegado siguen ocupando su puesto hasta ese día, pero ya no cuentan
como algo que hay que recoger. El botón solo sale a quien puede cambiar asignaciones de licencias
([Permisos y cuentas](permisos-y-cuentas.md)), y solo en la ficha de una persona que ya no está o tiene fecha de baja.

Una persona que se va no se borra si ha tenido préstamos o licencias, aunque estén devueltos o terminados: se perdería
quién tuvo cada cosa. «Borrar» dice qué lo impide; dale su fecha de baja y libera sus licencias.
