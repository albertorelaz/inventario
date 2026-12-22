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

![La página de importar, con una plantilla elegida](img/importar.png)

- **Una por página**. Las máquinas van **en una sola hoja, «Máquinas»**, con su [categoría](categorias-y-menu.md) en
  una columna (tiene que existir; vacía, sin categoría) y todas las columnas de una máquina, en el orden de la ficha
  ([ver abajo](#la-hoja-máquinas)). También hay plantillas propias para los periféricos (una para todos, con su tipo en
  una columna: ver [Periféricos](perifericos.md#importar-y-exportar)), personas, aplicaciones, despliegues, licencias,
  asignaciones de licencias, certificados, direcciones IP, el resultado de un escaneo de la red (entra en la cola de
  [equipos descubiertos](equipos-descubiertos.md#importar-un-resultado-de-escaneo)), el catálogo del software y el
  software de cada máquina (Máquina, Software y Versión: lo que no está en el catálogo, se crea, con aviso). Las demás
  páginas (sedes, ubicaciones, segmentos, rangos, fabricantes, MACs, accesos...) tienen la suya, sacada
  de su formulario de alta.
- **En Excel**: cada plantilla es una hoja con su nombre. Las cabeceras obligatorias van en azul oscuro y con `*`. Al
  pinchar en una celda sale qué va en ella, su formato y un ejemplo. Las columnas con lista desplegable solo admiten
  esos valores, salvo estas: Fabricante (si no existe, se crea, también en las plantillas de Modelos de equipo y de
  Sistemas operativos), el
  proveedor (Proveedor o soporte, la Empresa de una persona: un proveedor que no existe también se crea), Alojada en
  (el equipo físico puede venir en otra fila de la misma hoja), en las licencias, Departamento y Para la aplicación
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
  nombre no se leen. Las que tuvo una plantilla se siguen leyendo como la de hoy, y la revisión lo dice («Hoja con el
  nombre de antes: se lee como «Personas».»): la de antes «Usuarios» es la de Personas, y las de antes Monitores,
  Cámaras, Micrófonos y Otros periféricos son la de Periféricos con su tipo puesto en todas sus filas («..., con Tipo
  «Monitor».»).
- **El orden de las columnas da igual**, y las mayúsculas, las tildes y el `*` de las cabeceras también. También se
  lee el nombre del campo de una columna (`memoria_mb`), y la revisión dice qué cabecera se ha leído así.
  Una columna que no es de la plantilla **bloquea su hoja**: la revisión la enseña y la hoja no se importa hasta que
  la marques «Ignorar» (sus datos no se leen) o la corrijas en el fichero; así no se pierde nada sin que lo sepas. Si
  a la hoja le falta una columna obligatoria, sus filas nuevas dan error; las que ya están se pueden cambiar sin ella
  (en «Altas y cambios»).
- **La columna ID**, la primera, la pone la exportación: la tabla, el número de la fila y la instalación
  (`sede-3@…`). Con ella se reconoce cada fila aunque cambie lo demás: así se renombra en «Altas y cambios». En lo
  nuevo, déjala vacía. Un ID de otra tabla o de una fila que ya se borró es un error de la fila; uno de otra
  instalación no vale aquí y la fila se busca por lo demás (su nombre, su login...).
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
  solo por su nombre, que no se repite en toda la base aunque estén dentro de grupos distintos (sin mirar mayúsculas
  ni tildes). Así los escribe la exportación y la lista desplegable, y así se buscan en todas las columnas que nombran
  un grupo: su «Dentro de» en la plantilla «Grupos de personas», los Grupos de una persona, el Departamento de una
  licencia, «Usada por» de una aplicación y las de cualquier otra plantilla. Un grupo que crea una fila de más arriba
  (o la hoja «Grupos de personas») del mismo fichero se cita igual, por su ruta o por su nombre. Si no se encuentra,
  el error dice por qué: la «/» va pegada («Informática/Sistemas» es un nombre: los niveles se separan con « / »),
  ese nombre está en otro sitio (y dónde), o no hay ninguno.
- **Las personas** (el responsable de una aplicación, de una licencia o de un certificado, a quién se asigna una
  licencia, el usuario de un equipo...), por su login, su nº de empleado o código o su correo: si no hay ninguna con
  ese login, la de ese código, y si tampoco, la de ese correo (gana el primero; si dos tienen lo que encuentra, como
  un correo compartido, es un error que las nombra). También «login · nombre», como se ven en la web, y las que no
  tienen login, por su nombre, si no hay otra sin login que se llame igual. La exportación escribe a cada una por lo
  primero que tenga de login, código y correo (no se repite entre personas: así vuelve a su sitio aunque otra con
  login tenga el mismo código o el mismo correo) o, si no tiene ninguno, por su nombre. Una persona que ya no está
  (Activo = No) se acepta, con el aviso «... ya no está». **El responsable de una sede, de una ubicación o de un
  grupo de personas** (y cualquier otra columna de una plantilla sacada de su formulario que nombre a una persona) se
  escribe igual, y su lista desplegable da a cada una por lo que escribe la exportación; ahí, la que ya no está no se
  ofrece para lo nuevo, como en el formulario de la web.
- **Las máquinas**, por su nombre, que solo es único entre las que no están retiradas (así se puede reutilizar el
  nombre de un equipo retirado). En toda columna que nombra una máquina (la de una IP, el software instalado, un
  despliegue, «Desplegada en», una asignación de licencia, «Instalado en» de un certificado, los puertos, la tabla de
  MACs, los enlaces, el servidor DHCP de un rango, una MAC, un acceso...) se busca primero entre las que no están
  retiradas; si no hay ninguna, la que crea una hoja de máquinas del mismo fichero; y si tampoco, entre las retiradas,
  con el aviso «... está retirada». Una retirada que se llama como otra en uso se escribe **«Nombre (retirada)»**, que
  es como sale al exportar. Si hay varias retiradas con el mismo nombre, la fila da error: cámbiale el nombre a una en
  su ficha. En las plantillas sacadas de un formulario (rangos, MACs, accesos...), lo retirado se encuentra igual, pero
  en lo nuevo manda el formulario, que no lo ofrece.
- **Lo que apunta a otra tabla**, por su nombre: la ubicación, el clúster (las personas y las máquinas, como dicen los
  puntos de arriba). En la hoja «Periféricos», la columna Usuario de antes es hoy **Responsable** (la cabecera
  «Usuario» se sigue leyendo). Si dos sedes tienen una ubicación con el mismo nombre, escribe «Sede · Ubicación» (en
  la hoja de los periféricos y en la de las personas, la ubicación va por su ruta dentro de la sede de su columna
  Sede, «Edificio B / Planta 1», o con la sede delante: «Sede central · Edificio B / Planta 1»); si dos
  licencias son del mismo producto, «Producto · Nº de contrato» (así salen en la exportación y en la lista
  desplegable). Con el producto solo se usa la que no tiene contrato, con el aviso «Hay más licencias «...»: se usa la
  que no tiene contrato»; si todas tienen contrato, la fila da error y dice cómo escribir cada una. Vale también para
  las licencias que crea la hoja de licencias del mismo fichero. En la plantilla de ubicaciones, «Dentro de» va con
  su ruta dentro de la sede de la fila, «Edificio B / Planta 1» (o «Sede central · Edificio B / Planta 1»), y así la
  exporta.
- **Nunca pongas contraseñas ni claves**: solo dónde están guardadas.

Hasta 200 filas con datos (y 5 MB) se revisan al momento; con más, y siempre al fusionar o sobrescribir un Excel de
varias hojas, en segundo plano, con su progreso en la página de la importación (se puede salir de ella y volver, o
pararlo), y al pulsar **Importar** se importan también en segundo plano: la página dice «Importando» y, al acabar, el
resultado (hasta 200 filas por tipo y por hoja; todo, en **Descargar el resultado**). Si la importación falla o se
interrumpe, no se guarda nada y la página ofrece **Volver a importar**; si el inventario ha cambiado desde la
revisión, se revisa otra vez y luego vuelves a pulsar Importar. Lo que llega mientras otra importación está en marcha
espera en la cola ([Ficheros grandes: en segundo plano](#ficheros-grandes-en-segundo-plano)). Como mucho, 50.000
filas con datos por fichero, entre todas sus hojas (lo cambia `INVENTARIO_MAX_FILAS_IMPORTACION` en el `.env` del
servidor), y 20 MB (descomprimido, un `.xlsx` es un zip: hasta 500 MB, y 64 MB entre sus textos y sus estilos; si
no, «demasiado grande por dentro»). Si tienes más, divídelas en varios ficheros. Un `.xls` antiguo, ábrelo en Excel y guárdalo como
`.xlsx`.

### Lo que tiene que existir antes

Las plantillas de máquinas, periféricos, usuarios, aplicaciones, licencias, certificados e IPs buscan las
ubicaciones, los departamentos, los clústeres y las etiquetas en lo que ya hay en el inventario: impórtalos antes, en
otro fichero, o en otra hoja del mismo Excel (en una [importación
global](#la-importación-global-y-el-orden-de-las-hojas), lo de antes de las máquinas ya está guardado cuando se revisan
las demás hojas). Dentro de un mismo fichero también se encuentra:

- lo que crea otra hoja de usuarios, máquinas o aplicaciones: el usuario de un PC nuevo (una persona, por su login,
  su código o su correo, aunque cambien las tildes), el hipervisor de una máquina virtual, la aplicación de la que
  depende otra o para la que es una licencia, las personas y máquinas a las que se asigna una licencia, la máquina de
  una IP de la hoja Direcciones IP (que se lee después de todas las de máquinas);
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

En las licencias, «Asignada a personas» (cada persona, como en las demás columnas) y «Asignada a máquinas» (los
nombres) solo añaden: a cada persona o máquina de la celda que no la tiene ahora se le asigna desde hoy (si la hoja de
asignaciones del mismo fichero ya se la da, con su periodo, no se repite). Nunca quitan ninguna: para eso, «Liberar»
en la ficha de la licencia; «(borrar)» no vale en ellas. En «Altas y cambios», la revisión enseña a quién se le asigna
y avisa si así pasa de sus puestos. Al exportar, llevan solo a quien la tiene ahora; las terminadas salen en la hoja de
asignaciones. Una máquina en «Asignada a personas» es un error: va en «Asignada a máquinas» (y un nombre que es de
varias personas, un error que las nombra). El departamento (un grupo de personas) va por su ruta o por su nombre y
«Para la aplicación», por el de la aplicación. «Periodicidad del pago» vacía es Anual (Único si la licencia es
perpetua); el coste anual no se importa: se calcula con el importe y la periodicidad.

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
que es lo mismo que una fila nueva de una hoja de antes (la misma máquina en «Máquinas» y en una hoja de antes como
«Sobremesa», por su nombre), sale **Completa**: pone lo que la primera dejó vacío, añade sus etiquetas, sus MACs, su
acceso y su software, pone su IP principal si aún no tiene ninguna, y se guarda con ella. Si dice otra cosa que la primera en una columna que traen las dos (otro nº
de serie, otra categoría, otro tipo de periférico), es un error: serían dos cosas distintas con la misma clave. Dentro
de una misma hoja, dos filas de lo mismo siguen siendo un error.

### La hoja «Máquinas»

Todas las máquinas van en una sola hoja, con estas columnas (en este orden): Nombre, Física o virtual, Categoría,
Estado, Fecha de baja, Descripción, Responsable, Departamento, Criticidad, Sistema operativo, Clúster, Alojada en,
Sede, Ubicación,
Fabricante, Modelo, Nº de serie, Nº de inventario, IMEI, IMEI 2, Proveedor, Fecha de compra, Fin de garantía, CPU,
Memoria (GB), Disco (GB), Almacenamiento, Usuario admin, Entrada en el gestor de contraseñas, IP principal, VRF de
la IP principal (solo con «Usa VRF»), MACs, Software, Acceso, Perfil de acceso, Excluir del descubrimiento, Etiquetas, Comentarios y los [campos
personalizados](campos-personalizados.md) (los generales y los de cada categoría; estos no se marcan como obligatorios
en la cabecera: lo son solo en las filas de su categoría, y un valor en una fila de otra categoría es un error de esa
celda; con `importa_global` entra tal cual). Al exportar salen además, sin leerse al importar, Tipo de categoría (De usuario, Servidor,
Comunicaciones y seguridad o Dispositivo: el de su categoría), Visto por última vez y Origen del alta (este sí lo lee `importa_global`).

- **IMEI** e **IMEI 2**: sus 15 cifras, con espacios, guiones o puntos o sin ellos (se guardan sin ellos); tienen
  que llevar su dígito de control, y ninguno puede ser el IMEI ni el IMEI 2 de otra máquina.
- **Proveedor**: si no está en Catálogos → Proveedores, se crea, con el aviso «Se creará el proveedor…» (hace falta
  el permiso de crear proveedores, que «Uso diario» no tiene).
- **Entrada en el gestor de contraseñas**: dónde están sus credenciales (la ruta o el título de la entrada), nunca la
  contraseña. La columna «Credenciales admin OK» de los ficheros de antes ya no existe: la hoja se bloquea hasta
  marcarla «Ignorar» en la revisión.

- **Categoría**: la de su opción del menú (Portátil, Servidor, Switch...); tiene que existir. Desde la lista de una
  categoría (la opción del menú), el botón Importar la pone en todas las filas, también en las que ya están (en «Altas
  y cambios», «Categoría: Sobremesa → Portátil»), como cualquier [valor fijo](#desde-una-lista-filtrada).
- **Cómo se reconoce cada fila**: por su ID y, si no lo lleva, por su nombre (ver [Cómo se sabe que ya
  está](#cómo-se-sabe-que-ya-está)).
- **Responsable** (la antigua «Usuario»): la persona, por su login (sin login, por su nombre), como en las demás
  columnas que nombran a una persona; puede ser una de la hoja «Personas» del mismo libro. **Departamento**: el grupo
  de personas, por su ruta («Informática / Sistemas») o solo por su nombre; tiene que existir o venir en la hoja
  «Grupos de personas». Los dos se cambian también en una máquina que ya está, como las demás columnas.
- **Ubicación**: por su ruta en la sede de la fila («Planta 1 / Despacho»), o «Sede · ruta» si la fila no lleva sede
  o la ubicación es de otra. Así se exporta.
- **Alojada en**: el equipo físico (sin retirar, de una categoría de tipo Servidor) donde está una máquina virtual, por
  su nombre. Puede ser otra fila de la misma hoja, también más abajo: se aloja al acabar la hoja. Su **Clúster** es el
  de su anfitrión: si la fila trae otro, se avisa y se pone el del anfitrión.
- **Perfil de acceso**: por su nombre (también en la hoja de los clústeres). Los perfiles no van en el Excel (sus
  claves no salen de la instalación): uno que no existe es un error en una hoja suelta, y en el Excel entero (varias
  hojas, `importa_global`, sobrescribir o fusionar) un aviso, con la celda vacía; en una máquina que ya está, no
  cambia el suyo. Crea antes los perfiles a mano en la web y se enlazan solos por su nombre.
- **MACs** (la antigua «MAC»), varias separadas por comas, y **Acceso** (las antiguas «URL de la aplicación» y «URL de
  gestión») **solo añaden**: en una máquina que ya está, se le añaden las que no tiene, y nunca se quita ninguna
  («(borrar)» no vale: se quitan en su ficha). El acceso es web si empieza por `http://` o `https://`. Una MAC que ya
  estaba registrada sin máquina se le asigna (con aviso); la de otra máquina es un error. Se exportan todas; en el
  Excel global va vacía: viajan en la hoja MACs, con su descripción.
- **CPU** (la antigua «vCPU»), **Memoria (GB)** y **Disco (GB)**: los mismos en físicas y virtuales, con decimales
  si hace falta. La memoria y el disco se guardan en MB: los GB se multiplican por 1024 y se redondean al MB, con un
  aviso si no dan un número exacto de MB o si el valor es poco probable (memoria por debajo de 0,5 GB o por encima de
  64 TB, disco por debajo de 1 GB o por encima de 100 PB: quizá estaba en otra unidad); se guarda igual. Las
  cabeceras de antes se leen con su unidad: «RAM (GB)» en GB, y «Memoria (MB)» y «Disco (MB)» en MB. Una hoja de antes
  que trae las dos («RAM (GB)» y «Memoria (MB)», o «Disco (GB)» y «Disco (MB)») se lee entera: en cada fila vale la
  que dice algo y, si las dos dicen cosas distintas, la de su tipo (GB en una física, MB en una virtual), con aviso. Al
  exportar salen en GB, exactos y sin ceros de sobra (12,5), para que vuelvan igual.
- **Sistema operativo** (la antigua «Versión (firmware)»): uno del catálogo, por su nombre o por uno de sus «Textos
  que lo identifican», sin mirar mayúsculas, tildes ni signos. Uno que no existe es un error (no se crea de pasada:
  su familia es obligatoria); vale el que crea la hoja «Sistemas operativos» del mismo fichero. Sale su nombre.
- **Software**: el del catálogo, separados por comas y escritos como se ven en la web («Tomcat 9.0.85»), o solo por
  su nombre si no hay dos versiones de él; tiene que estar en el catálogo (lo que no está lo crea la hoja «Software
  instalado»). Solo añade, como la MAC, con origen «Importación». En el Excel global va vacía: viaja en la hoja
  «Software instalado» (ver [Máquinas](maquinas.md#el-software)).
- **IP principal** (la antigua «IP»): pasa a ser la principal de la máquina, también en una que ya está. Si estaba
  registrada sin máquina, se le asigna; si ya es suya, se marca como la principal; si es nueva, se crea; si es de otra
  máquina, es un error. `(borrar)` la deja sin IP principal (la IP sigue siendo suya). Con «Usa VRF», **VRF de la IP
  principal** dice en qué VRF está (vacía: la tabla global). En una fila «Completa», se pone si la máquina aún no
  tiene ninguna. Si en el mismo Excel la hoja Direcciones IP marca otra como Principal, gana esa (con aviso). En el
  Excel global van vacías: la principal viaja en la hoja Direcciones IP.
- **Las hojas de antes, una por categoría** («Portátil», «Servidor», «Licencias (máquinas)»...; y «Máquinas sin
  categoría»), se siguen leyendo: cada una como la hoja «Máquinas» con su categoría puesta en todas sus filas (una
  celda que dice otra categoría es un error). La revisión avisa: «Hoja con el nombre de antes: se lee como «Máquinas»,
  con Categoría «Portátil»». Su nombre era el de la categoría sin lo que no cabe en el de una hoja de Excel
  (`[ ] : * ? / \`), en 31 caracteres y, si así coincidía con otra hoja, con « (máquinas)» detrás. El nombre de hoy
  de otra hoja les gana: una categoría que se llamara «Licencias» se lee en «Licencias (máquinas)».

### La importación global y el orden de las hojas

Un Excel con más de una hoja de plantilla (la plantilla global, rellena, o el de `exporta_global`) es una
**importación global**: se sube igual, en la página de importar, y se revisan todas las hojas juntas. Es **todo o
nada**: si alguna fila tiene errores no se importa nada (la revisión dice cuántas fallan en cada hoja, con un enlace a
cada una, y deja descargarlas con el motivo), y si algo falla al guardarse se deshace todo. Un CSV o un Excel de una
sola hoja no: sus filas con errores no se importan y las demás sí.

Las hojas se revisan y se importan en el orden en que dependen unas de otras, sea cual sea su orden en el fichero
(la página de importar lo enseña en «Orden en que se importan las hojas», y la plantilla global trae sus hojas en ese
orden y lo explica en su Léeme):

1. las categorías de máquina y los tipos de periférico;
2. los campos personalizados (nombran categorías);
3. los demás catálogos: fabricantes, modelos de equipo, sistemas operativos, etiquetas, proveedores (llevan
   etiquetas), tipos de ubicación y VRF;
4. las sedes, las ubicaciones, los grupos y las personas;
5. los clústeres y los segmentos;
6. las máquinas (en su hoja, los anfitriones antes que sus máquinas virtuales), los periféricos, las líneas móviles
   (nombran su dispositivo y su operador) y los préstamos (nombran lo prestado y a quién);
7. los rangos de IPs y las direcciones IP;
8. las aplicaciones, las licencias, los certificados, el software, los despliegues, las asignaciones de licencias y
   el software instalado;
9. los puertos abiertos, las MACs y los accesos.

Una fila puede nombrar lo que crea una hoja anterior del mismo fichero. **Lo que crea una hoja de después no se
encuentra**: es un error de su fila. En la hoja «Máquinas», una virtual puede ir antes que el equipo donde está
alojada: se aloja al acabar la hoja. Las hojas de antes de las máquinas (una por categoría) van en el orden del
fichero: una máquina virtual de «Servidor» alojada en un equipo nuevo de una hoja «Hipervisor» que va detrás es un
error; ponlas en la hoja «Máquinas» o la del equipo delante.

**El responsable de una sede, de una ubicación o de un grupo de personas** (una persona) no cambia ese orden: las
personas van detrás (ellas nombran sus sedes, sus ubicaciones y sus grupos). Por eso, **puede ser una persona que da
de alta la hoja «Personas» del mismo fichero**: la sede, la ubicación o el grupo se crean sin él y se pone al acabar
de importar, cuando ya están las personas. Vale igual en la página de importar (también al fusionar: «Responsable:
(vacío) → ana.gil (lo crea la hoja «Personas»: se pone al acabar)»), con `importa_global` y al sobrescribir, así que
lo exportado vuelve entero. La revisión lo avisa en su fila («Responsable: «ana.gil» lo crea la hoja «Personas» de
este fichero (fila 7): se pone al acabar de importar.») y, si la fila de esa persona tiene errores, la que la nombra
también («no se ha creado «ana.gil» (la fila 7 de la hoja «Personas»: mira su fila)»), y no se importa nada. Como
en su formulario, en la página de importar y al fusionar no se le da a quien ya no está (Activo = No), aunque la cree
el mismo fichero («Esa opción no se puede elegir: ya no está o no existe.»); `importa_global` y sobrescribir lo
cargan tal cual. En el historial, el alta sale sin responsable y, en la misma importación, el cambio que lo pone. En un CSV o en un Excel de
una sola hoja, la persona tiene que estar ya en el inventario.

**Las categorías de máquina y los campos personalizados que crea el propio fichero** valen ya en las hojas de
después: la columna Categoría de la hoja «Máquinas» la encuentra (y la hoja de una categoría con su nombre se
reconoce) y la columna de un campo personalizado nuevo se lee como las demás (no es una cabecera desconocida), también
en los catálogos, que van detrás. Para eso, en una importación global las hojas de antes de las máquinas (de las
categorías a los segmentos) se guardan una a una al revisarlas, y las de las máquinas y lo de después se revisan todas
antes de guardar nada. Al comprobar, lo guardado se deshace al acabar: no queda nada hasta que importas. Las hojas de
las categorías y de los tipos de periférico van delante de la de los campos personalizados: si traen la columna de un
campo personalizado suyo que crea el mismo fichero, se leen primero sin ella y, después de los campos personalizados,
otra vez con ella (en la revisión salen una sola vez, con lo que dicen las dos).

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
  una de esas personas sale en otra hoja por su nombre (el Responsable de una máquina), su fila da error: habría dos
  que se llaman igual. Mira las altas en la revisión (o con `importa_global --fusionar --simular`) antes de importar;
  para volver a cargar el Excel de otra instalación en una que ya lo tiene, usa **Sobrescribir**.
- **Sobrescribir** (solo un administrador, un superusuario) borra todo el inventario y carga el del Excel, como en
  una instalación nueva y vacía (la columna ID no se mira y lo que trae entra tal cual, como con
  `importa_global`). La revisión dice cuántas filas de cada tabla se borrarán, qué se quedará vacío porque el Excel no
  trae su hoja (también las máquinas de una categoría sin hoja) y enseña las filas del Excel como nuevas; no borra
  nada: lo deshace al acabar. Para hacerlo, escribe **SOBRESCRIBIR** en la casilla de la confirmación. El borrado y la
  importación van en un solo paso: si el Excel tiene un error, o algo falla al guardarse, **no se borra nada**. Antes
  de guardar se hace una **copia cifrada** de toda la base, como las copias diarias (se abre con la clave de las
  copias y su contraseña y se restaura igual: [Copias de seguridad](copias.md)); si en el servidor no se puede hacer,
  la revisión lo avisa, el botón no deja seguir y no se borra nada. Se quedan las cuentas de la aplicación, los Ajustes
  (si el Excel trae la hoja «VRF», se marca «Usa VRF»; el servidor de Nagios guardado se vacía, porque era una máquina
  del inventario), el historial (lo borrado queda en él como baja, con el motivo «Sobrescribir (fichero)»), las notas
  (en el [registro de cambios](historial.md), junto a la baja de su objeto), las importaciones, las categorías de
  máquina y los tipos de ubicación y de periférico (el Excel los pone al día) y lo que no va en el Excel y no depende
  del inventario (los avisos del escáner). Lo quitado en [Elegir qué va a Nagios](nagios.md#elegir-qué-va-a-nagios)
  (máquinas, puertos, URL y certificados) se vacía con el inventario; las comprobaciones quitadas, no. El resultado
  dice lo borrado y dónde está la copia.
- También puedes quedarte en **Solo altas**: solo se añade lo nuevo y lo que ya está no se toca, aunque el Excel diga
  otra cosa.

Un CSV o un Excel de una sola hoja no pregunta nada (no se puede sobrescribir con él). Fusionar y Sobrescribir se
revisan (y su revisión se guarda) y se importan en segundo plano (la copia cifrada de Sobrescribir la hace el proceso
de tareas), con su progreso en la página de la importación, y siguen valiendo los límites de la página (20 MB y
50.000 filas con datos): con más, desde el servidor, con `importa_global --fusionar` o `--sobrescribir`
([El Excel de inventario](#el-excel-de-inventario-todo-de-una-vez)).

**La copia que hace la aplicación** necesita, en el servidor de la aplicación, `pg_dump` y `gpg`, el fichero con la
clave pública de las copias (con ella solo se cifra) y una carpeta en la que pueda escribir, donde la deja
(`inventario_antes_de_sobrescribir_<fecha>.dump.gpg`). En Docker ya está: la imagen lleva `pg_dump` y `gpg`,
`actualizar.sh` prepara `clave-copias/` y `copias/` en la carpeta de la instalación y `compose.yaml` se las da a los
contenedores tareas (el que sobrescribe desde la página) y web ([Copias de seguridad](copias.md)). Fuera de Docker van en el `.env`:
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

### Préstamos y líneas móviles

- **Préstamos** (hoja «Préstamos», en la sección Personas): una fila por préstamo, con la **Máquina** o el
  **Periférico** (uno de los dos) y la **Persona**, escritos como en cualquier plantilla: la persona por su login o
  como sale en la lista, el periférico por su nº de inventario o, si no tiene, por su nº de serie (si dos tienen ese
  nº de serie, es un error de la fila). **Desde** vacía es hoy. Lo que no se presta (un
  servidor), lo retirado y dos préstamos sin devolver de una misma cosa (o dos que se solapan, también en el mismo
  fichero) son un error de la fila, como en la web. **Estado** (En curso, Vencido o Devuelto) se calcula: solo sale al
  exportar y al importar no se lee. Para devolver uno, pon su **Devuelto el** en «Altas y cambios».
- **Entregado por** es la cuenta que registró el préstamo (ver [Préstamos](prestamos.md#quién-lo-entregó)). En una
  hoja o un CSV sueltos no se lee: es quien importa. Al importar el Excel entero (`importa_global`, también con
  `--fusionar` y `--sobrescribir`, y «Sobrescribir» en la página de importar) se lee: la cuenta con ese usuario, si
  existe en la instalación; si no, queda vacío, con un aviso. En un Excel de varias hojas subido en la página de
  importar, igual, pero solo si quien importa es administrador. Un préstamo que ya está nunca cambia de Entregado por.
- **Líneas móviles** (hoja «Líneas móviles», en Todo el inventario): el **Número** en formato internacional, con el
  prefijo del país (con espacios es el mismo). El **Operador** es un proveedor: si no existe, se crea al importar,
  con un aviso, si quien importa puede dar de alta proveedores (si no, es un error de la fila). El **Coste mensual**
  se escribe con el separador decimal de [Ajustes](ajustes.md#formato), con la moneda o sin ella (`12,50 €`). Una
  fila de baja con un número que tiene una línea viva es otra línea, que entra ya de baja (con un aviso): para dar de
  baja aquella, exporta la lista, cambia su Estado a Baja y súbela en «Altas y cambios» con su columna ID. Varias
  líneas de baja pueden tener el mismo número y la misma fecha de baja (o ninguna, si se dieron de alta ya de baja):
  en una hoja suelta, dos filas así son «Repetida en el fichero»; en el Excel entero vuelven todas, cada fila la suya.

## Subir y revisar

Sube el fichero en la página de importar y pulsa **Comprobar**. Comprobar no guarda nada: enseña qué pasaría con cada
fila.

- **El modo**, con la casilla **Altas y cambios** al subirlo:
  - sin marcar, **Solo altas** (lo normal): solo se añade lo nuevo; lo que ya está en el inventario no se toca;
  - marcada, **Altas y cambios**: además, lo que ya está se cambia con lo que diga el fichero (ver
    [Cambiar lo que ya está](#cambiar-lo-que-ya-está)).

- Un Excel dice solo de qué plantilla es cada hoja.
- Un CSV es una sola hoja: elige su plantilla en «Si es un CSV, ¿de qué plantilla?». Si conserva el nombre con el
  que se descargó, el de la plantilla (por ejemplo `plantilla_maquinas.csv`) o el de una exportación
  (`maquinas_20261122.csv`), se reconoce solo. Desde el botón Importar de una lista, la plantilla ya va
  elegida. El separador (`;`, `,` o tabulador) y la codificación (UTF-8 o la de Windows) se averiguan solos.

### Desde una lista filtrada

El botón **Importar** de una lista lleva sus filtros. Los que son una columna de su plantilla (la máquina en las MACs
o en los accesos de una máquina, la aplicación en sus despliegues, la licencia en sus asignaciones, el tipo en la
lista de un tipo de periférico, la ubicación con su sede en los periféricos de una ubicación...) **se ponen en
todas las filas** de la hoja de esa plantilla, y la página de importar lo dice antes de subir nada («Importar sin
valores fijos» los quita):

- en una celda vacía (o si la hoja no trae esa columna), se pone lo de la lista;
- también en las filas que ya están: en «Altas y cambios» sale como cambio y se guarda (una MAC que era de otra
  máquina pasa a esta: «Máquina: srv-web → OFICINAPC042»), igual que si se escribiera en su celda;
- una celda que dice otra cosa es un error de esa fila.

Un filtro con varias opciones marcadas no se pone: no hay una sola que poner.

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
| Máquinas | El nombre, sin mirar mayúsculas: la que no está retirada que se llama así (el nombre no se repite entre ellas). Si solo se llama así una retirada, la fila que dice «Retirada» es esa (si son varias, hace falta su ID) y la que no, una máquina nueva con ese nombre, con un aviso. Ni la MAC ni el nº de serie ni el de inventario dicen qué máquina es: la MAC o el nº de inventario de otra máquina (o el inventario de un periférico), y el nº de serie de otro equipo físico, son un error de la fila (en las virtuales, el nº de serie se puede repetir) |
| Periféricos | El nº de inventario y, si la fila no lo trae (o trae uno que no está), el nº de serie, entre los que no tienen nº de inventario; el nº de serie de uno que tiene otro nº de inventario es otro periférico (con aviso). Sin ninguno de los dos, se avisa de que no se puede saber |
| Grupos de personas | Su «Dentro de» y su nombre. Otro que se llama igual en otro sitio es un error de la fila, que dice dónde está y propone un nombre compuesto con el del grupo que lo contiene («Informática - Secretaría»): el nombre no se repite en toda la base. Con la columna ID, la fila es ese grupo aunque su «Dentro de» diga otro sitio: en «Altas y cambios», se cambia de sitio (ver [Cambiar lo que ya está](#cambiar-lo-que-ya-está)) |
| Personas | Lo primero que tenga la fila de login, nº de empleado o código y correo: la persona que se reconoce por lo mismo o, si no hay, la única que lo tiene (con varias, es un error). Una fila con login es otra persona si ese login no está, aunque comparta el código o el correo. Sin ninguno de los tres (ni su ID) se crea, con un aviso: al volver a importarla solo se reconocerá por el ID que le pone la exportación |
| Aplicaciones | El nombre |
| Despliegues | La aplicación, la máquina, el entorno y la función |
| Licencias | El producto con el nº de contrato o referencia, sin mirar mayúsculas (vacío cuenta como uno más: no puede haber dos del mismo producto sin él) |
| Asignaciones de licencias | La licencia, la persona o la máquina y el Desde (la de ahora y otra que empieza más adelante son dos); y una que ya ha empezado y sigue (sin Hasta, o con Hasta más adelante), también si esa persona o máquina la tiene ahora aunque desde otro día. Dos de la misma licencia y la misma persona o máquina no empiezan el mismo día |
| Certificados | La huella SHA-256 o, sin ella, el nombre (CN) con la fecha de caducidad y el nº de serie (vacío cuenta como uno más), escritos como sea |
| Campos personalizados | La tabla y el nombre, sin mirar mayúsculas (no se repiten en una tabla). En «Altas y cambios», la misma fila con otra categoría o con otro tipo de periférico es ese campo, que cambia (ver [Campos personalizados](campos-personalizados.md#en-la-plantilla)) |
| Direcciones IP | La dirección, en su VRF |
| Puertos abiertos | La IP (en su VRF), el puerto y el protocolo. Lo que ya está no se toca, tampoco en «Altas y cambios», salvo en un resultado de escaneo (sin la columna Estado), que lo da por visto otra vez: ver [Puertos abiertos](escaner.md#puertos-abiertos) |
| Puertos | La máquina y el puerto. En «Altas y cambios», uno con un enlace o con MACs vistas no se pasa a otra máquina: se da de alta en la otra |
| Tabla de MACs de switch | El switch, el puerto, la MAC y la VLAN (también sin puerto o sin VLAN). La que ya está pone al día cuándo se vio, en los dos modos; su Fecha no se cambia celda a celda (ver [Puertos, tabla de MACs y enlaces](#puertos-tabla-de-macs-y-enlaces)) |
| Enlaces | Los dos equipos con sus puertos, en cualquier orden (A y B al revés es el mismo, también en «Altas y cambios»: no cambia de lado) |
| Resultado de escaneo | En la cola de equipos descubiertos: la MAC o, sin MAC, la IP (en su VRF). El que ya está se pone al día al importar, como visto otra vez |
| Líneas móviles | El número, escrito como sea (`+44 7700 900123`, `0044 7700 900123`...): una fila que no es de baja es la línea con ese número que no está de baja; una de baja, la de baja con ese número y esa fecha de baja. Para dar de baja una línea con un fichero, usa la columna ID de una exportación (ver [Préstamos y líneas móviles](#préstamos-y-líneas-móviles)) |
| Préstamos | Lo prestado (la máquina o el periférico), la persona y el Desde: no puede haber dos préstamos así |
| Categorías de máquina | El nombre, sin mirar mayúsculas ni tildes («portatil» es «Portátil»). «Se presta» vacía es la de su tipo |
| Las sacadas de un formulario | Lo que no se puede repetir en esa tabla: la red de un segmento (en su VRF), la primera dirección de un rango, la dirección de una MAC, el nombre de una sede, el de una ubicación en su sede y su «Dentro de»... |

No importan las mayúsculas ni la forma de escribir una MAC o una IP.

### Los errores más comunes

- **Falta (es obligatoria)**: una columna con `*` vacía.
- **«...» no es una fecha (dd/mm/aaaa)**, **no es un número**, **no es una MAC**, **no es Sí ni No**: el valor no
  tiene el formato de su columna.
- **No hay ninguna persona con el login, el código o el correo...**, **no hay ningún grupo de personas...**, **no
  existe la ubicación...**, **no existe el clúster...**, **no existe la etiqueta...**: lo que nombra tiene que existir
  en el inventario (o crearse en otra hoja del mismo fichero, ver arriba).
- **Hay varias personas con...** (el mismo correo o el mismo código) o **hay varias personas sin login que se llaman
  ...**: la celda no dice cuál es; escribe su login (o ponle a la persona un login o un código).
- **... está retirada...**: una sede o una ubicación retiradas (o una ubicación de una sede retirada) no se pueden
  poner en lo nuevo; tampoco salen en las listas de la plantilla, como en el formulario. Lo que ya está en ellas sale
  como «Ya está».
- **Hay varias máquinas que se llaman ...** (en uso) o **hay varias máquinas retiradas que se llaman ...**: la celda no
  dice cuál es; cámbiale el nombre a una en su ficha (una retirada que se llama como otra en uso se escribe «Nombre
  (retirada)»).
- **No se ha creado «...» (la fila ... de la hoja «Personas»: mira su fila)**: el responsable de una sede, una
  ubicación o un grupo es una persona de la hoja «Personas» del mismo fichero, y su fila tiene errores (ver
  [La importación global y el orden de las hojas](#la-importación-global-y-el-orden-de-las-hojas)).
- **La IP ... ya es de ...**: esa IP está registrada con otra máquina.
- **Repetida en el fichero**: el mismo nombre de máquina, MAC, nº de serie, nº de inventario, login, correo o IP en
  dos filas (o el mismo puerto, MAC vista o enlace, o un puerto en dos enlaces). La segunda es un error, para no
  crearlo dos veces (salvo si está en una hoja de después y lo completa: ver arriba).
- **Dice «…», y la lista filtrada desde la que se importa pone «…»**: la celda no es lo que fija la lista (ver
  [Desde una lista filtrada](#desde-una-lista-filtrada)).
- **No tienes permiso para...**: quien importa no puede dar de alta eso (ver
  [Permisos y cuentas](permisos-y-cuentas.md)). También poner, cambiar o vaciar el «Perfil de acceso» de una máquina
  o de un clúster sin poder cambiar los perfiles ([SNMP](snmp.md#quién-decide-adónde-van-las-claves)).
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
- **«...» ya no está**: una persona con Activo = No (el responsable, a quién se asigna...). Se acepta: así se ve
  antes de dar algo a quien se fue, y lo que ya terminó (una asignación de antes) se vuelve a importar. En lo que ya
  está solo se avisa si la fila se la pone («Altas y cambios»), y `importa_global` no lo avisa.
- **«...» está retirada**: una máquina retirada (la de una IP, un software instalado, una asignación...). Se acepta:
  lo que tuvo se exporta y se vuelve a importar. Como con las personas, en lo que ya está solo se avisa si la fila se
  la pone, y `importa_global` no lo avisa.
- **«...» lo crea la hoja «Personas» de este fichero (fila ...): se pone al acabar de importar**: el responsable de
  una sede, una ubicación o un grupo nuevo es una persona que da de alta el mismo fichero (su hoja va detrás).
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
- **Cambiar de sitio un grupo de personas**: exporta los grupos, cambia su «Dentro de» en el Excel (por la ruta del
  grupo al que va, o su nombre) y súbelo en «Altas y cambios». Con la columna ID de lo exportado, la fila es ese grupo
  aunque cambie de sitio: sale «Dentro de: Informática / Sistemas → Dirección» y, al importar, se mueve con lo que
  tiene dentro (sus rutas se ponen al día). No puede quedar dentro de sí mismo ni de uno de los que tiene dentro (es
  un error de la fila). Sin la columna ID, un nombre que ya está en otro sitio es otro grupo que se llamaría igual: es
  un error, que propone un nombre compuesto («Dirección - Microinformática»), porque el nombre no se repite en toda la
  base.
- **Las columnas que solo añaden** nunca quitan nada: las **MACs** de una máquina se le añaden a las que ya tiene (si
  una es de otra máquina, es un error: muévela desde su ficha o desde la lista de MACs) y `(borrar)` no vale.
- Cada fila que cambia pasa las mismas comprobaciones que al editarla en la web, y pide el permiso de cambiar esa
  tabla. Una fila que no cambia nada sale «Ya está», aunque algo de lo que tiene hoy no se dejaría escribir así (lo
  que entró tal cual con el Excel de inventario: una VLAN 0, un color de tres cifras, una máquina en una sede
  retirada); si la fila cambia otra cosa, eso sí es un error, como en la web. Lo que la web solo corrige al guardar (un
  color en mayúsculas, el gris de uno vacío) tampoco cuenta como cambio si la celda dice lo mismo que ya tiene. Lo demás que una plantilla lleva a otras tablas (la IP o el acceso de una máquina) no se cambia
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
- **Descartar** olvida el fichero sin importar nada. Si mientras tanto se ha importado (desde otra pestaña, o la
  cola acaba de hacerlo), no lo descarta: dice «Este fichero ya se importó o se descartó.» y enseña su resultado. Si
  ya lo había descartado otra petición (un doble clic, otra pestaña), dice «ya estaba descartado».

Después de importar, la página enseña cada alta y cada cambio (con lo que cambió) con su enlace, y cada error con su
motivo. Cada alta y cada cambio quedan en el [registro de cambios](historial.md) con tu usuario y el motivo
«Importación (nombre del fichero)». «Últimas importaciones», en la página de importar, dice quién subió qué y qué
pasó (todas, en [la lista de importaciones](#las-importaciones)). El fichero subido lleva datos personales: se borra al
importarlo o descartarlo, y el que nadie importa se descarta solo a los 30 días (lo hace la
[limpieza diaria](comprobacion-de-datos.md#la-limpieza-diaria)).

### Ficheros grandes: en segundo plano

Lo que no cabe bien en una petición de la página no se revisa ni se importa mientras esperas: va a una **cola**, y la
atiende un proceso aparte (en el servidor, el contenedor `tareas`; en un PC sin Docker, `manage.py atiende_tareas` en
otro terminal). Van a la cola:

- un fichero con más de 200 filas con datos, entre todas sus hojas, o de más de 5 MB;
- todo **Sobrescribir**;
- **Fusionar** un Excel de varias hojas de plantilla («Altas y cambios»), sea grande o pequeño;
- lo que llega mientras otra importación está en marcha (espera a que acabe).

Lo demás (un CSV o una hoja pequeños en cualquier modo, o un Excel pequeño en «Solo altas») se revisa e importa al
momento, como siempre. En la cola se importa igual: un CSV o una hoja saltan sus filas con errores, y un Excel de
varias hojas es todo o nada.

**El progreso.** La página de la importación dice si está «En cola» (en qué puesto y desde cuándo) o «Revisando» o
«Importando», con la fase (leyendo el fichero, revisando, guardando…), la hoja y cuántas filas lleva de cuántas, y se
pone al día sola. Puedes salir de ella y volver: sigue en segundo plano. Si el proceso de tareas no está en marcha, o
no responde, la página lo avisa. Al acabar enseña la revisión guardada (con la fecha, **Volver a revisar** y su
descarga en Excel o CSV) o el resultado. De la revisión de un fichero grande se enseñan hasta 500 filas por hoja de
las que dicen algo (errores, avisos, cambios); las que solo son nuevas o ya están, se cuentan. Del resultado, hasta
200 por tipo y por hoja. Lo demás está en sus descargas y en el [registro de cambios](historial.md).

**Parar.** El botón **Parar** para la tarea en la cola o en marcha (también mientras espera a otra importación), y se
deshace todo lo que llevaba: no se guarda nada. La copia cifrada de antes de sobrescribir no se corta: si acaba, la
importación sigue hasta el final. Si cambias el modo o las cabeceras que se ignoran, o pulsas **Volver a revisar**, se
vuelve a revisar en la cola.

**Una cada vez y en orden.** El proceso atiende una tarea cada vez, en el orden en que se pidieron. Mientras se
importa un Excel entero, y también mientras se revisa al fusionarlo (la revisión guarda las primeras hojas, las sedes,
las personas…, y lo deshace al acabar), el escáner y quien edite en la web esas mismas filas pueden tener que esperar a
que acabe. Con **Sobrescribir** es todo el inventario: mientras se revisa o se importa (con un Excel grande, unos
minutos), no se puede guardar casi nada de él, ni desde la web ni desde el escáner, porque la revisión lo vacía (y
luego lo deshace). Quien guarde algo entonces espera y, si pasa de un minuto, la página da error y no se guarda:
sobrescribe cuando nadie esté usando el inventario.

**El máximo.** Como mucho, 50.000 filas con datos por fichero subido por la página, también en el Excel entero, y 20 MB.
Lo cambia `INVENTARIO_MAX_FILAS_IMPORTACION` en el `.env` del servidor (luego,
`sudo bash /srv/inventario/actualizar.sh`). `importa_global` (desde el servidor) no tiene máximo. Medido con un Excel
entero de unas 5.900 filas (unas 480 máquinas, 3.000 IPs, 600 MACs, 540 asignaciones de licencias…), en una instalación
vacía: la revisión tardó medio minuto y la importación uno, con unos 150 MB de memoria. Fusionar ese mismo Excel en la
instalación que ya lo tiene: unos 45 s cada una, con 175 MB. Y con 50.000 filas (un Excel de dos hojas, un segmento y
49.999 direcciones IP): la revisión, 2 min, y la importación, 5 min, con 325 MB; fusionarlo después, 2 min cada una, con
420 MB. Con hojas más pesadas (máquinas, con sus IPs y MACs), 50.000 filas tardarían más, en proporción: unos 4 min la
revisión y 8 la importación en una instalación vacía, y hasta unos 900 MB al fusionar. Cabe en un servidor con 1 GB
libre para el contenedor `tareas`; con menos memoria, baja el máximo.

**Si se cae a mitad** (un corte, un reinicio del servidor, `actualizar.sh`): no se guarda nada de lo que llevaba,
porque todo va en una transacción y la base de datos la deshace. Al volver a arrancar, el proceso de tareas marca la
tarea «Interrumpida» y la página lo dice. Una revisión vuelve sola a la cola (hasta dos veces); una importación no:
pulsa **Volver a importar**, que comprueba que lo que se importa sigue siendo lo que revisaste.

## Las importaciones

**Importaciones** (el botón de la página de importar, o «Todas» en «Últimas importaciones») es la lista de los
ficheros subidos: **cada uno ve los suyos; un superusuario, los de todos**. De cada uno, cuándo se subió y quién, su
**entidad** (la plantilla de sus hojas, por ejemplo «Sedes» o «Máquinas», o «Varias» si son de más de una; las que
se subieron antes de que se apuntara, «Varias»), su modo, si fue **global** (todo o nada), su estado (sin importar,
importada o descartada) y, de las importadas, su resultado: cuántas altas, cambios, filas que completan lo nuevo, ya
estaban y con errores. Cada fichero enlaza a su revisión o a su resultado, con lo que cambió en cada fila.

- Se filtra por estado, modo, entidad, si fue global y, un superusuario, por quién la subió; «Buscar», por el nombre
  del fichero.
- **Exportar** baja en Excel o en CSV lo que se ve, con los filtros puestos: su número, el fichero, cuándo se subió y
  se importó (en la hora local), quién, la entidad y las hojas, el modo, si fue global, el estado, los números del
  resultado y si marcó «Usa VRF». Como mucho, las 100.000 más recientes (si hay más, el fichero y la página lo dicen:
  filtra para descargar el resto).

## El software de una auditoría

El software instalado de los servidores que no tienen agente SNMP (o en los que no se quiere) llega del fichero que
saca el equipo de la auditoría en cada servidor. Se importa en **Administración → Software de la auditoría** (también
desde la tarjeta «Software de la auditoría» de la página de importar). Para los servidores con agente SNMP, la
[lectura SNMP](snmp.md#el-software-instalado-de-los-servidores) lo hace sola: ver [SNMP o
auditoría](snmp.md#snmp-o-auditoría).

### El fichero

Un **CSV separado por `;`**, en **UTF-8** (con BOM o sin él), con esta cabecera en la primera fila y **una fila por
programa**, con su nombre y su versión en columnas separadas y **sin la arquitectura** (ni `amd64`, ni `x86_64`, ni
`(x64)` de más):

```
Máquina;Software;Versión
srv-ejemplo;openssl;3.0.15-1~deb12u1
srv-ejemplo;nginx;1.22.1-9
srv-ejemplo2;Visor de PDF de ejemplo;24.1.0
```

- **Máquina**: su nombre en el inventario, sin mirar mayúsculas. Una que no está, o que está retirada, no se toca: la
  revisión la dice, con sus filas.
- **Software**: el nombre del programa, como mucho 100 caracteres. Si lleva `;`, entre comillas (`"nombre; con punto y
  coma"`).
- **Versión**: como mucho 50 caracteres. Puede ir vacía.
- La cabecera vale sin tildes ni mayúsculas (`maquina;software;version`) y con las columnas en otro orden; si viene
  separada por `,` o por tabuladores, se lee igual. Una columna de más es un error del fichero.
- Vale también un **Excel .xlsx de una sola hoja** con las mismas tres columnas. Escribe la versión como texto: un
  número de Excel pierde los ceros del final (`2.10` sería `2.1`).
- Las filas vacías no cuentan, y las repetidas (la misma máquina, el mismo nombre y la misma versión, sin mirar
  mayúsculas) cuentan una vez.
- Como mucho, **20.000 filas con datos y 20 MB** por fichero subido en la página (unos 100 servidores de 200
  programas), y que no llegue más allá de la fila 40.001 contando las vacías (en un Excel, también las vacías del
  final que guardó con formato). Uno más grande se divide por máquinas (cada máquina, entera en un fichero) o se
  importa desde el servidor con [`importa_auditoria`](#desde-el-servidor-importa_auditoria), hasta 50 MB.
- Una línea del CSV, como mucho 10.000 caracteres (una fila de verdad tiene menos de 600): una más larga, como una
  fila seguida de miles de `;`, no es de una auditoría y no se lee el fichero.
- De un Excel solo se leen las tres columnas y la de al lado. Uno con muchas más celdas escritas que filas (más de 10
  por fila y 100.000 de margen: columnas vacías con formato hasta el final de la hoja) no se lee: borra esas columnas o
  guárdalo como CSV. Contarlas cuesta poco; leerlas, minutos.

### Cómo se saca en cada servidor

El nombre de la máquina que ponen estas órdenes es el del sistema (`hostname -s`, `COMPUTERNAME`): si en el inventario
se llama de otra forma, cámbialo en el fichero.

**Debian y Ubuntu** (dpkg). Solo lo instalado de verdad: el estado `ii` (sin lo desinstalado que conserva su
configuración, `rc`). Las arquitecturas de un mismo paquete (`libc6:amd64` y `libc6:i386`) quedan en una fila:

```sh
{ echo 'Máquina;Software;Versión'
  dpkg-query -W -f='${Package}\t${Version}\t${db:Status-Abbrev}\n' |
    awk -F'\t' -v m="$(hostname -s)" '$3 ~ /^ii/ { print m ";" $1 ";" $2 }' | sort -u
} > "$(hostname -s).csv"
```

**Red Hat, Rocky, Alma, SUSE** (rpm). La versión, con su release; sin las claves `gpg-pubkey`, que no son programas:

```sh
{ echo 'Máquina;Software;Versión'
  rpm -qa --qf '%{NAME}\t%{VERSION}-%{RELEASE}\n' |
    awk -F'\t' -v m="$(hostname -s)" '$1 != "gpg-pubkey" { print m ";" $1 ";" $2 }' | sort -u
} > "$(hostname -s).csv"
```

**Windows** (PowerShell). La lista de «Programas y características» está en las claves `Uninstall` del registro, la de
64 bits y la de 32 bits (`WOW6432Node`). Sin los componentes del sistema (`SystemComponent` = 1) ni las actualizaciones
(las que tienen `ParentKeyName`, las de tipo `Update`, `Hotfix` o `Security Update` y las que llevan un `KB` en el
nombre):

```powershell
$claves = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
          'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*'
Get-ItemProperty $claves -ErrorAction SilentlyContinue |
  Where-Object { $_.DisplayName -and $_.SystemComponent -ne 1 -and -not $_.ParentKeyName -and
                 $_.ReleaseType -notin 'Update', 'Hotfix', 'Security Update' -and
                 $_.DisplayName -notmatch '\bKB\d{6,}\b' } |
  ForEach-Object { [pscustomobject]@{ 'Máquina' = $env:COMPUTERNAME; 'Software' = $_.DisplayName.Trim()
                                      'Versión' = "$($_.DisplayVersion)".Trim() } } |
  Sort-Object 'Software', 'Versión' -Unique |
  Export-Csv -Path "$env:COMPUTERNAME.csv" -Delimiter ';' -NoTypeInformation -Encoding UTF8
```

En PowerShell 5, guarda el script en UTF-8 con BOM (si no, las tildes de la cabecera salen mal), o escribe la cabecera
sin tildes, que también vale. `Export-Csv` pone comillas en todas las celdas: se leen bien. `Out-File` y `>` en
PowerShell 5 guardan en UTF-16, que no vale: la revisión lo dice.

Varios servidores van en un mismo fichero con una sola cabecera: por ejemplo, en Linux,
`{ echo 'Máquina;Software;Versión'; awk 'FNR > 1' srv-*.csv; } > auditoria.csv`. `awk` acaba cada línea, también la
última de un fichero que no la acaba (con `tail`, esa se pegaría a la primera del siguiente servidor). Si el fichero de
un servidor se cortó a medias, sácalo otra vez: una fila cortada con una comilla sin cerrar se lleva las líneas
siguientes, que pueden ser de otro servidor; la revisión la da como fila con errores que no se sabe de qué máquina es,
y entonces no se quita nada de ninguna.

### Subir, revisar e importar

1. En **Software de la auditoría**, elige el fichero y el **día de la auditoría** (por defecto, hoy; no uno que aún no
   ha llegado ni de antes de 2000, que sería un año mal escrito) y pulsa **Comprobar**. Si el fichero no se puede
   leer (otra codificación, otra cabecera, más filas de las que caben), lo dice ahí mismo y no se guarda.
2. La revisión dice, **sin haber guardado nada**, lo que se haría: en cada máquina, cuántos programas se apuntarían,
   cuántos se quitarían y cuántos ya están (con sus nombres, los 20 primeros de cada cosa), cuántos se darían de alta
   en el catálogo, y por qué algo no se quita o no se apunta; después, las máquinas que no están en el inventario (con
   cuántas filas y la primera), las retiradas y las filas con errores, por su número (la 1 es la cabecera). **Descargar
   el detalle** (Excel o CSV) lo da entero, un programa por fila.
3. **Importar** lo hace todo de una vez y **todo o nada**: si algo falla al guardarse, no se guarda nada. Si el
   inventario ha cambiado desde que lo revisaste y ya no sale lo mismo, no se importa nada y la página pide revisarlo
   otra vez. Si otra importación está en marcha, espera a que acabe y vuelve a pulsarlo.
4. **Descartar** lo olvida sin importar nada. Lo que no se importa se descarta solo a los 30 días.

Cada cambio queda en el [registro de cambios](historial.md) con tu usuario y el motivo **«Auditoría del 01/12/2026»**
(el día de la auditoría), que lleva a esta revisión. Lo que se quita del catálogo al acabar no lo firmas tú sino
«Limpieza automática», como la lectura SNMP firma «SNMP» al acabar una ronda. El fichero se lee una vez, al subirlo: se
guarda lo leído de él (no el fichero), y la revisión, su descarga y la importación salen de ahí. Al importar se borra,
y la página se queda con lo que se hizo en cada máquina y lo que no se importó (y su descarga). Sale también en la
[lista de importaciones](#las-importaciones), con la entidad «Software de la auditoría» y el modo «Reemplazar por
máquina».

**Quién**: quien puede importar y además dar de alta, cambiar y quitar el software instalado de las máquinas («Uso
diario» puede). Si el fichero trae programas que no están en el catálogo, hace falta además poder dar de alta software
en él, como al importarlo con su plantilla: sin ese permiso, la revisión lo dice y no deja importar (ver [Permisos y
cuentas](permisos-y-cuentas.md)).

### Qué hace en cada máquina

- Cada programa **casa con el catálogo igual que lo que lee el SNMP** ([cómo se
  reconoce](snmp.md#cómo-se-reconoce)): con el del catálogo escrito a mano que case («Apache Tomcat 9.0» se lleva
  `Apache Tomcat;9.0.85`); si no, con el de su mismo nombre y versión; si no está, **se da de alta en el catálogo**
  con ese nombre y esa versión, marcado **Alta automática** (no sale en los desplegables y se quita sola del catálogo
  cuando ya no está en ninguna máquina).
- El software de la auditoría **se reemplaza** por el del fichero:
  - lo que no tenía se apunta con origen **Auditoría**, «Desde» el día de la auditoría y su **Última vez visto** (ese
    día, a las 12:00);
  - lo de una auditoría anterior que el fichero vuelve a traer se queda (con su «Desde») y solo cambia su Última vez
    visto, sin historial;
  - lo de una auditoría anterior que el fichero ya no trae **se quita**;
  - lo que ahora casa con uno del catálogo escrito a mano pasa a ese, en la misma fila.
- **Lo apuntado a mano, importado o por la lectura SNMP no se toca**: ni se quita ni se apunta otra vez (la revisión
  lo cuenta como «ya apuntados con otro origen»).
- **Lo que tiene algo de una persona** (comentarios, campos personalizados o notas) no se quita solo: se queda hasta
  que alguien lo quite, y la revisión lo dice.
- **Una máquina con alguna fila con errores no pierde nada**: se apunta lo que se puede y no se quita nada hasta que
  el fichero la traiga entera y sin errores. Lo mismo con más de 5.000 programas en una máquina (se apuntan los 5.000
  primeros).
- **Si una fila con errores no dice con seguridad de qué máquina es, no se quita nada de ninguna máquina del
  fichero**: una sin la máquina (un Excel que la pone solo en la primera fila de cada una), una de un CSV con columnas
  de más cuando la Máquina no es la primera columna (un `;` sin comillas en el nombre la ha movido; en un Excel las
  columnas no se mueven, y algo en la columna de al lado es un error de la fila de su máquina) o una de un CSV que sigue
  en otra línea (una comilla sin cerrar, como la de un fichero cortado a media fila, se lleva lo que viene detrás, que
  puede ser de otra máquina: la revisión dice de qué línea a qué línea). Puede ser de cualquiera, y quitarle a una lo
  que sí tiene sería peor que no quitar nada. La revisión lo dice en cada máquina.
- **Las máquinas que no vienen en el fichero no se tocan**: un fichero con solo un servidor solo cambia ese.
- Lo de **«Programas que no se apuntan»** de [Ajustes](ajustes.md#software-instalado) no se apunta, y lo de una
  auditoría anterior que ahora está en esa lista se quita.
- Como mucho, 10.000 programas de las auditorías en una máquina: lo que no cabe no se apunta, y la revisión lo dice.
- Si la máquina ya tiene software de una auditoría de un día posterior, la revisión lo avisa: importar una más antigua
  la reemplaza igual.
- Si la máquina ya tiene software apuntado por la lectura SNMP, la revisión lo avisa: lo que los dos escriben de otra
  forma sale dos veces, uno de cada origen, y en Windows es casi todo ([SNMP o auditoría](snmp.md#snmp-o-auditoría)).
  Un servidor que el SNMP lee entero no hace falta auditarlo.
- Al acabar, se quita del catálogo lo que tenía alta automática y ya no está en ninguna máquina, con el mismo motivo,
  firmado «Limpieza automática».

### Desde el servidor: importa_auditoria

Para un fichero de más de 20.000 filas (hasta 50 MB), sin el máximo de filas de la página. `--simular` dice lo que haría
en cada máquina y no guarda nada; sin él, lo hace todo en una transacción, como la página, firmado «Sistema» con el
motivo «Auditoría del …». `--fecha` es el día de la auditoría (dd/mm/aaaa o aaaa-mm-dd; por defecto, hoy; no de antes
de 2000):

```sh
sudo docker compose exec -T web python manage.py importa_auditoria --simular --fecha 01/12/2026 /dev/stdin < auditoria.csv
sudo docker compose exec -T web python manage.py importa_auditoria --fecha 01/12/2026 /dev/stdin < auditoria.csv
```

Medido con 20.000 filas (100 servidores de 200 programas): la revisión, un segundo; la importación, unos 8 s la
primera vez y unos 20 s en la siguiente, si cambia casi todo (17.500 programas quitados y otros tantos apuntados), con
unos 200 MB de memoria. Antes de revisarlo, lo lee entero en memoria: medido con uno de 50 MB (un millón de filas de
300 servidores), unos 250 MB además de lo que ocupa la orden sin nada (unos 85 MB), 5 bytes por cada byte del fichero;
`--simular` con ese fichero llega a unos 460 MB en total, en unos 35 s, e importarlo ocupa más. De una máquina se
guardan como mucho 10.000 programas (el doble de los que se apuntan): de los demás, solo cuántos. En un servidor con
poca memoria libre, mejor varios ficheros más pequeños (cada máquina, entera en uno).

**Un servidor que ya no se audita** (por ejemplo, porque se le ha instalado el agente SNMP, o porque se ha
retirado): la lectura SNMP no quita lo de las auditorías, que se quedaría para siempre como estaba el día de la última,
con las versiones de entonces. `--quitar` lo quita de esa máquina, también si está retirada (sin fichero ni `--fecha`:
se quita todo lo de las auditorías, sea del día que sea; se puede repetir, una vez por máquina), salvo lo que tiene algo
de una persona, con el motivo «Ya no se audita: se quita lo de las auditorías» en el historial; al acabar, lo que ya no
está en ninguna máquina se quita del catálogo, firmado «Limpieza automática». Si hay una en uso y otra retirada con el
mismo nombre, la de uso. Con `--simular`, dice cuántos quitaría:

```sh
sudo docker compose exec -T web python manage.py importa_auditoria --simular --quitar srv-ejemplo
sudo docker compose exec -T web python manage.py importa_auditoria --quitar srv-ejemplo
```

## Exportar

En cada lista, **Exportar** (en la línea de «Buscar» y «Búsqueda avanzada») baja en Excel o en CSV lo que se ve, con lo escrito
en «Buscar» y los filtros puestos (todas las páginas, no solo la primera). Ofrece dos cosas:

- **Con los filtros, todas las columnas**: las de su plantilla, para retocarlo y volver a importarlo (lo de abajo). No
  cambia con las columnas elegidas en la lista.
- **Lo que ves: solo estas columnas**: las columnas que se ven en la lista ([Columnas](maquinas.md#las-columnas)),
  en su orden y con su texto, como en la página (todas las MACs de una máquina; las MACs, sin su fabricante), y en
  el orden de la lista. Van como fechas «Visto por última vez» y, en las máquinas y los periféricos,
  la fecha de compra, la garantía y la última verificación (sin «vencida» ni «caduca pronto»); la CPU, como número.
  Es para leerlo o mandarlo: no se vuelve a importar.

**El inventario de firmware, en un clic**: en la lista de una categoría de Comunicaciones y seguridad (Firewall,
Switch, Router, WAF, Punto de acceso wifi...), con sus columnas por defecto, **Exportar → Lo que ves** baja una fila
por equipo con su nombre, su IP principal, todas sus MACs, el fabricante, el modelo, el nº de serie, la versión exacta
del firmware («FortiOS 7.4.11»), la ubicación y cuándo se vio por última vez (ver [las columnas de cada
lista](maquinas.md#las-columnas)). Con «Buscar» y los filtros (el Fabricante, el Modelo, el Sistema operativo /
firmware) baja solo esos: los FortiGate en FortiOS 7.4.11, o los que no tienen el firmware puesto («Sin firmware»), por
ejemplo. Si en esa lista has elegido otras columnas, **Restablecer** en Columnas vuelve a estas.

![El menú Exportar de la lista de switches: con los filtros, todas las columnas, o lo que ves](img/exportar.png)

- **Las columnas y la hoja son las de su plantilla**: se puede retocar y volver a importar.
- **Con los filtros, todas las columnas: como mucho 20.000 filas de una vez.** Ese fichero se prepara entero en la
  memoria del servidor: con más, la lista lo dice y no baja nada. Fíltrala (el software instalado de una máquina, por
  ejemplo) y vuelve a exportar. El [Excel de inventario](#el-excel-de-inventario-todo-de-una-vez) no tiene este
  tope, y «Lo que ves» baja hasta 100.000 filas (si hay más, las primeras, y el fichero lo dice).
- **El CSV va separado por `;` y en UTF-8**, como lo abre Excel en español. El texto que empieza por `=`, `+`, `-` o
  `@` lleva un apóstrofo delante, para que Excel no lo tome por una fórmula; al importarlo se quita.
- **Los decimales del CSV, con el separador decimal de [Ajustes](ajustes.md#formato)**, y los importes como en la
  ficha, con la moneda: `1.250,50 €` (al importarlo se lee igual). El Excel lleva números.
- **Las fechas con hora, en la hora local**, la que se ve en la web; la hora que se repite al volver el horario de
  invierno, con su desfase detrás (`25/10/2026 02:30 +01:00`), para que vuelva igual al importarla.
- **Una máquina retirada que se llama como otra en uso sale como «Nombre (retirada)»** en las listas que la nombran
  (sus IPs, su software, sus asignaciones...): al volver a importarlo, cada fila va a la suya.
- **Lo que no cabe en un Excel** (los caracteres de control, como el salto de línea manual de Word, pegado en unos
  comentarios) no va en el Excel: ese salto sale como un salto de línea y los demás se quitan. En el CSV va tal cual.
- Una máquina sale en una fila, con todas sus MACs, su IP principal (y su VRF), su responsable y su primer acceso.
  Las demás IPs y accesos están en sus páginas: Direcciones IP y Accesos. En la lista de MACs sale además, sin leerse
  al importar, el Fabricante de la tarjeta.
- Lo que guarda el escáner (el histórico de respuestas, los avisos, los conflictos y la cobertura) no tiene plantilla:
  se baja desde sus páginas (ver [Descargar lo del escáner](escaner.md#descargar-lo-del-escáner)).

La configuración para **Nagios** (los equipos, las webs, los puertos y los certificados, listos para vigilarlos) no
sale de una lista: está en Ajustes y solo para quien administra. Ver [Exportar a Nagios](nagios.md).

### Volver a importar lo exportado

Al importar lo exportado tal cual, **todo sale «Ya está»** (en los dos modos) y **las filas que añadas se crean**.
Sirve para añadir filas a una lista exportada o para llevar datos de una instalación a otra. Para cambiar en bloque lo
que ya está, retoca lo exportado y súbelo en **Altas y cambios**.

- Un Excel exportado se sube tal cual: su hoja dice la plantilla.
- Un CSV exportado se llama `<plantilla>_<fecha>.csv`: se reconoce solo por su nombre (si se lo cambias, elige su
  plantilla al subirlo, o súbelo desde el botón Importar de la misma lista, que ya la trae elegida).
- **Las máquinas, desde cualquier lista de máquinas** (la de una categoría, Equipos físicos, Máquinas virtuales...):
  salen en la hoja «Máquinas», con su categoría, y se vuelven a importar tal cual. La lista de máquinas no enseña las
  retiradas salvo con el filtro Estado: para llevarlas también, marca «Todas».
- **Los periféricos** salen siempre en la hoja de su plantilla, «Periféricos», con su tipo en una columna: desde
  Todos los periféricos o desde la opción de un tipo.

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
  MACs, las IPs y los accesos de las máquinas, los despliegues,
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
  instalación sin datos (las categorías de máquina y los tipos de ubicación y de periférico que trae toman lo del
  fichero), y no deja dos importaciones a la vez. La columna ID no la mira (en una instalación vacía, ningún ID es de
  una fila suya) y, si el Excel trae la hoja de los VRF, marca «Usa VRF» en Ajustes. Con `--simular` lo hace todo y
  lo deshace: no guarda nada.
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
  - cuándo se dio de alta y se cambió cada fila (el Origen del alta de las máquinas sí vuelve: `importa_global` lo
    lee de su columna; en la página de importar, lo que se da de alta queda con origen «Importación»);
  - el origen del software de cada máquina, la última vez que lo vieron la lectura SNMP o una auditoría y si un
    software del catálogo es alta automática (sí vuelven: `importa_global` lee el «Origen» y la «Última vez visto», al
    minuto, de la hoja «Software instalado» y el «Alta automática» de la hoja «Software», y lo apuntado por la lectura
    se sigue quitando cuando deja de verse, y lo de una auditoría, con la siguiente; en la página de importar, lo que se
    da de alta queda con origen «Importación», sin última vez y en el catálogo como escrito a mano). Un servidor tiene cientos de programas: 300 servidores con 800 cada uno
    son unas 240.000 filas en «Software instalado», que caben en una hoja de Excel (1.048.575 filas) pero no en la
    página de importar (50.000 filas con datos): ese Excel se carga con `importa_global`;
  - lo que vio el escáner en las IPs (cómo la vio y la MAC que respondió: su Última respuesta sí vuelve, al minuto) y
    los puertos abiertos, cuándo se vio por última vez cada máquina (su «Visto por última vez» sale en la exportación,
    pero no se lee), cuándo vio el SNMP cada puerto de red y cada enlace, la
    primera vez que se vio cada MAC vista (vuelve la última, de su Fecha, sin los segundos), de dónde llegaron (a
    mano, por plantilla, por SNMP o por LLDP/CDP) las MACs vistas y los enlaces (llegan como «Plantilla»; las MACs
    vistas por la tabla ARP de un router o un cortafuegos vuelven como «Tabla ARP»: `importa_global` lee su columna
    Origen, en una instalación vacía o al sobrescribir), el origen
    de los certificados (vuelven «A mano»: los da de alta quien importa); una IP en
    «Conflicto de IP» entra igual, y el escáner la pasa a Revisar si no ve el conflicto (ver [Conflictos de
    IP](escaner.md#conflictos-de-ip));
  - de un equipo descubierto, los segundos de cuándo se vio y se revisó (van al minuto) y, si su cuenta no está en la
    nueva, quién lo revisó (queda en sus comentarios);
  - los espacios al principio y al final de un texto, y lo vacío o repetido en una lista (conexiones, otros nombres);
  - la clave de un campo personalizado al que se cambió el nombre: sale del nombre de ahora (sus valores siguen con
    él, pero cambian los enlaces que la llevan, como los de un filtro);
  - el Entregado por de un préstamo cuya cuenta no está en la nueva instalación: queda vacío (las cuentas no van en
    el Excel);
  - lo que apaña exporta_global, con lo de antes en los comentarios de cada fila: lo que solo cambia en mayúsculas,
    tildes o espacios (también el nombre de dos personas sin login, o la función de dos despliegues de la misma
    aplicación en la misma máquina y el mismo entorno), o lleva comas o puntos y comas donde las listas separan
    nombres (departamentos, máquinas, aplicaciones), la « / » de los niveles de la ruta de una ubicación o de un
    grupo de personas, o el « · » que separa la sede de la ruta en el nombre de una sede, lleva « (2)» detrás o
    « - » en vez del separador (también el de una máquina retirada que se llama como otra: lo que la nombra en otras
    hojas, sus MACs o sus IPs, la escribe por su nombre; la que no está retirada se queda el suyo); un login o un nº
    de serie o de inventario repetidos se quedan en la fila más antigua (un correo puede repetirse cuando la persona
    tiene login: se reconoce por él; un nº de inventario que tienen a la vez una máquina y un periférico se lo queda
    el que se dio de alta antes y, si empatan, la máquina); una IP principal que no es de su máquina no va; de dos
    certificados con el mismo nombre y la misma caducidad (solo cambia el nº de serie), si uno lo renueva otro, el
    más nuevo lleva « (2)»: «Sustituye a» no los distinguiría; y los caracteres de control, que no caben en un Excel
    (el salto de línea manual de Word, pegado en unos comentarios), se quitan: ese salto, como un salto de línea (en
    un texto de una línea, como un espacio).
